"""Translate a pydantic-ai run stream into normalized agent events.

Unlike the Anthropic backend (which maps complete SDK messages), pydantic-ai
delivers a streaming graph one node at a time, so :func:`translate_stream`
maps one node's stream events onto the normalized vocabulary. The agent's run
loop composes it over the graph, inserting turn boundaries between nodes and
firing turn hooks. Like the Anthropic translator it only *produces* events;
the caller (``agent.run``) emits them.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from pydantic_ai import (
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    PartEndEvent,
)
from pydantic_ai.messages import (
    RetryPromptPart,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_core import to_json

from ..events import (
    StructuredOutput,
    Text,
    Thinking,
    ToolCall,
    ToolResult,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterable, AsyncIterator

    from pydantic_ai import AgentStreamEvent

    from ..events import AgentEvent


async def translate_stream(
    events: AsyncIterable[AgentStreamEvent],
) -> AsyncIterator[AgentEvent]:
    """Translate one node's pydantic-ai stream events into agent events.

    The per-node translation primitive the agent's run loop composes over a
    whole run, inserting turn boundaries between nodes.

    Args:
        events: Stream events from one model-request or tool-call node.
    """
    async for event in events:
        if isinstance(event, PartEndEvent):
            for produced in _response_part_events(event.part):
                yield produced
        elif isinstance(event, FunctionToolCallEvent):
            for produced in _tool_call_events(event.part):
                yield produced
        elif isinstance(event, FunctionToolResultEvent):
            for produced in _tool_result_events(event.part):
                yield produced


def _args_dict(part: ToolCallPart) -> dict[str, Any]:
    """Parse a tool call's arguments into a dict for the emitted event.

    ``args_as_json_str`` avoids re-encoding args the provider already supplied
    as a JSON string (which would double-escape quotes).

    Args:
        part: The tool-call part whose arguments to parse.
    """
    try:
        parsed = json.loads(part.args_as_json_str())
    except (TypeError, ValueError):
        parsed = None
    if isinstance(parsed, dict):
        return parsed
    return {"args": part.args_as_json_str()}


def _payload_str(payload: object) -> str:
    """Render a tool-return payload as compact JSON (untruncated).

    Args:
        payload: The tool-return content to render.
    """
    try:
        return to_json(payload).decode("utf-8")
    except (TypeError, ValueError):
        return repr(payload)


def _response_part_events(part: object) -> list[AgentEvent]:
    """Map a finalised model-response part to Thinking/Text events.

    Args:
        part: The streamed response part.
    """
    if isinstance(part, ThinkingPart):
        if part.content.strip():
            return [Thinking(text=part.content)]
        if part.signature:
            # Empty content with a signature means encrypted reasoning the
            # provider round-trips between turns but doesn't expose; surface it
            # so the run isn't silently empty regardless of the part ``id``.
            return [Thinking(text="", redacted_bytes=len(part.signature))]
        return []
    if isinstance(part, TextPart) and part.content.strip():
        return [Text(text=part.content)]
    return []


def _tool_call_events(part: ToolCallPart) -> list[AgentEvent]:
    """Map a tool-call part to a ToolCall (or StructuredOutput) event.

    Args:
        part: The tool-call part the model produced.
    """
    args = _args_dict(part)
    if part.tool_name == "StructuredOutput":
        return [StructuredOutput(id=part.tool_call_id, value=args)]
    return [ToolCall(id=part.tool_call_id, name=part.tool_name, input=args)]


def _tool_result_events(part: object) -> list[AgentEvent]:
    """Map a finalised tool-return or retry part to a ToolResult event.

    Args:
        part: The tool-return or retry-prompt part.
    """
    if isinstance(part, ToolReturnPart):
        return [
            ToolResult(
                id=part.tool_call_id,
                name=part.tool_name,
                output=_payload_str(part.content),
                is_error=False,
            )
        ]
    if isinstance(part, RetryPromptPart):
        return [
            ToolResult(
                id=part.tool_call_id,
                name=part.tool_name,
                output=_payload_str(part.content),
                is_error=True,
            )
        ]
    return []
