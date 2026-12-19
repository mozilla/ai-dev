"""Event dispatch and the sinks that render it.

A backend emits agentbackend.events events into an EventDispatcher, which
wraps each one in an EventEnvelope (sequence, turn, and timestamp) and fans it
out to its sinks.

Two sinks ship here:

- LoggerSink renders events as a human-readable, line-oriented log on this
  module's logger; the host decides where that goes. Hosts parse the line
  format, so it is a stable interface. The sink owns the presentation
  bookkeeping: turn batching, heartbeats, the Result line.
- JsonlTraceSink writes one envelope per line to a JSONL trace file.
"""

from __future__ import annotations

import json
import logging
import time
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from .events import (
    ContextCompacted,
    Error,
    EventEnvelope,
    StructuredOutput,
    SubagentEnded,
    SubagentStarted,
    Text,
    Thinking,
    ToolCall,
    ToolResult,
    TurnCompleted,
    Usage,
    WarningEvent,
    utcnow_iso,
)
from .events import RunFinished as RunFinishedEvent

if TYPE_CHECKING:
    from collections.abc import MutableMapping, Sequence
    from pathlib import Path
    from typing import Any, TextIO

    from .events import AgentEvent

logger = logging.getLogger(__name__)

TRUNCATE_LIMIT = 200
HEARTBEAT_INTERVAL = 30


class LabeledLogger(logging.LoggerAdapter[logging.Logger]):
    """A logger adapter that prefixes every message with an agent label."""

    def __init__(self, base: logging.Logger, label: str) -> None:
        """Wrap a logger to prefix messages with a label.

        Args:
            base: The underlying logger to delegate to.
            label: The identifier prefixed to every message.
        """
        super().__init__(base, {})
        self._label = label

    def process(
        self, msg: Any, kwargs: MutableMapping[str, Any]
    ) -> tuple[Any, MutableMapping[str, Any]]:
        """Prefix the message with the configured label.

        Args:
            msg: The log message.
            kwargs: The logging call's keyword arguments, passed through.
        """
        return f"{self._label} {msg}", kwargs


class EventSink(ABC):
    """A consumer of enveloped events."""

    @abstractmethod
    def handle(self, env: EventEnvelope) -> None:
        """Process one enveloped event."""

    @abstractmethod
    def close(self) -> None:
        """Release any resources held by the sink."""


class LoggerSink(EventSink):
    """Render events as the human-readable log line stream.

    Writes to this module's logger in a line format hosts parse, so a change
    to it is a breaking one. Holds no run state: it labels lines with the turn
    stamped on each envelope and reads terminal fields off the run-finished
    event. Keeps only its own presentation scratch — the last-seen turn,
    stream-event count, MCP tool-use ids, active subagent tasks, and the
    heartbeat and turn timers.
    """

    def __init__(self, label: str = "", *, log_tool_io: bool = False) -> None:
        """Reset per-run presentation scratch.

        Args:
            label: Identifier prefixed to every log line; empty for no prefix.
            log_tool_io: Log each tool call's input and each MCP tool result
                at DEBUG.
        """
        self._log_tool_io = log_tool_io
        self._logger: logging.Logger | LabeledLogger = (
            LabeledLogger(logger, label) if label else logger
        )
        self._turn = 0
        self._stream_events = 0
        self._mcp_ids: set[str] = set()
        self._active_tasks: dict[str, str] = {}
        self._last_heartbeat = time.monotonic()
        self._last_turn_time = time.monotonic()

    def close(self) -> None:
        """No resources to release; the logger outlives the sink."""

    def handle(self, env: EventEnvelope) -> None:
        """Render one event as a log line and advance presentation state.

        Args:
            env: The enveloped event to render.
        """
        event = env.event
        # Adopt this envelope's turn before the heartbeat check so a heartbeat
        # labels the turn currently streaming, then render the event with it.
        self._turn = env.turn
        self._maybe_heartbeat()
        if isinstance(event, ToolCall):
            self._on_tool_call(event)
        elif isinstance(event, ToolResult):
            self._on_tool_result(event)
        elif isinstance(event, Thinking):
            self._stream_events += 1
            self._on_thinking(event)
        elif isinstance(event, Text):
            self._stream_events += 1
            if event.text.strip():
                self._logger.info("Turn %d text: %s", self._turn, event.text.strip())
        elif isinstance(event, TurnCompleted):
            self._on_turn_completed(event)
        elif isinstance(event, SubagentStarted):
            self._active_tasks[event.task_id] = event.description
            self._logger.info(
                "Subagent started [%s]: %s", event.task_id, event.description
            )
        elif isinstance(event, SubagentEnded):
            self._active_tasks.pop(event.task_id, None)
            self._logger.info(
                "Subagent %s [%s]: %s",
                event.status,
                event.task_id,
                event.summary or "(no summary)",
            )
        elif isinstance(event, ContextCompacted):
            self._logger.info(
                "Context compacted (%s), pre-compaction tokens: %s",
                event.trigger,
                f"{event.pre_tokens:,}" if event.pre_tokens is not None else "unknown",
            )
        elif isinstance(event, StructuredOutput):
            self._on_structured_output(event)
        elif isinstance(event, WarningEvent):
            self._logger.warning("%s", event.message)
        elif isinstance(event, Error):
            self._logger.warning("Error: %s", event.message)
        elif isinstance(event, Usage):
            self._on_usage(event)
        elif isinstance(event, RunFinishedEvent):
            self._on_run_finished(event)

    def _maybe_heartbeat(self) -> None:
        """Emit a heartbeat line if ``HEARTBEAT_INTERVAL`` has elapsed."""
        now = time.monotonic()
        if now - self._last_heartbeat >= HEARTBEAT_INTERVAL:
            self._logger.info(
                "Heartbeat: streaming turn %d (%d events, %ds since last turn)",
                self._turn,
                self._stream_events,
                int(now - self._last_turn_time),
            )
            self._last_heartbeat = now

    def _on_tool_call(self, event: ToolCall) -> None:
        """Track MCP tool-use ids and, when asked to, log the invocation.

        Args:
            event: The tool-call event.
        """
        self._stream_events += 1
        if event.id and event.name and event.name.startswith("mcp__"):
            self._mcp_ids.add(event.id)
        if self._log_tool_io:
            self._logger.debug("Tool: %s, Input: %s", event.name, event.input)

    def _on_tool_result(self, event: ToolResult) -> None:
        """Log a tool error, or when asked to, an MCP tool result.

        Args:
            event: The tool-result event.
        """
        self._stream_events += 1
        if event.is_error:
            self._logger.info(
                "Tool error [%s]: %s",
                event.id,
                _truncate(event.output or ""),
            )
        elif self._log_tool_io and event.id in self._mcp_ids:
            self._logger.debug("Tool result [%s]: %s", event.id, event.output)

    def _on_thinking(self, event: Thinking) -> None:
        """Log a thinking line, or a redacted-bytes marker for hidden reasoning.

        Args:
            event: The thinking event.
        """
        if event.text.strip():
            self._logger.info("Turn %d thinking: %s", self._turn, event.text.strip())
        elif event.redacted_bytes:
            # Encrypted reasoning the provider round-trips but doesn't expose;
            # surface it so the turn isn't silently empty.
            self._logger.info(
                "Turn %d thinking: [redacted %d bytes]",
                self._turn,
                event.redacted_bytes,
            )

    def _on_turn_completed(self, event: TurnCompleted) -> None:
        """Log the batched turn line with its duration.

        Args:
            event: The turn-boundary event carrying the turn's tool list.
        """
        now = time.monotonic()
        wait_secs = int(now - self._last_turn_time)
        self._logger.info(
            "Turn %d, tools: [%s] (%ds)",
            self._turn,
            ", ".join(event.tools),
            wait_secs,
        )
        if event.error:
            self._logger.warning("Turn %d API error: %s", self._turn, event.error)
        self._stream_events = 0
        self._last_heartbeat = now
        self._last_turn_time = now

    def _on_structured_output(self, event: StructuredOutput) -> None:
        """Log the structured-output payload as pretty-printed JSON.

        Args:
            event: The structured-output event.
        """
        try:
            pretty = json.dumps(event.value, indent=2, default=str)
        except (TypeError, ValueError):
            pretty = str(event.value)
        self._logger.info("StructuredOutput input [%s]:\n%s", event.id, pretty)

    def _on_usage(self, event: Usage) -> None:
        """Log the per-request usage line, with cost or a no-pricing note.

        Args:
            event: The usage event carrying the call's token counts and cost.
        """
        u = event.usage
        if event.cost_usd is not None:
            self._logger.info(
                "Result: requests=%d, input=%s tokens (%s cache-write, %s cache-read),"
                " output=%s tokens, cost=$%.4f",
                u.requests,
                f"{u.input_tokens:,}",
                f"{u.cache_write_tokens:,}",
                f"{u.cache_read_tokens:,}",
                f"{u.output_tokens:,}",
                event.cost_usd,
            )
        else:
            self._logger.info(
                "Result: requests=%d, input=%s tokens (%s cache-write, %s cache-read),"
                " output=%s tokens, no pricing for %r",
                u.requests,
                f"{u.input_tokens:,}",
                f"{u.cache_write_tokens:,}",
                f"{u.cache_read_tokens:,}",
                f"{u.output_tokens:,}",
                event.model,
            )

    def _on_run_finished(self, event: RunFinishedEvent) -> None:
        """Log the terminal ``Result:`` line, warning first on orphaned subagents.

        Args:
            event: The run-finished event carrying the run's terminal fields.
        """
        if self._active_tasks:
            self._logger.warning(
                "Orphaned subagents at completion: %s",
                ", ".join(f"{tid}={desc}" for tid, desc in self._active_tasks.items()),
            )
        self._logger.info(
            "Result: subtype=%s, stop_reason=%s, turns=%d, tool_errors=%d, "
            "duration=%ds, api_duration=%ds, is_error=%s",
            event.subtype,
            event.stop_reason,
            event.num_turns,
            event.tool_errors,
            event.duration_ms // 1000,
            event.api_duration_ms // 1000,
            event.is_error,
        )


class JsonlTraceSink(EventSink):
    """Append each enveloped event as one JSON line to a trace file."""

    def __init__(self, path: Path) -> None:
        """Open the trace file for writing.

        Args:
            path: Destination path for the JSONL trace.
        """
        self._handle: TextIO = path.open("w", encoding="utf-8")

    def handle(self, env: EventEnvelope) -> None:
        """Write one envelope as a JSON line and flush."""
        self._handle.write(env.to_json() + "\n")
        self._handle.flush()

    def close(self) -> None:
        """Close the underlying trace file."""
        self._handle.close()


class EventDispatcher:
    """Wrap emitted events in envelopes and fan them out to sinks."""

    def __init__(self, sinks: Sequence[EventSink]) -> None:
        """Store the sinks; start the envelope sequence at zero.

        Args:
            sinks: Sinks each emitted event is fanned out to, in order.
        """
        self._sinks: tuple[EventSink, ...] = tuple(sinks)
        self._sequence = 0

    def emit(self, event: AgentEvent, *, turn: int = 0) -> None:
        """Envelope *event* (stamped with *turn*) and fan it out to every sink.

        Args:
            event: The event to envelope and dispatch.
            turn: The agent's current turn, stamped onto the envelope. The
                dispatcher records it but does not compute it (it holds no state).
        """
        env = EventEnvelope(
            sequence=self._sequence,
            turn=turn,
            timestamp=utcnow_iso(),
            event=event,
        )
        self._sequence += 1
        for sink in self._sinks:
            try:
                sink.handle(env)
            except OSError as exc:
                # Isolate I/O failures (e.g. a full disk writing the trace) so a
                # non-essential sink can't abort the run or starve the others.
                logger.warning(
                    "Event sink %s failed on %s: %s",
                    type(sink).__name__,
                    event.type,
                    exc,
                )

    def close(self) -> None:
        """Close every sink."""
        for sink in self._sinks:
            try:
                sink.close()
            except BaseException as exc:
                logger.warning(
                    "Event sink %s failed to close: %s",
                    type(sink).__name__,
                    exc,
                )


def _truncate(text: str, limit: int = TRUNCATE_LIMIT) -> str:
    """Truncate *text* to *limit* characters with an ellipsis suffix."""
    if len(text) <= limit:
        return text
    return f"{text[:limit]}…"
