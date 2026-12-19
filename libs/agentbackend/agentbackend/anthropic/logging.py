"""Translate Claude Agent SDK messages into normalized agent events."""

from __future__ import annotations

from typing import TYPE_CHECKING

from claude_agent_sdk import (
    AssistantMessage,
    ResultMessage,
    StreamEvent,
    SystemMessage,
    TaskNotificationMessage,
    TaskStartedMessage,
    TextBlock,
    ThinkingBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)

from ..events import (
    ContextCompacted,
    RunFinished,
    StructuredOutput,
    SubagentEnded,
    SubagentStarted,
    Text,
    Thinking,
    ToolCall,
    ToolResult,
    TurnCompleted,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from ..events import AgentEvent


def translate(message: object) -> Iterable[AgentEvent]:
    """Translate one Claude Agent SDK message into zero or more agent events.

    Args:
        message: A single ``claude_agent_sdk`` message.
    """
    if isinstance(message, StreamEvent):
        # Partial stream frames carry no semantic content of their own.
        return ()
    if isinstance(message, AssistantMessage):
        return _assistant(message)
    if isinstance(message, UserMessage):
        return _user(message)
    if isinstance(message, TaskStartedMessage):
        return (SubagentStarted(message.task_id, message.description),)
    if isinstance(message, TaskNotificationMessage):
        return (
            SubagentEnded(
                status=message.status,
                task_id=message.task_id,
                summary=message.summary,
            ),
        )
    if isinstance(message, SystemMessage):
        return _system(message)
    if isinstance(message, ResultMessage):
        return (
            RunFinished(
                subtype=message.subtype,
                stop_reason=message.stop_reason,
                num_turns=message.num_turns,
                duration_ms=message.duration_ms or 0,
                api_duration_ms=message.duration_api_ms or 0,
                is_error=message.is_error,
            ),
        )
    return ()


def _assistant(message: AssistantMessage) -> list[AgentEvent]:
    """Map an assistant message to thinking/text, a turn boundary, then tools.

    Args:
        message: The assistant message whose content blocks to translate.
    """
    events: list[AgentEvent] = []
    tail: list[AgentEvent] = []
    tool_names: list[str] = []
    for block in message.content:
        if isinstance(block, ToolUseBlock):
            tool_names.append(block.name)
            if block.name == "StructuredOutput":
                tail.append(StructuredOutput(id=block.id, value=block.input))
            else:
                tail.append(ToolCall(id=block.id, name=block.name, input=block.input))
        elif isinstance(block, TextBlock):
            events.append(Text(text=block.text))
        elif isinstance(block, ThinkingBlock):
            events.append(Thinking(text=block.thinking))
    events.append(
        TurnCompleted(
            tools=tuple(tool_names),
            error=str(message.error) if message.error else None,
            top_level=message.parent_tool_use_id is None,
        )
    )

    events.extend(tail)
    return events


def _user(message: UserMessage) -> list[AgentEvent]:
    """Map a user message's tool-result blocks to ToolResult events.

    Args:
        message: The user message carrying tool results.
    """
    return [
        ToolResult(
            id=block.tool_use_id,
            output=str(block.content),
            is_error=bool(block.is_error),
        )
        for block in message.content
        if isinstance(block, ToolResultBlock)
    ]


def _system(message: SystemMessage) -> list[AgentEvent]:
    """Map a compact-boundary system message to a ContextCompacted event.

    Args:
        message: The system message; only ``compact_boundary`` emits an event.
    """
    if message.subtype != "compact_boundary":
        return []
    metadata = message.data.get("compact_metadata", {})
    return [
        ContextCompacted(
            trigger=metadata.get("trigger", "unknown"),
            pre_tokens=metadata.get("pre_tokens"),
        )
    ]
