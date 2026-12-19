"""MCP toolset construction and tool-name filtering for pydantic-ai agents."""

from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING

from fastmcp.client.transports import StdioTransport
from pydantic import BaseModel
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.toolsets import AbstractToolset, FilteredToolset

from ..options import McpStdioServer

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from pydantic_ai import RunContext, ToolDefinition

    from ..options import AgentOptions

logger = logging.getLogger(__name__)


def _stdio_toolset(name: str, server: McpStdioServer, cwd: Path | None) -> MCPToolset:
    """Build the toolset that starts a neutral stdio server as a subprocess.

    The MCP SDK merges the environment passed here over its own baseline
    (``mcp.client.stdio.get_default_environment``: PATH, HOME, USER and the
    like), so a server with a narrowed ``inherit_env`` receives those too, as
    it does from Codex's whitelist.

    Args:
        name: Server name, used as the toolset id.
        server: The neutral server description.
        cwd: The agent's working directory, which the server starts in as it
            does under the other harnesses; None uses the process cwd.
    """
    inherited = (
        dict(os.environ)
        if server.inherit_env is None
        else {var: os.environ[var] for var in server.inherit_env if var in os.environ}
    )
    transport = StdioTransport(
        server.command,
        list(server.args),
        env={**inherited, **server.env},
        cwd=None if cwd is None else str(cwd),
        # The transport otherwise leaves the subprocess running after the run
        # that started it, so every agent built would strand one server.
        keep_alive=False,
    )
    if server.tool_timeout is None:
        return MCPToolset(transport, id=name)
    return MCPToolset(transport, id=name, read_timeout=server.tool_timeout)


def filter_tools(
    tools: Sequence[Callable[..., object]],
    allowed: Sequence[str] | None,
    disallowed: Sequence[str],
) -> list[Callable[..., object]]:
    """Apply allowed/disallowed name filters to a tool function list."""
    out = list(tools)
    if allowed is not None:
        allow = set(allowed)
        out = [t for t in out if getattr(t, "__name__", "") in allow]
    if disallowed:
        block = set(disallowed)
        out = [t for t in out if getattr(t, "__name__", "") not in block]
    return out


def filter_mcp_toolsets(
    toolsets: Sequence[AbstractToolset[None]],
    allowed: Sequence[str] | None,
    disallowed: Sequence[str],
) -> list[AbstractToolset[None]]:
    """Wrap MCP toolsets with a name-based filter when allowed/disallowed is set."""
    if allowed is None and not disallowed:
        return list(toolsets)
    allow = set(allowed) if allowed is not None else None
    block = set(disallowed)

    def _accept(_ctx: RunContext[None], tool: ToolDefinition) -> bool:
        if allow is not None and tool.name not in allow:
            return False
        return tool.name not in block

    return [FilteredToolset(ts, _accept) for ts in toolsets]


def build_toolsets[OutputT: BaseModel](
    options: AgentOptions[OutputT],
) -> list[AbstractToolset[None]]:
    """Resolve the MCP toolsets for an agent.

    Every server the caller configured is loaded: an ``MCPToolset`` as is and a
    neutral stdio server as a subprocess. An entry in another harness's dialect
    is skipped with a warning.

    Args:
        options: Agent options carrying the MCP servers to include.
    """
    # Tool deferral is disabled because pydantic-ai only supports server-side
    # deferral when it has an exact match for the supplied model, which it
    # lacks for a model it does not know yet. Restore defer_loading() once that
    # support lands.
    servers: list[AbstractToolset[None]] = []
    for name, entry in options.mcp_servers.items():
        if isinstance(entry, MCPToolset):
            servers.append(entry)
        elif isinstance(entry, McpStdioServer):
            servers.append(_stdio_toolset(name, entry, options.cwd))
        else:
            logger.warning("Skipping unsupported MCP server entry %s", name)
    return servers
