"""CodexAgent: the native backend's OpenAI engine (openai-codex SDK)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import backoff
from openai_codex import AsyncCodex, InvalidRequestError, is_retryable_error
from openai_codex.generated.v2_all import (
    CliAuthCredentialsStoreMode,
    ConfigRequirementsReadResponse,
)
from pydantic import BaseModel, ValidationError

from ..auth import ANTHROPIC_AUTH_ENV_VARS
from ..base import AbstractAgent, AgentError, EmptyHistoryError
from ..cost import request_cost
from ..events import RunFinished, Usage, WarningEvent
from ..hooks import TurnContext, first_decision
from ..options import Backend
from ..state import accumulate_usage, advance_state
from ..usage import TokenUsage
from .logging import (
    ACTION_ITEM_TYPES,
    completed_root,
    error_message_of,
    error_of,
    is_retrying,
    method_of,
    status_value,
    total_breakdown,
    translate,
    turn_of,
)
from .options import (
    build_codex_config,
    build_explore_turn_kwargs,
    build_extract_turn_kwargs,
    build_thread_kwargs,
)
from .usage import to_token_usage

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from ..event_log import EventDispatcher
    from ..events import AgentEvent
    from ..hooks import TurnDecision
    from ..options import AgentOptions
    from ..state import AgentState

logger = logging.getLogger(__name__)

_MAX_RETRIES = 3

# TPM saturation outlasts the seconds-scale default retry, so rate limits get
# their own longer try budget. Try-counted rather than max_time: elapsed time
# would include the failed attempts, denying a 429 after a long turn any retry.
_RATE_LIMIT_MAX_TRIES = 15
_RATE_LIMIT_MAX_WAIT = 120.0

# Asked on a second turn (same thread) once exploration is done, so the schema is
# constrained to a final, tool-free message — see build_extract_turn_kwargs.
_EXTRACT_PROMPT = (
    "Based on your investigation in this thread, output your final result as a"
    " single JSON object matching the required schema. Do not run any further"
    " tools or commands."
)

_RATE_LIMIT_PHRASES = (
    "rate limit",
    "too many requests",
)
_TRANSIENT_PHRASES = (
    *_RATE_LIMIT_PHRASES,
    "overloaded",
    "at capacity",
    "server busy",
    "stream disconnected",
    "timeout",
    "timed out",
    "503",
    "529",
)
_RETRYABLE_CODEX_ERROR_VALUES = frozenset(
    {
        "internalServerError",
        "serverOverloaded",
    }
)
_RETRYABLE_CODEX_ERROR_VARIANTS = frozenset(
    {
        "httpConnectionFailed",
        "responseStreamConnectionFailed",
        "responseStreamDisconnected",
        "responseTooManyFailedAttempts",
    }
)
_RETRYABLE_HTTP_STATUSES = frozenset({408, 409, 429, 500, 502, 503, 504, 529})


class TransientError(RuntimeError):
    """A retryable native run: the SDK surfaced a transient API error."""


class RateLimitError(TransientError):
    """A throttled request: retried on a time budget rather than a try count."""


@dataclass
class _TurnProgress:
    """Mutable state captured while draining one Codex turn's event stream.

    Usage is accounted as notifications arrive, including before interruption.
    ``breakdown`` holds the latest thread-cumulative usage snapshot;
    ``requests`` counts the turn's token-usage updates (one per model request).
    ``error`` keeps the human-readable stream error. ``error_info`` preserves
    Codex's structured ``codexErrorInfo`` payload for retry classification.
    """

    thread_id: str | None = None
    status: str = "completed"
    text: str | None = None
    breakdown: Any = None
    requests: int = 0
    action_items: int = 0
    error: str | None = None
    error_info: Any = None
    decision: TurnDecision | None = None


class CodexAgent[OutputT: BaseModel](AbstractAgent[OutputT]):
    """OpenAI agent wrapper using the openai-codex SDK."""

    def __init__(
        self,
        options: AgentOptions[OutputT],
        state: AgentState,
        dispatcher: EventDispatcher,
        *,
        fork_source_id: str | None = None,
    ) -> None:
        """Validate native-backend support and store run configuration.

        Args:
            options: Options for the agent.
            state: Per-agent accounting for usage and cost.
            dispatcher: Event dispatcher this agent emits through.
            fork_source_id: Parent thread a forked agent branches from on its
                first ``run()`` (set by ``fork()``); ``None`` for a fresh agent.

        Raises:
            ValueError: If the backend is not native or the model provider is
                not OpenAI.
            NotImplementedError: If options use features the native backend
                cannot honor (in-process tools, injected subagents).
        """
        if options.backend is not Backend.NATIVE:
            raise ValueError("CodexAgent requires the native backend")
        if options.model.provider != "openai-responses":
            raise ValueError("CodexAgent requires an openai model")
        if options.allowed_tools:
            raise NotImplementedError(
                "CodexAgent does not support a specific allowed_tools allowlist"
            )
        if options.additional_tools:
            raise NotImplementedError("CodexAgent doesn't support additional_tools")
        if options.agents:
            raise NotImplementedError("CodexAgent does not support injected subagents")
        if options.disallowed_tools:
            raise NotImplementedError("CodexAgent does not support disallowed_tools")

        self._options = options
        self._state = state
        self._dispatcher = dispatcher
        self._fork_source_id = fork_source_id
        self._thread_id: str | None = None
        self._turns_used = 0
        self._run_started: float | None = None
        # Usage already accounted from the thread-cumulative snapshots, so each
        # _account rolls in only the delta; keyed to the thread it came from.
        self._accounted = TokenUsage()
        self._accounted_thread: str | None = None

    def fork[NewT: BaseModel](
        self,
        *,
        options: AgentOptions[NewT],
        state: AgentState,
        dispatcher: EventDispatcher,
    ) -> AbstractAgent[NewT]:
        """Build a new agent that branches from this agent's conversation.

        Args:
            options: Full options for the child agent.
            state: Per-agent accounting for the child.
            dispatcher: Event dispatcher the child emits through.

        Raises:
            EmptyHistoryError: If this agent has not run yet (nothing to branch).
            ValueError: If the child options are incompatible with this
                backend.
        """
        if self._thread_id is None:
            raise EmptyHistoryError("cannot fork an agent that has not run yet")

        return CodexAgent(options, state, dispatcher, fork_source_id=self._thread_id)

    async def run(self, prompt: str) -> OutputT | None:
        """Run one agent turn and return its parsed structured output.

        Successive calls continue the same Codex thread, and the turn budget
        accumulates across them so the configured cap bounds the whole loop
        rather than each call. Transient failures are retried before being
        surfaced.

        A run is made of one or more segments (one ``_attempt`` each).
        Configured turn hooks fire at each action-item boundary; a hook may
        stop the run, or redirect it, which interrupts the current segment and
        resumes the same thread in a new one with the guidance prompt. An
        unsupervised run is a single segment.

        Returns ``None`` when the run ends without a result but not in error,
        such as reaching the turn limit, a hook stop, or producing no output.

        Args:
            prompt: The user prompt for this turn.

        Raises:
            AgentError: If the run fails.
        """
        segment_prompt = prompt
        self._run_started = time.monotonic()
        while True:
            try:
                progress = await self._attempt(segment_prompt)
            except TransientError as exc:
                logger.warning("CodexAgent run failed: %s", exc)
                raise AgentError(str(exc)) from exc

            # The thread id advances each segment; record it so fork() can
            # branch here and the next segment resumes this thread.
            if progress.thread_id is not None:
                self._thread_id = progress.thread_id
            self._turns_used += progress.action_items

            if progress.decision is not None:
                # A hook interrupted this segment: its outcome is abandoned for
                # the redirect or stop, and the interrupted segment emitted no
                # terminal RunFinished of its own.
                if progress.decision.kind == "stop":
                    self._emit_run_finished(
                        subtype="interrupted",
                        stop_reason="interrupted",
                        is_error=False,
                    )
                    return None
                # The turn cap bounds the whole loop, so a redirect can't
                # resume past it; without this an always-redirecting hook loops
                # forever because _turns_remaining clamps to 1.
                if self._budget_exhausted:
                    logger.info("Hit max turns (%s)", self._options.max_turns)
                    self._emit_run_finished(
                        subtype="error_max_turns",
                        stop_reason="max_turns",
                        is_error=False,
                    )
                    return None
                segment_prompt = progress.decision.prompt or ""
                continue

            if progress.status == "failed":
                detail = progress.error or "Codex turn failed"
                logger.warning("CodexAgent run failed: %s", detail)
                self._emit_run_finished(
                    subtype="failed", stop_reason="failed", is_error=True
                )
                raise AgentError(detail)
            if progress.status == "interrupted":
                logger.info("Hit max turns (%s)", self._options.max_turns)
                self._emit_run_finished(
                    subtype="error_max_turns",
                    stop_reason="max_turns",
                    is_error=False,
                )
                return None
            # A non-retried stream error with no recovered output is a failure,
            # not a benign empty turn.
            if progress.error and not progress.text:
                logger.warning("CodexAgent run failed: %s", progress.error)
                self._emit_run_finished(
                    subtype="failed", stop_reason="stream_error", is_error=True
                )
                raise AgentError(progress.error)

            # The turns themselves completed, so the run's terminal is reported
            # here rather than from a validation failure below, which is a fault
            # in the output and not in the run that produced it.
            self._emit_run_finished(
                subtype=progress.status,
                stop_reason=progress.status,
                is_error=False,
            )
            if not progress.text:
                return None

            return self._validate(progress.text)

    @backoff.on_exception(
        backoff.expo,
        RateLimitError,
        max_tries=lambda: _RATE_LIMIT_MAX_TRIES,
        max_value=_RATE_LIMIT_MAX_WAIT,
        jitter=backoff.full_jitter,
    )
    @backoff.on_exception(
        backoff.expo,
        TransientError,
        max_tries=_MAX_RETRIES,
        jitter=backoff.full_jitter,
        giveup=lambda exc: isinstance(exc, RateLimitError),
    )
    async def _attempt(self, prompt: str) -> _TurnProgress:
        """Run one analysis as two turns, retrying transient API errors via backoff.

        Generic transients get ``_MAX_RETRIES`` tries; rate limits skip that
        counter (the inner giveup) and instead get the outer
        ``_RATE_LIMIT_MAX_TRIES`` tries with waits capped at
        ``_RATE_LIMIT_MAX_WAIT``, since org-wide TPM saturation outlasts the
        default backoff.

        Phase 1 explores with no ``output_schema`` so the model reasons freely;
        phase 2 runs a short schema-constrained turn on the same thread to emit
        the structured result. Splitting them sidesteps openai/codex#19816, where
        a schema constrains every message in its turn. Each turn's usage is
        accounted in ``finally`` so a cancelled, interrupted, or retried attempt
        still reports its spend, like the anthropic engine.

        Args:
            prompt: The user prompt for this analysis.

        Raises:
            TransientError: On a retryable API error, to drive backoff.
            AgentError: On a non-retryable failure.
        """
        # The workload identity provider gets its credentials from its token
        # command. The built-in provider uses an in-memory API key or the saved
        # ChatGPT login, depending on whether OPENAI_API_KEY is configured.
        api_key = None
        foreign_auth = ANTHROPIC_AUTH_ENV_VARS
        if self._options.model.auth is None:
            api_key = os.environ.get("OPENAI_API_KEY")
        else:
            foreign_auth |= {"OPENAI_API_KEY"}
        codex_config = build_codex_config(self._options, ephemeral_auth=bool(api_key))
        thread_kwargs = build_thread_kwargs(self._options)
        explore = _TurnProgress()
        extract: _TurnProgress | None = None

        try:
            async with contextlib.AsyncExitStack() as stack:
                # The Codex runtime copies the process environment at spawn, so
                # strip auth this run does not use — but only around the spawn
                # itself: turn hooks run later inside this block and may drive
                # a supervisor that needs exactly those variables.
                with _suppressed_env(foreign_auth):
                    codex = await stack.enter_async_context(
                        AsyncCodex(config=codex_config)
                    )
                if api_key:
                    await _require_ephemeral_auth(codex)
                    await codex.login_api_key(api_key)
                elif self._options.model.auth is None and not _codex_wif_configured():
                    account = (await codex.account()).account
                    if account is None or account.root.type != "chatgpt":
                        raise AgentError(
                            "Run `codex login` and sign in with ChatGPT to run "
                            "without OPENAI_API_KEY."
                        )
                thread = await self._acquire_thread(codex, thread_kwargs)
                explore.thread_id = thread.id
                # Record immediately (not just in run()) so a transient retry
                # resumes this thread's exploration instead of starting over.
                self._thread_id = thread.id

                explore_turn = await thread.turn(
                    prompt, **build_explore_turn_kwargs(self._options)
                )
                await self._consume(explore_turn, explore, self._turns_remaining)
                self._raise_for_transient_failure(explore)
                if explore.decision is not None or explore.status in (
                    "failed",
                    "interrupted",
                ):
                    return explore

                # The explore turn is asked for a final result and told which
                # fields it holds, but not for JSON and not the schema itself,
                # so whether its last message happens to match is up to the
                # model. When it does, accepting it skips the extraction turn,
                # which regenerates the whole result against an uncached
                # context. The debug line below reports how often that lands.
                salvaged = self._salvage(explore.text)
                if salvaged is not None:
                    logger.debug(
                        "Explore output matches the schema; skipping extraction"
                    )
                    explore.text = salvaged
                    return explore

                extract = _TurnProgress(thread_id=explore.thread_id)
                extract_turn = await thread.turn(
                    _EXTRACT_PROMPT, **build_extract_turn_kwargs(self._options)
                )
                await self._consume(extract_turn, extract, budget=None)
                self._raise_for_transient_failure(extract)
            return _merge(explore, extract)
        except (KeyboardInterrupt, asyncio.CancelledError):
            self._dispatcher.emit(
                RunFinished(
                    subtype="cancelled",
                    stop_reason="cancelled",
                    num_turns=self._turns_used,
                    tool_errors=self._state.tool_errors,
                    duration_ms=self._elapsed_ms,
                    is_error=True,
                ),
                turn=self._state.turn_count,
            )
            raise
        except TransientError:
            raise
        except Exception as exc:
            if is_retryable_error(exc) or _looks_transient(exc):
                self._dispatcher.emit(
                    WarningEvent(message=f"Retrying after transient API error {exc}"),
                    turn=self._state.turn_count,
                )
                raise _transient_error(str(exc)) from exc
            raise AgentError(str(exc)) from exc

    async def _acquire_thread(
        self, codex: AsyncCodex, thread_kwargs: dict[str, Any]
    ) -> Any:
        """Resume this agent's thread, branch a fork's parent, or start fresh."""
        if self._thread_id is not None:
            return await codex.thread_resume(self._thread_id, **thread_kwargs)
        if self._fork_source_id is not None:
            return await codex.thread_fork(self._fork_source_id, **thread_kwargs)
        return await codex.thread_start(**thread_kwargs)

    async def _consume(
        self, turn: Any, progress: _TurnProgress, budget: int | None
    ) -> None:
        """Drain a turn's event stream, emitting events and updating progress.

        Args:
            turn: The active Codex turn handle.
            progress: Mutable state updated in place as the stream is consumed.
            budget: Max action items before interrupting the turn, or ``None`` to
                run uncapped (used for the tool-free extraction turn).
        """
        remaining = budget
        turn_events: list[AgentEvent] = []

        async for notif in turn.stream():
            for event in translate(notif):
                self._dispatcher.emit(event, turn=self._state.turn_count)
                advance_state(self._state, event)
                turn_events.append(event)
            method = method_of(notif)
            if method == "item/completed":
                root = completed_root(notif)
                root_type = getattr(root, "type", "")
                if root_type == "agentMessage":
                    text = getattr(root, "text", "") or ""
                    if text:
                        progress.text = text
                elif root_type in ACTION_ITEM_TYPES:
                    progress.action_items += 1
                    # Fire hooks at the action-item boundary (the codex
                    # analogue of the tool-result boundary the other backends
                    # use), so interrupt() lands between actions, not mid-tool.
                    decision = await self._fire_hooks(tuple(turn_events))
                    turn_events.clear()
                    if decision is not None:
                        progress.decision = decision
                        await _interrupt(turn)
                        return
                    if remaining is not None and progress.action_items >= remaining:
                        await _interrupt(turn)
                        progress.status = "interrupted"
                        return
            elif method == "thread/tokenUsage/updated":
                latest = total_breakdown(notif)
                if latest is not None:
                    progress.breakdown = latest
                    progress.requests += 1
                    self._account(progress)
            elif method == "turn/completed":
                status = status_value(getattr(turn_of(notif), "status", None))
                progress.status = status or progress.status
            elif method == "error" and not is_retrying(notif):
                error = error_of(notif)
                progress.error = error_message_of(notif) or progress.error
                progress.error_info = (
                    getattr(error, "codex_error_info", None) or progress.error_info
                )

    async def _fire_hooks(self, events: tuple[AgentEvent, ...]) -> TurnDecision | None:
        """Run the configured turn hooks for a completed top-level turn.

        Acts on the first hook that returns a decision (short-circuit). The
        reported turn is one less than the live count, which advance_state
        already incremented on this turn's TurnCompleted boundary.

        Args:
            events: The completed turn's events.
        """
        if not self._options.turn_hooks:
            return None
        ctx = TurnContext(turn=self._state.turn_count - 1, events=events)
        return await first_decision(self._options.turn_hooks, ctx)

    def _emit_run_finished(
        self, *, subtype: str, stop_reason: str, is_error: bool
    ) -> None:
        """Emit the run's single terminal RunFinished marker.

        Every exit path from ``run`` reports through here, since one analysis
        spans several Codex turns and only the run knows which turn was its
        last, plus the turn and tool-error tallies to report with it.

        Args:
            subtype: Terminal subtype for the run.
            stop_reason: Why the run stopped.
            is_error: Whether the terminal state is an error.
        """
        event = RunFinished(
            subtype=subtype,
            stop_reason=stop_reason,
            num_turns=self._turns_used,
            tool_errors=self._state.tool_errors,
            duration_ms=self._elapsed_ms,
            is_error=is_error,
        )
        self._dispatcher.emit(event, turn=self._state.turn_count)

    def _salvage(self, text: str | None) -> str | None:
        """Return the message's schema-JSON payload if it already validates.

        Tries the message as-is, then a fenced code block, then the outermost
        brace-delimited slice, so prose around the JSON doesn't defeat parsing.
        Whatever is returned validates as the output model, which is the bar the
        result has to clear. That is a looser bar than the extraction turn's
        strict schema, which additionally requires every field to be present:
        a payload leaving a defaulted field out is salvaged here but would not
        be produced there.

        Args:
            text: The explore turn's last agent message, if it had one.
        """
        if not text:
            return None
        for candidate in _json_candidates(text):
            try:
                payload = json.loads(candidate)
            except json.JSONDecodeError:
                continue
            try:
                self._options.output_model.model_validate(payload)
            except ValidationError:
                continue
            return candidate
        return None

    def _raise_for_transient_failure(self, progress: _TurnProgress) -> None:
        """Re-raise a failed turn as TransientError when its error is transient.

        Provider conditions like "model is at capacity" and structured
        ``codexErrorInfo`` overloads arrive as failed ``turn/completed``
        statuses rather than raised exceptions, so without this they would
        bypass the backoff wrapping ``_attempt`` and surface as terminal
        AgentError failures.

        Args:
            progress: The consumed turn's progress.

        Raises:
            TransientError: When the turn failed with a structured retryable
                error or a transient-looking message.
        """
        if progress.status != "failed":
            return
        retryable = _looks_retryable_error_info(progress.error_info) or (
            progress.error is not None
            and _looks_transient(RuntimeError(progress.error))
        )
        if retryable:
            detail = progress.error or "Codex turn failed"
            self._dispatcher.emit(
                WarningEvent(message=f"Retrying after transient turn failure {detail}"),
                turn=self._state.turn_count,
            )
            raise _transient_error(detail)

    def _validate(self, text: str) -> OutputT:
        """Parse a final agent message as the structured output, or fail.

        Args:
            text: The last completed agent-message text (the schema JSON).

        Raises:
            AgentError: If the text is not valid JSON or fails schema validation.
        """
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            detail = f"output was not valid JSON: {exc}"
            logger.warning("CodexAgent run failed: %s", detail)
            raise AgentError(detail) from exc
        try:
            return self._options.output_model.model_validate(payload)
        except ValidationError as exc:
            detail = (
                f"output failed validation as "
                f"{self._options.output_model.__name__}: {exc}"
            )
            logger.warning("CodexAgent run failed: %s", detail)
            raise AgentError(detail) from exc

    @property
    def _elapsed_ms(self) -> int:
        """Wall-clock milliseconds the in-flight run has spent, zero before it starts.

        Covers everything the run took, retry backoff and redirect segments
        included, since one terminal is reported for all of them. Codex reports
        no per-request API timing, so a terminal's api_duration stays unset.
        """
        if self._run_started is None:
            return 0
        return int((time.monotonic() - self._run_started) * 1000)

    @property
    def _turns_remaining(self) -> int | None:
        """Remaining turn budget for this run, or ``None`` when uncapped.

        Bounds the agent's whole loop, not each run; clamped to at least 1 so a
        fresh run always gets to take one action.
        """
        if self._options.max_turns is None:
            return None

        return max(1, self._options.max_turns - self._turns_used)

    @property
    def _budget_exhausted(self) -> bool:
        """Whether the configured turn cap is spent; never true when uncapped."""
        return (
            self._options.max_turns is not None
            and self._turns_used >= self._options.max_turns
        )

    def _account(self, progress: _TurnProgress) -> None:
        """Price one usage notification's delta and accumulate it immediately.

        Codex reports thread-cumulative usage snapshots. Summing them would
        repeatedly count earlier requests, so account only the delta against
        what this agent has already accounted.
        Price each request separately: a segment's summed prompt tokens can
        exceed a long-context threshold even when every request is short.
        A new thread resets the baseline. Costs remain genai-prices estimates.

        Args:
            progress: The turn's progress, carrying its latest snapshot,
                request count, and originating thread.
        """
        if progress.breakdown is None:
            return
        if progress.thread_id != self._accounted_thread:
            # A new thread resets the baseline. Open question for forks: if a
            # forked thread's cumulative total includes inherited parent
            # history, the child's first delta would overcount; needs live
            # verification before fork() gets heavy use (context_summarizer is
            # the only caller today).
            self._accounted_thread = progress.thread_id
            self._accounted = TokenUsage()
        total = to_token_usage(progress.breakdown, requests=0)
        usage = TokenUsage(
            input_tokens=max(0, total.input_tokens - self._accounted.input_tokens),
            output_tokens=max(0, total.output_tokens - self._accounted.output_tokens),
            cache_read_tokens=max(
                0, total.cache_read_tokens - self._accounted.cache_read_tokens
            ),
            cache_write_tokens=0,
            requests=1,
        )
        self._accounted = total
        if not (usage.input_tokens or usage.output_tokens or usage.cache_read_tokens):
            return  # A replayed cumulative snapshot must not be billed twice.
        spec = self._options.model.spec
        cost = request_cost(spec, usage)
        accumulate_usage(self._state, usage, cost)
        self._dispatcher.emit(
            Usage(usage=usage, cost_usd=cost, model=spec),
            turn=self._state.turn_count,
        )


def _json_candidates(text: str) -> Iterator[str]:
    """Yield candidate JSON slices of a message, most literal first."""
    stripped = text.strip()
    yield stripped
    fence = re.search(r"```(?:json)?\s*\n(.*?)\n\s*```", stripped, re.DOTALL)
    if fence:
        yield fence.group(1).strip()
    start, end = stripped.find("{"), stripped.rfind("}")
    if 0 <= start < end:
        yield stripped[start : end + 1]


async def _interrupt(turn: Any) -> None:
    """Interrupt the active turn, tolerating one that already finished.

    A turn hook can spend minutes deciding (the supervisor runs a whole agent)
    while the judged turn keeps streaming server-side, so the turn may have
    completed by the time the decision arrives; the runtime then rejects the
    interrupt with INVALID_REQUEST. The caller proceeds either way — the next
    segment simply resumes the finished thread.
    """
    with contextlib.suppress(InvalidRequestError):
        await turn.interrupt()


def _merge(explore: _TurnProgress, extract: _TurnProgress) -> _TurnProgress:
    """Combine the explore and extract turns into one run outcome.

    The structured result comes from the extraction turn; action-item counts add
    up across both, and an explore-phase error is preserved if extraction did not
    raise its own.

    Args:
        explore: The exploration turn's captured progress.
        extract: The extraction turn's captured progress.
    """
    return _TurnProgress(
        thread_id=explore.thread_id,
        status=extract.status,
        text=extract.text,
        breakdown=extract.breakdown,
        action_items=explore.action_items + extract.action_items,
        error=extract.error or explore.error,
        error_info=extract.error_info or explore.error_info,
        decision=explore.decision or extract.decision,
    )


async def _require_ephemeral_auth(codex: AsyncCodex) -> None:
    """Verify that managed policy permits an in-memory API-key login.

    Args:
        codex: The initialized Codex runtime that would handle the login.
    """
    # Managed requirements override --config, and the SDK has no public wrapper
    # for reading them from this app-server process.
    response = await codex._client.request(  # pylint: disable=protected-access
        "configRequirements/read",
        None,
        response_model=ConfigRequirementsReadResponse,
    )
    if "requirements" not in response.model_fields_set:
        raise AgentError("Could not verify Codex credential storage requirements.")
    if response.requirements is None:
        return
    storage_mode = response.requirements.cli_auth_credentials_store
    if (
        storage_mode is not None
        and storage_mode is not CliAuthCredentialsStoreMode.ephemeral
    ):
        raise AgentError(
            f"Codex policy requires {storage_mode.value} credential storage. "
            "Using OPENAI_API_KEY needs in-memory storage."
        )


def _codex_wif_configured() -> bool:
    """Whether the Codex runtime signs in through its own workload identity federation."""
    return bool(
        os.environ.get("OPENAI_FEDERATION_RULE_ID")
        and os.environ.get("OPENAI_IDENTITY_TOKEN_FILE")
    )


@contextlib.contextmanager
def _suppressed_env(names: Iterable[str]) -> Iterator[None]:
    """Temporarily remove ``names`` from ``os.environ``, restoring them after.

    The Codex SDK launches its runtime with ``os.environ.copy()``, so this is
    the only reliable way to keep a foreign provider's auth vars out of the
    runtime's inherited environment.

    Args:
        names: Environment variable names to suppress for the duration.
    """
    saved = {name: os.environ.pop(name) for name in names if name in os.environ}
    try:
        yield
    finally:
        os.environ.update(saved)


def _looks_retryable_error_info(error_info: Any) -> bool:
    """Whether Codex's structured error info is retryable.

    The SDK represents ``codexErrorInfo`` as either a string enum value or a
    single-key variant carrying details such as ``httpStatusCode``. Tests use
    ``SimpleNamespace`` stand-ins, so this accepts both generated pydantic
    models and plain containers.

    Args:
        error_info: The ``TurnError.codex_error_info`` payload from an error
            notification, if the SDK provided one.
    """
    value = _error_info_value(error_info)
    if value in _RETRYABLE_CODEX_ERROR_VALUES:
        return True

    root = getattr(error_info, "root", None)
    if root is not None and root is not error_info:
        return _looks_retryable_error_info(root)

    dumped = _model_dump(error_info)
    if dumped is not None and dumped is not error_info:
        return _looks_retryable_error_info(dumped)

    if isinstance(error_info, dict):
        for key, child in error_info.items():
            if key in _RETRYABLE_CODEX_ERROR_VALUES:
                return True
            if key in _RETRYABLE_CODEX_ERROR_VARIANTS:
                status = _http_status(child)
                return status is None or status in _RETRYABLE_HTTP_STATUSES
            if _looks_retryable_error_info(child):
                return True
    if isinstance(error_info, (list, tuple, set, frozenset)):
        return any(_looks_retryable_error_info(child) for child in error_info)
    return False


def _error_info_value(error_info: Any) -> str | None:
    """Return the string value for an enum-like Codex error info object.

    Args:
        error_info: A generated enum member, plain string, or another error-info
            value to inspect.
    """
    value = getattr(error_info, "value", error_info)
    return value if isinstance(value, str) else None


def _model_dump(value: Any) -> Any:
    """Dump a pydantic model to JSON-shaped data when supported.

    Args:
        value: A generated SDK model or arbitrary value to normalize.
    """
    dumper = getattr(value, "model_dump", None)
    if not callable(dumper):
        return None
    try:
        return dumper(mode="json", by_alias=True, exclude_none=True)
    except TypeError:
        return dumper()


def _http_status(value: Any) -> int | None:
    """Return an HTTP status code from a Codex error-info variant payload.

    Args:
        value: The details object or mapping nested under a Codex error-info
            variant key.
    """
    if isinstance(value, dict):
        status = value.get("httpStatusCode", value.get("http_status_code"))
    else:
        status = getattr(value, "http_status_code", None)
        if status is None:
            status = getattr(value, "httpStatusCode", None)
    return status if isinstance(status, int) else None


def _transient_error(detail: str) -> TransientError:
    """Build the transient error matching a failure message.

    Args:
        detail: The human-readable failure message to classify.
    """
    text = detail.lower()
    if any(phrase in text for phrase in _RATE_LIMIT_PHRASES):
        return RateLimitError(detail)
    return TransientError(detail)


def _looks_transient(exc: BaseException) -> bool:
    """Whether an error message reads like a retryable transient failure.

    A coarse fallback for transient errors the SDK's ``is_retryable_error`` does
    not classify (e.g. dropped connections surfaced as plain strings).

    Args:
        exc: The exception to inspect.
    """
    text = str(exc).lower()
    return any(phrase in text for phrase in _TRANSIENT_PHRASES)
