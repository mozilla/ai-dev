"""Translate Codex SDK stream notifications into normalized agent events."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from ..events import (
    ContextCompacted,
    Error,
    Text,
    Thinking,
    ToolCall,
    ToolResult,
    TurnCompleted,
    WarningEvent,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from ..events import AgentEvent

# Codex item types that represent an action the model took. Each is a
# top-level turn boundary: the translator closes it with a TurnCompleted so
# turn accounting and turn hooks work like the other backends, and the agent
# counts it toward the ``max_turns`` budget.
ACTION_ITEM_TYPES = frozenset(
    {
        "commandExecution",
        "mcpToolCall",
        "fileChange",
        "dynamicToolCall",
        "collabAgentToolCall",
        "webSearch",
        "imageView",
        "imageGeneration",
    }
)


def method_of(notif: Any) -> str:
    """Return a notification's method string (e.g. ``item/completed``)."""
    return getattr(notif, "method", "") or ""


def completed_root(notif: Any) -> Any:
    """Return the completed item's ``root`` model for an ``item/completed`` notif."""
    item = getattr(getattr(notif, "payload", None), "item", None)
    return getattr(item, "root", item)


def total_breakdown(notif: Any) -> Any:
    """Return the thread-cumulative ``TokenUsageBreakdown`` from a token-usage notif."""
    token_usage = getattr(getattr(notif, "payload", None), "token_usage", None)
    return getattr(token_usage, "total", None)


def turn_of(notif: Any) -> Any:
    """Return the ``Turn`` model carried by a ``turn/completed`` notif."""
    return getattr(getattr(notif, "payload", None), "turn", None)


def status_value(status: Any) -> str:
    """Return an enum status's ``.value`` (or its string form)."""
    return str(getattr(status, "value", status) or "")


def error_of(notif: Any) -> Any:
    """Return the ``TurnError`` carried by an ``error`` notification, if any.

    Args:
        notif: A single ``openai_codex`` stream notification.
    """
    return getattr(getattr(notif, "payload", None), "error", None)


def error_message_of(notif: Any) -> str | None:
    """Return the message from an ``error`` notification, if any."""
    return _error_message(error_of(notif))


def is_retrying(notif: Any) -> bool:
    """Whether an ``error`` notification's failure will be retried by the SDK."""
    return bool(getattr(getattr(notif, "payload", None), "will_retry", False))


def translate(notif: Any) -> Iterable[AgentEvent]:
    """Translate one Codex SDK notification into zero or more agent events.

    A turn boundary yields no event: one analysis spans several Codex turns
    (exploration, then extraction), so a per-turn terminal would mark the run
    finished more than once. The agent emits the run's single terminal itself,
    where the turn tallies and tool-error count it reports are known.

    Args:
        notif: A single ``openai_codex`` stream notification.
    """
    method = method_of(notif)
    if method == "item/completed":
        return _completed(completed_root(notif))
    if method == "error":
        message = error_message_of(notif) or "Codex error"
        if is_retrying(notif):
            return (WarningEvent(message=message),)
        return (Error(message=message, error_type="codex"),)
    return ()


def _completed(root: Any) -> list[AgentEvent]:
    root_type = getattr(root, "type", "")
    # The thread echoes the submitted prompt back as a completed userMessage
    # item; it is not model activity, so don't surface it as a tool call.
    if root_type == "userMessage":
        return []
    if root_type == "agentMessage":
        text = getattr(root, "text", "") or ""
        return [Text(text=text)] if text else []
    if root_type == "reasoning":
        text = _reasoning_text(root)
        return [Thinking(text=text)] if text else []
    if root_type == "plan":
        text = getattr(root, "text", "") or ""
        return [Thinking(text=text)] if text else []
    if root_type == "contextCompaction":
        return [ContextCompacted(trigger="codex")]
    events = _tool_events(root, root_type)
    if root_type in ACTION_ITEM_TYPES:
        tools = tuple(
            e.name for e in events if isinstance(e, ToolCall) and e.name is not None
        )
        events.append(TurnCompleted(tools=tools))
    return events


def _tool_events(root: Any, root_type: str) -> list[AgentEvent]:
    if root_type == "commandExecution":
        command = getattr(root, "command", None)
        status = status_value(getattr(root, "status", None))
        return [
            ToolCall(
                id=getattr(root, "id", None),
                name="command",
                input={"command": command} if command is not None else None,
            ),
            ToolResult(
                id=getattr(root, "id", None),
                name="command",
                output=getattr(root, "aggregated_output", None),
                is_error=status in {"failed", "declined"},
            ),
        ]
    if root_type == "mcpToolCall":
        error = getattr(root, "error", None)
        name = _tool_name(getattr(root, "server", None), getattr(root, "tool", None))
        return [
            ToolCall(
                id=getattr(root, "id", None),
                name=name,
                input=_as_dict(getattr(root, "arguments", None)),
            ),
            ToolResult(
                id=getattr(root, "id", None),
                name=name,
                output=_error_message(error)
                or _stringify(getattr(root, "result", None)),
                is_error=status_value(getattr(root, "status", None)) == "failed"
                or error is not None,
            ),
        ]
    if not root_type:
        return []
    # Other action items (file changes, web search, images, ...) surface as a
    # single tool call so they show up in the trace without bespoke handling.
    return [ToolCall(id=getattr(root, "id", None), name=root_type)]


def _reasoning_text(root: Any) -> str:
    parts = [str(v) for v in (getattr(root, "summary", None) or []) if v]
    parts += [str(v) for v in (getattr(root, "content", None) or []) if v]
    return "\n".join(parts)


def _tool_name(server: Any, tool: Any) -> str | None:
    """Return the normalized name for an MCP tool call.

    Codex reports the server and the tool separately, so they are joined into
    the ``mcp__<server>__<tool>`` name the other backends report for the same
    call. Log consumers match on that shape to recognize an MCP tool at all and
    to count the calls made to a given server's tools.

    Args:
        server: MCP server the call was routed to, if reported.
        tool: Tool invoked on that server.
    """
    if server and tool:
        return f"mcp__{server}__{tool}"
    return str(tool) if tool else None


def _as_dict(value: Any) -> dict[str, Any] | None:
    if isinstance(value, dict):
        return value
    return None if value is None else {"value": value}


def _stringify(value: Any) -> str | None:
    if value is None or isinstance(value, str):
        return value
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    try:
        return json.dumps(value)
    except (TypeError, ValueError):
        return str(value)


def _error_message(error: Any) -> str | None:
    if error is None:
        return None
    return str(getattr(error, "message", None) or error)
