"""PydanticAIAgent: pydantic-ai-backed agent execution."""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import backoff
import httpx
import openai
from pydantic import BaseModel
from pydantic_ai import Agent, FunctionToolResultEvent, RunUsage
from pydantic_ai import AgentRunResult as PAIAgentRunResult
from pydantic_ai.exceptions import (
    ModelAPIError,
    ModelHTTPError,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
)
from pydantic_ai.messages import ModelRequest, ToolCallPart

from ..base import AbstractAgent, AgentError, EmptyHistoryError, looks_like_refusal
from ..events import RunFinished, TurnCompleted
from ..hooks import TurnContext, TurnDecision, first_decision
from ..options import Backend
from ..state import AgentState, accumulate_usage, advance_state
from .capabilities import CapabilityConfig, SubagentLifecycle
from .logging import translate_stream
from .model import PydanticAIModelConfig
from .pricing import RequestPricing
from .subagents import DELEGATE_TOOL_NAME, build_default_subagents, build_subagents
from .tools import ToolSession, build_filesystem_tools
from .toolsets import build_toolsets, filter_mcp_toolsets, filter_tools
from .usage import delta_usage, snapshot_usage, to_token_usage, usage_limits

if TYPE_CHECKING:
    from collections.abc import AsyncIterable, AsyncIterator, Sequence

    from pydantic_ai import AgentRun, AgentStreamEvent
    from pydantic_ai.capabilities import AbstractCapability
    from pydantic_ai.messages import ModelMessage, ModelRequestPart

    from ..event_log import EventDispatcher
    from ..events import AgentEvent
    from ..options import AgentOptions

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
# OpenAI raises a bare APIError (not APIStatusError) when an error chunk
# arrives mid-stream, so pydantic-ai never wraps it as ModelHTTPError and
# we can't dispatch on .status_code. Match these by the error body's `code`
# field instead — these mirror the retryable HTTP codes above.
_RETRYABLE_STREAM_ERROR_CODES = frozenset({"rate_limit_exceeded", "server_error"})
# TPM/RPM rate-limit errors sometimes arrive with no `code` field; match by
# message substring as a fallback.
_RETRYABLE_STREAM_ERROR_SUBSTRINGS = ("rate limit", "rate_limit")
# Anthropic mid-stream errors are wrapped by pydantic-ai as ModelAPIError
# (model_name + message string, no status code). The message embeds the
# Anthropic error envelope; match on its `type` field — these mirror the
# retryable HTTP statuses above (5xx, 429, 529).
_RETRYABLE_ANTHROPIC_ERROR_TYPES = (
    "api_error",
    "overloaded_error",
    "rate_limit_error",
)
_MAX_RETRIES = 5


class PydanticAIAgent[OutputT: BaseModel](AbstractAgent[OutputT]):
    """Agent interface wrapping a ``pydantic_ai.Agent``.

    Tracks message history, cumulative token usage, and filesystem tool
    session across successive ``run()`` calls so callers can continue the
    same conversation without re-threading per-call state.
    """

    def __init__(
        self,
        options: AgentOptions[OutputT],
        state: AgentState,
        dispatcher: EventDispatcher,
        *,
        initial_history: Sequence[ModelMessage] = (),
    ) -> None:
        if options.backend is not Backend.PYDANTIC_AI:
            raise ValueError("PydanticAIAgent requires the pydantic_ai backend")
        self.options = options
        self.state = state
        self._dispatcher = dispatcher
        # Seed the conversation from a prior agent's history so a fresh runner
        # can continue that session (e.g. the context summarizer summarizing
        # the analyzer's run). Empty by default for clean-slate agents.
        self.message_history: tuple[ModelMessage, ...] = tuple(initial_history)
        self.cumulative_usage: RunUsage = RunUsage()
        base_cwd = (options.cwd or Path.cwd()).resolve()
        self.tool_session: ToolSession = ToolSession(base_cwd=base_cwd, cwd=base_cwd)
        # The allow/deny lists cover the built-in tools, so caller-supplied
        # tools are granted as they are. MCP tools are granted per server, so
        # only the deny list reaches them.
        builtin_tools = build_filesystem_tools(
            options.cwd, env=options.env, session=self.tool_session
        )
        tools = [
            *filter_tools(
                builtin_tools, options.allowed_tools, options.disallowed_tools
            ),
            *options.additional_tools,
        ]
        mcp_toolsets = build_toolsets(options)
        shared_toolsets = filter_mcp_toolsets(
            mcp_toolsets,
            None,
            options.disallowed_tools,
        )
        # The pydantic backend reimplements the helper subagents Claude Code
        # provides natively; expose them on any unrestricted run
        # (``allowed_tools is None``), matching the native backend's built-ins.
        # A tool-restricted run (``allowed_tools=()``) gets none, as on the SDK.
        # Explicit definitions win over the defaults on a name collision.
        agents = dict(options.agents)
        if options.allowed_tools is None:
            for name, definition in build_default_subagents().items():
                agents.setdefault(name, definition)
        model_config = PydanticAIModelConfig.from_config(options.model)
        capabilities = CapabilityConfig.resolve(options.model)
        # Subagents are call-and-resume (matching Claude's consultative
        # semantics): the parent delegates and waits for the textual response,
        # then its own run continues. The harness owns the delegate tool; the
        # lifecycle capability restores the events it does not emit.
        agent_capabilities: list[AbstractCapability[None]] = list(capabilities.entries)
        pricing = RequestPricing(options.model.spec, state, dispatcher)
        agent_capabilities.append(pricing)
        if agents:
            agent_capabilities.append(
                build_subagents(agents, options, shared_toolsets, pricing=pricing)
            )
            agent_capabilities.append(
                SubagentLifecycle(
                    dispatcher,
                    state,
                    {name: d.description for name, d in agents.items()},
                    tool_name=DELEGATE_TOOL_NAME,
                )
            )
        self._agent: Agent[None, OutputT] = Agent(
            model_config.agent_model(),
            output_type=options.output_model,
            system_prompt=options.system_prompt,
            tools=tools,
            toolsets=shared_toolsets,
            model_settings=model_config.settings,
            capabilities=agent_capabilities,
            name=options.label or "agent",
            retries={"output": 5, "tools": 5},
            # Execute co-emitted tools so their results can inform the final
            # finding instead of silently skipping requested work.
            end_strategy="graceful",
        )

    def fork[NewT: BaseModel](
        self,
        *,
        options: AgentOptions[NewT],
        state: AgentState,
        dispatcher: EventDispatcher,
    ) -> PydanticAIAgent[NewT]:
        """Build a new agent seeded with this agent's conversation.

        Args:
            options: Full options for the child agent.
            state: Per-agent accounting for the child.
            dispatcher: Event dispatcher the child emits through.

        Raises:
            EmptyHistoryError: If this agent has no conversation to continue.
            ValueError: If the child options are incompatible with this
                backend.
        """
        if not self.message_history:
            raise EmptyHistoryError("cannot fork an agent with an empty history")

        return PydanticAIAgent(
            options,
            state,
            dispatcher,
            initial_history=self.message_history,
        )

    async def run(self, prompt: str) -> OutputT | None:
        """Run one agent turn and return its parsed structured output.

        Successive calls continue the same conversation, and the turn budget
        accumulates across them so the configured cap bounds the whole loop
        rather than each call. Configured turn hooks fire at each top-level
        turn boundary; a hook may redirect the run (continuing the same
        conversation with a new prompt as a fresh segment) or stop it.
        Transient failures are retried before being surfaced.

        Returns ``None`` when the turn ends without a result but not in error,
        such as reaching the turn limit, a hook stop, or producing no output.

        Args:
            prompt: The user prompt for this turn.

        Raises:
            AgentError: If the run fails.
        """
        prior = snapshot_usage(self.cumulative_usage)
        start = time.monotonic()
        start_turn = self.state.turn_count
        # Committed conversation for recovering history when a hook ends a
        # segment or ``agent.iter`` raises (e.g. on UsageLimitExceeded), when
        # ``result.all_messages()`` is unreachable. pydantic-ai rebinds
        # ``ctx.state.message_history`` to a fresh list on every model request,
        # so a reference captured at segment entry goes stale; ``_drive``
        # refreshes this snapshot at each turn boundary instead.
        recovered_history: list[ModelMessage] = []

        @backoff.on_exception(
            backoff.expo,
            (
                ModelHTTPError,
                ModelAPIError,
                openai.APIError,
                httpx.RemoteProtocolError,
                httpx.ReadError,
            ),
            giveup=_is_fatal_http_error,
            max_tries=_MAX_RETRIES,
            jitter=backoff.full_jitter,
            on_backoff=_on_backoff,
        )
        async def _attempt(
            segment_prompt: str,
        ) -> PAIAgentRunResult[object] | TurnDecision:
            # One conversation segment, ending either with a run result (its
            # natural end) or a hook's decision. The same cumulative usage and
            # turn budget are passed every segment, so a redirect never expands
            # the overall cap. Backoff retries replay only the current segment
            # against committed history, never a redirect already applied; a
            # replay re-streams the segment's turns, so hooks re-fire and must
            # tolerate that (the supervisor hook is persistent across calls).
            recovered_history.clear()
            async with self._agent:
                async with self._agent.iter(
                    segment_prompt,
                    message_history=(
                        list(self.message_history) if self.message_history else None
                    ),
                    usage=self.cumulative_usage,
                    usage_limits=usage_limits(self.options.max_turns),
                ) as agent_run:
                    # Seed with the pre-segment history as a fallback; _drive
                    # refreshes it with each turn's committed conversation.
                    recovered_history[:] = agent_run.ctx.state.message_history
                    decision = await self._drive(agent_run, recovered_history)
                    if decision is not None:
                        return decision
                    run_result = agent_run.result
                if run_result is None:  # pragma: no cover - always ends in an End node
                    raise RuntimeError("agent.iter ended without a result")
                return run_result

        try:
            segment_prompt = prompt
            while True:
                outcome = await _attempt(segment_prompt)
                if isinstance(outcome, TurnDecision):
                    # A hook ended this segment; recover the committed
                    # conversation so the next segment (or a later run)
                    # continues from it.
                    if recovered_history:
                        self.message_history = tuple(recovered_history)
                    if outcome.kind == "stop":
                        self._emit_run_finished(
                            start,
                            start_turn,
                            subtype="interrupted",
                            stop_reason="interrupted",
                            is_error=False,
                        )
                        return None
                    segment_prompt = outcome.prompt or ""
                    continue
                return self._finalize(outcome, start, start_turn)
        except UsageLimitExceeded:
            # Hitting the configured max-turn cap is a normal terminal state;
            # log it succinctly and let the caller treat it as "no output".
            # Subagent requests draw from the same budget, so the cap can trip
            # inside a delegation with the parent well short of this count.
            logger.info(
                "Hit the %s-request budget (parent turns plus subagent activity)",
                self.options.max_turns,
            )
            if recovered_history:
                self.message_history = tuple(recovered_history)
            self._emit_run_finished(
                start,
                start_turn,
                subtype="error_max_turns",
                stop_reason="max_turns",
                is_error=False,
            )
            return None
        except UnexpectedModelBehavior as exc:
            # Retry budget exhausted, or a provider protocol/safety error. End
            # the turn without output instead of aborting the run.
            logger.warning("Ending turn after unexpected model behavior: %s", exc)
            if recovered_history:
                self.message_history = tuple(recovered_history)
            self._emit_run_finished(
                start,
                start_turn,
                subtype="error",
                stop_reason="error",
                is_error=True,
            )
            return None
        except AgentError:
            # Output-validation failure already emitted RunFinished above;
            # propagate without re-wrapping.
            raise
        except (KeyboardInterrupt, asyncio.CancelledError):
            # BaseException, so not caught by ``except Exception``; still emit a
            # terminal RunFinished so the trace/log has a closing marker.
            self._emit_run_finished(
                start,
                start_turn,
                subtype="cancelled",
                stop_reason="cancelled",
                is_error=True,
            )
            raise
        except Exception as exc:  # pylint: disable=broad-exception-caught
            # Surface the message so callers can pattern-match HTTP-level
            # refusals the same way they match in-band model refusals.
            text = str(exc)
            # Refusals are policy responses, not bugs — skip the traceback.
            logger.warning(
                "Agent run failed: %s",
                exc,
                exc_info=not looks_like_refusal(text),
            )
            self._emit_run_finished(
                start,
                start_turn,
                subtype="error",
                stop_reason="error",
                is_error=True,
            )
            raise AgentError(text) from exc
        finally:
            # finally so KeyboardInterrupt / CancelledError (BaseException,
            # not caught above) still rolls partial usage into LoopState.
            delta = to_token_usage(delta_usage(self.cumulative_usage, prior))
            # RequestPricing has already priced each response at its model's
            # rates. Pricing this cumulative delta would choose context tiers
            # using the entire run and charge delegates at the parent's rate.
            accumulate_usage(self.state, delta, None)

    async def _drive(
        self,
        agent_run: AgentRun[None, OutputT],
        recovered_history: list[ModelMessage],
    ) -> TurnDecision | None:
        """Stream a segment's graph, emitting events and firing turn hooks.

        Streams every model-request and tool-call node so events surface in
        real time, accumulating each top-level turn's events. Hooks fire at
        call-tools-node completion, the only point it is valid to end the
        segment and re-enter. Refreshes the recovery snapshot at each turn
        boundary so a redirect resumes from a complete, valid conversation.
        Returns the first non-None hook decision, or None when the segment
        runs to its natural end.

        Args:
            agent_run: The active pydantic-ai run to iterate.
            recovered_history: Mutable snapshot refreshed with each turn's
                committed conversation for post-segment recovery.
        """
        turn_events: list[AgentEvent] = []

        def record(event: AgentEvent) -> None:
            self._dispatcher.emit(event, turn=self.state.turn_count)
            advance_state(self.state, event)
            turn_events.append(event)

        async for node in agent_run:
            if Agent.is_model_request_node(node):
                async with node.stream(agent_run.ctx) as request_stream:
                    async for event in translate_stream(request_stream):
                        record(event)
            elif Agent.is_call_tools_node(node):
                # Emit the turn boundary before the tool executions stream, so
                # the turn line precedes its tool results (correct grouping).
                record(
                    TurnCompleted(
                        tools=tuple(
                            part.tool_name
                            for part in node.model_response.parts
                            if isinstance(part, ToolCallPart)
                        )
                    )
                )
                tool_returns: list[ModelRequestPart] = []
                async with node.stream(agent_run.ctx) as tool_stream:
                    async for event in translate_stream(
                        _tee_tool_returns(tool_stream, tool_returns)
                    ):
                        record(event)
                recovered_history[:] = _committed_history(agent_run, tool_returns)
                decision = await self._fire_hooks(tuple(turn_events))
                turn_events = []
                if decision is not None:
                    return decision
        return None

    async def _fire_hooks(self, events: tuple[AgentEvent, ...]) -> TurnDecision | None:
        """Run the configured turn hooks for a completed top-level turn.

        Acts on the first hook that returns a decision (short-circuit). The
        reported turn is one less than the live count, which advance_state
        already incremented on this turn's boundary.

        Args:
            events: The completed turn's events.
        """
        if not self.options.turn_hooks:
            return None
        ctx = TurnContext(turn=self.state.turn_count - 1, events=events)
        return await first_decision(self.options.turn_hooks, ctx)

    def _finalize(
        self,
        result: PAIAgentRunResult[object],
        start: float,
        start_turn: int,
    ) -> OutputT | None:
        """Extract the output from a run that reached its end and mark it done.

        Args:
            result: The completed run result.
            start: ``time.monotonic`` reading captured when the run began.
            start_turn: ``state.turn_count`` captured when the run began.

        Raises:
            AgentError: If the raw output fails validation.
        """
        self.message_history = tuple(result.all_messages())
        output = (
            result.output
            if isinstance(result.output, self.options.output_model)
            else None
        )
        if output is None and result.output is not None:
            # Re-validate raw output (provider may emit a dict that bypassed
            # pydantic-ai's typed wrapper); a failure is a real error, not a
            # benign "no output", so raise rather than return None.
            try:
                output = self.options.output_model.model_validate(result.output)
            except Exception as exc:  # pylint: disable=broad-exception-caught
                text = (
                    f"output failed validation as "
                    f"{self.options.output_model.__name__}: {exc}"
                )
                logger.warning("%s", text)
                self._emit_run_finished(
                    start,
                    start_turn,
                    subtype="error",
                    stop_reason="error",
                    is_error=True,
                )
                raise AgentError(text) from exc
        self._emit_run_finished(
            start,
            start_turn,
            subtype="success",
            stop_reason="end_turn",
            is_error=False,
        )
        return output

    def _emit_run_finished(
        self,
        start: float,
        start_turn: int,
        *,
        subtype: str,
        stop_reason: str,
        is_error: bool,
    ) -> None:
        """Emit the terminal ``RunFinished`` event for this run.

        Args:
            start: ``time.monotonic`` reading captured when the run began.
            start_turn: ``state.turn_count`` captured when the run began, so the
                turns taken this run (the delta) can be reported — matching the
                native backend's per-run count rather than the configured cap.
            subtype: Dashboard result subtype (e.g. ``success``).
            stop_reason: Why the run stopped (e.g. ``end_turn``).
            is_error: Whether the run ended in error.
        """
        # pydantic-ai exposes no API-vs-wall-clock split, so the two durations
        # are the same wall-clock figure.
        duration_ms = int((time.monotonic() - start) * 1000)
        event = RunFinished(
            subtype=subtype,
            stop_reason=stop_reason,
            num_turns=self.state.turn_count - start_turn,
            tool_errors=self.state.tool_errors,
            duration_ms=duration_ms,
            api_duration_ms=duration_ms,
            is_error=is_error,
        )
        self._dispatcher.emit(event, turn=self.state.turn_count)


async def _tee_tool_returns(
    stream: AsyncIterable[AgentStreamEvent],
    sink: list[ModelRequestPart],
) -> AsyncIterator[AgentStreamEvent]:
    """Pass a tool-call node's stream through while collecting its tool returns.

    Records each tool result part into sink as it flows past, leaving the
    stream unchanged for the caller to translate.

    Args:
        stream: The tool-call node's pydantic-ai event stream.
        sink: List each streamed tool result part is appended to.
    """
    async for event in stream:
        if isinstance(event, FunctionToolResultEvent):
            sink.append(event.part)
        yield event


def _committed_history(
    agent_run: AgentRun[Any, Any], tool_returns: list[ModelRequestPart]
) -> list[ModelMessage]:
    """Snapshot the run's conversation through a completed tool-call turn.

    pydantic-ai commits a turn's tool-return parts to the message history only
    when the following model request runs, so the boundary snapshot appends
    those returns itself. This yields a conversation with no unprocessed tool
    calls, which a redirected segment can resume from without the model
    provider rejecting a dangling tool call.

    Args:
        agent_run: The active pydantic-ai run.
        tool_returns: The tool result parts streamed during this turn.
    """
    history = list(agent_run.ctx.state.message_history)
    if tool_returns:
        history.append(ModelRequest(parts=list(tool_returns)))
    return history


def _on_backoff(details: Any) -> None:
    logger.warning(
        "Retrying after %.1fs (attempt %d/%d): %s",
        details["wait"],
        details["tries"],
        _MAX_RETRIES,
        details["exception"],
    )


def _is_fatal_http_error(exc: Exception) -> bool:
    if isinstance(exc, (httpx.RemoteProtocolError, httpx.ReadError)):
        # Mid-stream connection drops ("incomplete chunked read", socket reset
        # during read) — always transient.
        return False
    if isinstance(exc, ModelHTTPError):
        return exc.status_code not in _RETRYABLE_STATUS_CODES
    if isinstance(exc, ModelAPIError):
        msg = str(exc)
        return not any(t in msg for t in _RETRYABLE_ANTHROPIC_ERROR_TYPES)
    if isinstance(exc, openai.APIStatusError):
        # pydantic-ai should have wrapped this; treat as fatal if it slips through.
        return True
    if isinstance(exc, openai.APIError):
        if exc.code in _RETRYABLE_STREAM_ERROR_CODES:
            return False
        msg = str(exc).lower()
        return not any(s in msg for s in _RETRYABLE_STREAM_ERROR_SUBSTRINGS)
    return True
