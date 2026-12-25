"""AnthropicAgent: the native backend's Anthropic engine (claude-agent-sdk)."""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import replace
from typing import TYPE_CHECKING

import backoff
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeSDKClient,
    ResultMessage,
    UserMessage,
)
from pydantic import BaseModel, ValidationError

from ..base import AbstractAgent, AgentError, EmptyHistoryError, SignalTerminatedError
from ..cost import request_cost
from ..events import RunFinished, Usage, WarningEvent
from ..hooks import TurnContext, TurnDecision, first_decision
from ..options import Backend
from ..state import AgentState, accumulate_usage, advance_state
from ..usage import TokenUsage
from .logging import translate
from .options import build_anthropic_agent_options, system_prompt_file
from .usage import sum_model_usage, to_token_usage

if TYPE_CHECKING:
    from claude_agent_sdk import ClaudeAgentOptions

    from ..event_log import EventDispatcher
    from ..events import AgentEvent
    from ..options import AgentOptions

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504, 529})
_MAX_RETRIES = 3

# The SDK prefixes a killed-CLI failure with this exact text. The CLI's control
# protocol reports the shell convention (137 SIGKILL, 143 SIGTERM); the
# subprocess transport reports asyncio's negative returncode (-9, -15).
_SIGNAL_FAILURE_PREFIX = "Command failed with exit code "
_SIGNALS_BY_EXIT_CODE: dict[int, int] = {137: 9, 143: 15, -9: 9, -15: 15}


# Errors that arrive without an HTTP status but can never succeed on a retry.
# Matched against the error text, lowercased.
_PERMANENT_ERROR_TEXT = ("prompt is too long", "context length exceeded")


class TransientError(RuntimeError):
    """A retryable native run: the CLI surfaced a transient API error."""


class AnthropicAgent[OutputT: BaseModel](AbstractAgent[OutputT]):
    """Anthropic agent wrapper using the claude_agent_sdk."""

    def __init__(
        self,
        options: AgentOptions[OutputT],
        state: AgentState,
        dispatcher: EventDispatcher,
        *,
        resume_session_id: str | None = None,
    ) -> None:
        """Validate native-backend support and store run configuration.

        Args:
            options: Options for the agent.
            state: Per-agent accounting for usage and cost.
            dispatcher: Event dispatcher this agent emits through.
            resume_session_id: Parent session a forked agent branches from on
                its first ``run()`` (set by ``fork()``); ``None`` for a fresh agent.

        Raises:
            ValueError: If the backend is not native, or the parent or any
                subagent model provider is not Anthropic.
        """
        if options.backend is not Backend.NATIVE:
            raise ValueError("AnthropicAgent requires the native backend")
        if options.model.provider != "anthropic":
            raise ValueError("AnthropicAgent requires an anthropic model")
        for name, subagent in options.agents.items():
            if subagent.model is not None and subagent.model.provider != "anthropic":
                raise ValueError(
                    f"AnthropicAgent subagent {name!r} requires an anthropic model"
                )

        self._options = options
        self._state = state
        self._dispatcher = dispatcher
        self._fork_source_id = resume_session_id
        self._session_id: str | None = None
        self._turns_used = 0
        self._base_options = build_anthropic_agent_options(options)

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
        if self._session_id is None:
            raise EmptyHistoryError("cannot fork an agent that has not run yet")

        return AnthropicAgent(
            options,
            state,
            dispatcher,
            resume_session_id=self._session_id,
        )

    async def run(self, prompt: str) -> OutputT | None:
        """Run one agent turn and return its parsed structured output.

        Successive calls continue the same conversation, and the turn budget
        accumulates across them so the configured cap bounds the whole loop
        rather than each call. Transient failures are retried before being
        surfaced.

        A run is made of one or more segments. A segment is one execution of
        the SDK loop (one client, driven to its terminal result). Configured
        turn hooks fire at each top-level turn boundary; a hook may stop the
        run, or redirect it, which interrupts the current segment and resumes
        the same session in a new one with the guidance prompt. An unsupervised
        run is a single segment.

        Returns ``None`` when the run ends without a result but not in error,
        such as reaching the turn limit, a hook stop, or producing no output.

        Args:
            prompt: The user prompt for this turn.

        Raises:
            AgentError: If the run fails.
        """
        segment_prompt = prompt
        while True:
            # A fork branches from the parent on its first run. Otherwise it
            # continues the agent's own session, or starts fresh when neither
            # is set. After the first segment, self._session_id is set, so
            # later segments resume from it.
            fork_session = self._session_id is None and self._fork_source_id is not None
            resume = self._fork_source_id if fork_session else self._session_id
            # The file outlives every CLI spawn of the segment, retries included.
            with system_prompt_file(self._options.system_prompt) as system_prompt:
                sdk_options = replace(
                    self._base_options,
                    system_prompt=system_prompt,
                    resume=resume,
                    fork_session=fork_session,
                    max_turns=self._turns_remaining,
                )

                try:
                    result, decision = await self._attempt(segment_prompt, sdk_options)
                except TransientError as exc:
                    logger.warning("AnthropicAgent run failed: %s", exc)
                    raise AgentError(str(exc)) from exc

            # Record where this segment left off so the next one resumes here
            # and the budget bounds the whole run. num_turns is per-segment
            # (verified for the interrupt terminal too), so summing is correct.
            self._session_id = result.session_id
            self._turns_used += result.num_turns

            if decision is not None:
                # A hook interrupted this segment: its outcome is abandoned for
                # the redirect or stop, and its terminal result is a benign
                # self-initiated stop, not a failure to raise or retry.
                if decision.kind == "stop":
                    self._emit_run_finished(
                        subtype="interrupted",
                        stop_reason="interrupted",
                        is_error=False,
                    )
                    return None
                # The turn cap bounds the whole loop, so a redirect can't
                # resume past it; without this an always-redirecting hook loops
                # forever because _turns_remaining clamps to 1. Report the same
                # error_max_turns terminal as the unsupervised cap-hit below,
                # since the interrupted segment dropped its own RunFinished.
                if self._budget_exhausted:
                    logger.info("Hit max turns (%s)", self._options.max_turns)
                    self._emit_run_finished(
                        subtype="error_max_turns",
                        stop_reason="max_turns",
                        is_error=False,
                    )
                    return None
                segment_prompt = decision.prompt or ""
                continue

            if result.subtype == "error_max_turns":
                # Hitting the configured max-turn cap is a normal terminal
                # state; log it succinctly and treat it as "no output".
                logger.info("Hit max turns (%s)", self._options.max_turns)
                return None
            if result.is_error:
                detail = _error_detail(result)
                logger.warning("AnthropicAgent run failed: %s", detail)
                raise AgentError(detail)
            if result.structured_output is None:
                return None

            try:
                return self._options.output_model.model_validate(
                    result.structured_output
                )
            except ValidationError as exc:
                detail = (
                    f"output failed validation as "
                    f"{self._options.output_model.__name__}: {exc}"
                )
                logger.warning("AnthropicAgent run failed: %s", detail)
                raise AgentError(detail) from exc

    @backoff.on_exception(
        backoff.expo,
        TransientError,
        max_tries=_MAX_RETRIES,
        jitter=backoff.full_jitter,
    )
    async def _attempt(
        self,
        prompt: str,
        sdk_options: ClaudeAgentOptions,
    ) -> tuple[ResultMessage, TurnDecision | None]:
        """Run one conversation segment, retrying transient API errors.

        Drives one SDK client to its terminal ResultMessage, firing turn hooks
        at each top-level turn's tool-result boundary. When a hook returns a
        decision the run is interrupted and drained to its (benign,
        self-initiated) terminal result, which is returned alongside the
        decision; the caller resumes the session for a redirect or stops. The
        CLI already retries transient
        errors internally; this is a coarse outer retry that re-runs the whole
        segment against the prior committed session on a retryable
        ``api_error_status``.

        Args:
            prompt: The user prompt for this segment.
            sdk_options: Fully resolved SDK options for the run.

        Raises:
            TransientError: On a retryable API error, to drive backoff.
            AgentError: If the stream produced no terminal ResultMessage.
        """
        result: ResultMessage | None = None
        decision: TurnDecision | None = None
        # Track per-request usage keyed by message id so an interrupted run still
        # reports approximate cost. A request emits several assistant messages with
        # the same cumulative usage, so keep the latest per id rather than summing,
        # which would double-count.
        partial: dict[str, TokenUsage] = {}
        turn_events: list[AgentEvent] = []
        try:
            async with ClaudeSDKClient(options=sdk_options) as client:
                await client.query(prompt)
                async for message in client.receive_response():
                    for event in translate(message):
                        # translate builds RunFinished from the SDK result and
                        # has no state; stamp the run's tool-error tally onto it
                        # so the Result line reports it. Drop it for a segment a
                        # hook interrupted: that terminal is intermediate, not
                        # the run's end, so the caller (or a later segment) emits
                        # the one terminal marker. Keep Usage so cost still accrues.
                        if isinstance(event, RunFinished):
                            if decision is not None:
                                continue
                            event.tool_errors = self._state.tool_errors
                        self._dispatcher.emit(event, turn=self._state.turn_count)
                        advance_state(self._state, event)
                        turn_events.append(event)
                    if (
                        isinstance(message, AssistantMessage)
                        and message.usage
                        and message.message_id
                    ):
                        partial[message.message_id] = to_token_usage(
                            message.usage, requests=1
                        )
                    if isinstance(message, ResultMessage):
                        result = message
                    # Fire hooks at the tool-result boundary (the UserMessage
                    # carrying a top-level turn's results), matching pydantic so
                    # the supervisor judges the same input and interrupt() lands
                    # between tools and the next request, not mid-tool. On a
                    # decision, interrupt and drain to the terminal result; the
                    # session stays resumable (verified).
                    if (
                        decision is None
                        and isinstance(message, UserMessage)
                        and message.parent_tool_use_id is None
                    ):
                        decision = await self._fire_hooks(tuple(turn_events))
                        turn_events = []
                        if decision is not None:
                            await client.interrupt()
        except (KeyboardInterrupt, asyncio.CancelledError):
            # On cancel there is no ResultMessage, so the translator never emits
            # RunFinished; emit a terminal marker here (parity with a completed
            # run and with the pydantic backend), then propagate.
            if result is None:
                event = RunFinished(
                    subtype="cancelled",
                    stop_reason="cancelled",
                    num_turns=self._turns_used,
                    tool_errors=self._state.tool_errors,
                    is_error=True,
                )
                self._dispatcher.emit(event, turn=self._state.turn_count)
            raise
        except Exception as exc:
            signum = _signum_from_exception(exc)
            if signum is not None:
                if result is None:
                    event = RunFinished(
                        subtype="signal",
                        stop_reason=f"signal_{signum}",
                        num_turns=self._turns_used,
                        tool_errors=self._state.tool_errors,
                        is_error=True,
                    )
                    self._dispatcher.emit(event, turn=self._state.turn_count)
                raise SignalTerminatedError(signum) from exc
            raise
        finally:
            self._account(result, partial)

        if result is None:
            raise AgentError("native run ended without a ResultMessage")

        # When a hook interrupts a segment, it ends in a benign self-initiated
        # error_during_execution result, not a transient failure to retry.
        if decision is None and _is_transient_error(result):
            # A dropped connection carries no HTTP status, so fall back to the
            # error text for a meaningful retry message.
            detail = (
                result.api_error_status
                if result.api_error_status is not None
                else _error_detail(result)
            )
            self._dispatcher.emit(
                WarningEvent(message=f"Retrying after transient API error {detail}"),
                turn=self._state.turn_count,
            )
            raise TransientError(f"transient API error {detail}")

        return result, decision

    async def _fire_hooks(self, events: tuple[AgentEvent, ...]) -> TurnDecision | None:
        """Run the configured turn hooks for a completed top-level turn.

        Acts on the first hook that returns a decision (short-circuit). The
        reported turn is one less than the live count, which advance_state
        already incremented on this turn's boundary.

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

        Used for a terminal a hook drove (stop or cap-hit-via-redirect), whose
        interrupted segment dropped its own RunFinished.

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
            is_error=is_error,
        )
        self._dispatcher.emit(event, turn=self._state.turn_count)

    @property
    def _turns_remaining(self) -> int | None:
        """Remaining turn budget, or ``None`` when uncapped.

        Bounds the agent's whole loop, not each run; clamped to at least 1
        because the SDK rejects a zero cap.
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

    def _account(
        self, result: ResultMessage | None, partial: dict[str, TokenUsage]
    ) -> None:
        """Roll this run's usage and cost into the shared loop state.

        Uses the SDK's cost estimate on completion. If the run was interrupted
        before completing, falls back to a genai-prices estimate of the
        per-request usage, which undercounts output.

        Args:
            result: The terminal ResultMessage, or ``None`` if interrupted.
            partial: Per-request usage during the run, keyed by message id.
        """
        spec = self._options.model.spec
        if result is None:
            estimate = TokenUsage()
            for usage in partial.values():
                estimate.incr(usage)
            cost = request_cost(spec, estimate)
            accumulate_usage(self._state, estimate, cost)
            self._dispatcher.emit(
                Usage(usage=estimate, cost_usd=cost, model=spec),
                turn=self._state.turn_count,
            )
            return

        # Prefer the per-model breakdown: ResultMessage.usage covers only the
        # main agent loop, while model_usage also covers Task subagents, so
        # its sums reconcile with total_cost_usd. Log the raw map so exports
        # can price per model (subagents may run a different model).
        if result.model_usage:
            usage = sum_model_usage(result.model_usage, requests=result.num_turns)
            logger.info(
                "ModelUsage: %s", json.dumps(result.model_usage, sort_keys=True)
            )
        else:
            usage = to_token_usage(result.usage or {}, requests=result.num_turns)
        cost = result.total_cost_usd
        if cost is None:
            logger.warning(
                "ResultMessage.total_cost_usd is None; falling back to genai-prices"
            )
            cost = request_cost(spec, usage)
        accumulate_usage(self._state, usage, cost)
        self._dispatcher.emit(
            Usage(usage=usage, cost_usd=cost, model=spec),
            turn=self._state.turn_count,
        )


def _signum_from_exception(exc: Exception) -> int | None:
    """Return the signal number for a signal-killed-subprocess failure, else None.

    Matches the SDK's signal-kill failure message and maps the reported exit
    code to a signal number.

    Args:
        exc: The exception to inspect.
    """
    msg = str(exc)
    if not msg.startswith(_SIGNAL_FAILURE_PREFIX):
        return None
    token = msg[len(_SIGNAL_FAILURE_PREFIX) :].split(maxsplit=1)[0]
    try:
        code = int(token)
    except ValueError:
        return None
    return _SIGNALS_BY_EXIT_CODE.get(code)


def _error_detail(result: ResultMessage) -> str:
    """Build a human-readable failure detail for an errored ResultMessage.

    Picks the most specific information available: an explicit error list, then
    the failing HTTP status, then the final result text (where a connection
    error message lands), falling back to the result subtype.

    Args:
        result: The terminal ResultMessage with ``is_error`` set.
    """
    if result.errors:
        return "; ".join(result.errors)
    if result.api_error_status is not None:
        return f"API error {result.api_error_status}"
    if result.result:
        return result.result
    return result.subtype


def _is_transient_error(result: ResultMessage) -> bool:
    """Whether an errored result is a retryable transient API failure.

    Detects a failed mid-run API call that is worth retrying: one that returned
    a retryable HTTP status (429/5xx), or one that got no HTTP response at all (a
    dropped connection, e.g. a closed socket). Non-retryable client errors (4xx),
    hitting the turn cap, and terminal run errors are not transient.

    An oversized prompt is the exception that the missing-status rule gets
    wrong. It arrives without an HTTP status, so it reads as a dropped
    connection, and every retry re-sends the prompt that was already too big
    and pays to cache it again. It cannot succeed, so it is not transient.

    Args:
        result: The terminal ResultMessage to classify.
    """
    if not result.is_error or result.subtype != "success":
        return False
    detail = _error_detail(result).lower()
    if any(text in detail for text in _PERMANENT_ERROR_TEXT):
        return False
    return (
        result.api_error_status is None
        or result.api_error_status in _RETRYABLE_STATUS_CODES
    )
