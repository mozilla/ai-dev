"""Normalized event model shared by every backend.

Each backend (Claude Agent SDK, Codex SDK, pydantic-ai) emits its own
streaming shapes.
Per-backend translators map those onto the small, stable vocabulary defined
here, so the sinks in :mod:`agentbackend.event_log` see one shape
regardless of provider.

Every event a run produces is wrapped in an :class:`EventEnvelope` (monotonic
sequence, timestamp) and can be serialized to a single JSONL line.
"""

from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any, ClassVar

from .usage import TokenUsage


class EventBase:
    """Mixin giving every event a stable ``type`` tag and a ``to_dict``."""

    type: ClassVar[str]

    def to_dict(self) -> dict[str, Any]:
        """Serialize this event to a JSON-able dict, dropping ``None`` fields."""
        out: dict[str, Any] = {"type": self.type}
        for f in dataclasses.fields(self):  # type: ignore[arg-type]
            value = getattr(self, f.name)
            if value is None:
                continue
            out[f.name] = _jsonable(value)
        return out


@dataclass
class ContextCompacted(EventBase):
    """The provider compacted the conversation context."""

    type: ClassVar[str] = "context_compacted"
    trigger: str = "unknown"
    pre_tokens: int | None = None


@dataclass
class Error(EventBase):
    """An error surfaced during the run."""

    type: ClassVar[str] = "error"
    message: str = ""
    error_type: str | None = None


@dataclass
class RunFinished(EventBase):
    """A run reached a terminal state."""

    type: ClassVar[str] = "run_finished"
    subtype: str | None = None
    stop_reason: str | None = None
    num_turns: int = 0
    tool_errors: int = 0
    duration_ms: int = 0
    api_duration_ms: int = 0
    is_error: bool = False


@dataclass
class StructuredOutput(EventBase):
    """The model supplied a structured-output payload via the output tool."""

    type: ClassVar[str] = "structured_output"
    id: str | None = None
    value: Any = None


@dataclass
class SubagentEnded(EventBase):
    """A subagent task ended with a terminal status."""

    type: ClassVar[str] = "subagent_ended"
    status: str = ""
    task_id: str = ""
    summary: str | None = None


@dataclass
class SubagentStarted(EventBase):
    """A subagent task began."""

    type: ClassVar[str] = "subagent_started"
    task_id: str = ""
    description: str = ""


@dataclass
class Text(EventBase):
    """A completed assistant text item."""

    type: ClassVar[str] = "text"
    text: str = ""


@dataclass
class Thinking(EventBase):
    """A completed model reasoning / extended-thinking item."""

    type: ClassVar[str] = "thinking"
    text: str = ""
    redacted_bytes: int | None = None


@dataclass
class ToolCall(EventBase):
    """The model invoked a tool."""

    type: ClassVar[str] = "tool_call"
    id: str | None = None
    name: str | None = None
    input: dict[str, Any] | None = None


@dataclass
class ToolResult(EventBase):
    """A tool returned a result (or an error) for an earlier call."""

    type: ClassVar[str] = "tool_result"
    id: str | None = None
    name: str | None = None
    output: str | None = None
    is_error: bool = False


@dataclass
class TurnCompleted(EventBase):
    """An assistant turn boundary.

    Carries the turn's tool list (the boundary signal and the tool names
    arrive together, so the sink stays trivial) and, when present, a
    provider-reported API error for the turn. The per-turn duration shown on
    the dashboard turn line is computed by the sink, not carried here.

    ``top_level`` is False for a nested subagent turn (one whose provider
    message carried a parent tool-use id); the sink prints its turn line but
    does not advance the run's turn counter, so subagent turns don't inflate it.
    """

    type: ClassVar[str] = "turn_completed"
    tools: tuple[str, ...] = ()
    error: str | None = None
    top_level: bool = True


@dataclass
class Usage(EventBase):
    """Per-request token usage and cost for one model call."""

    type: ClassVar[str] = "usage"
    usage: TokenUsage = field(default_factory=TokenUsage)
    cost_usd: float | None = None
    model: str = ""


@dataclass
class WarningEvent(EventBase):
    """A non-fatal warning surfaced during the run."""

    type: ClassVar[str] = "warning"
    message: str = ""


AgentEvent = (
    ContextCompacted
    | Error
    | RunFinished
    | StructuredOutput
    | SubagentEnded
    | SubagentStarted
    | Text
    | Thinking
    | ToolCall
    | ToolResult
    | TurnCompleted
    | Usage
    | WarningEvent
)


@dataclass
class EventEnvelope:
    """A single event tagged with its sequence, turn, and timestamp."""

    sequence: int
    turn: int
    timestamp: str
    event: AgentEvent

    def to_dict(self) -> dict[str, Any]:
        """Serialize the envelope (and its event) to a JSON-able dict."""
        return {
            "sequence": self.sequence,
            "turn": self.turn,
            "timestamp": self.timestamp,
            "event": self.event.to_dict(),
        }

    def to_json(self) -> str:
        """Serialize the envelope to a single-line JSON string."""
        return json.dumps(self.to_dict(), ensure_ascii=False)


def utcnow_iso() -> str:
    """Return the current UTC time as an ISO-8601 string."""
    return datetime.now(UTC).isoformat()


def _jsonable(value: Any) -> Any:
    """Convert an arbitrary value into a best-effort JSON-serializable form.

    Args:
        value: The value to convert.
    """
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Enum):
        return value.value
    if hasattr(value, "model_dump"):  # pydantic BaseModel
        try:
            return value.model_dump(mode="json")
        except Exception:  # pylint: disable=broad-exception-caught
            return value.model_dump()
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {k: _jsonable(v) for k, v in dataclasses.asdict(value).items()}
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return str(value)
