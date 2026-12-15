"""Bridge exposing in-process Python tools to the Claude Code CLI.

The CLI can't import a caller's functions, so they're served over an SDK MCP
server that runs inside this process. Tool state (a closure over a live set, say)
therefore stays shared with the caller.
"""

from __future__ import annotations

import inspect
import json
from typing import TYPE_CHECKING, Any

from claude_agent_sdk import SdkMcpTool, create_sdk_mcp_server
from pydantic import BaseModel

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from claude_agent_sdk import McpSdkServerConfig

# Server name the in-process tools are registered under, which the CLI renders
# as mcp__inproc__<tool>.
IN_PROCESS_SERVER_NAME = "inproc"

# Ceiling on a single tool result. A result travels back over the CLI's stdout
# channel before the CLI decides to spill it to disk, so one larger than the
# SDK's read buffer kills the reader mid-run rather than failing the tool call.
# Truncating well below that ceiling keeps an oversized reply recoverable.
_MAX_RESULT_CHARS = 1_000_000


def _args_model(tool: Callable[..., object]) -> type[BaseModel]:
    """Return the pydantic model a tool takes as its only argument.

    Args:
        tool: Caller-supplied tool function.

    Raises:
        NotImplementedError: If the tool takes anything other than one pydantic
            model, which is the shape this bridge can build a schema from, or if
            the annotation names a model that isn't importable from the tool's
            own module.
    """
    try:
        signature = inspect.signature(tool, eval_str=True)
    except (AttributeError, NameError, SyntaxError) as exc:
        raise NotImplementedError(
            f"tool {_tool_name(tool)!r} annotates an argument model that is not "
            f"resolvable from its module: {exc}"
        ) from exc
    parameters = list(signature.parameters.values())
    if len(parameters) == 1:
        annotation = parameters[0].annotation
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            return annotation
    raise NotImplementedError(
        f"tool {_tool_name(tool)!r} must take a single pydantic model argument "
        f"to be served to the native backend"
    )


def _tool_name(tool: Callable[..., object]) -> str:
    """Return the name a tool is served under.

    Args:
        tool: Caller-supplied tool function.

    Raises:
        NotImplementedError: If the callable carries no name, as a partial or a
            callable instance does; the CLI would register it as an empty name.
    """
    name = getattr(tool, "__name__", "")
    if not name:
        raise NotImplementedError(
            f"tool {tool!r} carries no __name__ and cannot be served to the "
            f"native backend; pass a named function instead"
        )
    return name


def _as_text(outcome: object) -> str:
    """Render a tool's return value as the text the model receives.

    A string is passed through and anything else is JSON-encoded, so a mapping
    reads as JSON rather than as a Python repr. Oversized results are truncated
    with a marker.

    Args:
        outcome: Whatever the tool returned.
    """
    text = outcome if isinstance(outcome, str) else json.dumps(outcome, default=str)
    if len(text) <= _MAX_RESULT_CHARS:
        return text
    omitted = len(text) - _MAX_RESULT_CHARS
    return f"{text[:_MAX_RESULT_CHARS]}\n\n[truncated {omitted} characters]"


def to_sdk_tool(tool: Callable[..., object]) -> SdkMcpTool[Any]:
    """Wrap a tool function as an SDK MCP tool definition.

    The name and description come from the function itself and the input schema
    from its argument model, so a tool needs no native-specific declaration.

    Args:
        tool: Caller-supplied tool function.
    """
    model = _args_model(tool)

    async def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        outcome = tool(model.model_validate(arguments))
        if inspect.isawaitable(outcome):
            outcome = await outcome
        return {"content": [{"type": "text", "text": _as_text(outcome)}]}

    return SdkMcpTool(
        name=_tool_name(tool),
        description=inspect.getdoc(tool) or "",
        input_schema=model.model_json_schema(),
        handler=handler,
    )


def build_in_process_server(
    tools: Sequence[Callable[..., object]],
) -> McpSdkServerConfig:
    """Build an in-process MCP server serving the given tool functions.

    Args:
        tools: Caller-supplied tool functions.

    Raises:
        ValueError: If two tools share a name, which would leave one of them
            unreachable behind the other.
    """
    definitions = [to_sdk_tool(tool) for tool in tools]
    names = [definition.name for definition in definitions]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise ValueError(f"duplicate tool names: {', '.join(duplicates)}")
    return create_sdk_mcp_server(name=IN_PROCESS_SERVER_NAME, tools=definitions)
