"""Transformer for ``AgentOptions`` to ``ClaudeAgentOptions``."""

from __future__ import annotations

import contextlib
import logging
import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from claude_agent_sdk import AgentDefinition, ClaudeAgentOptions, HookMatcher

from ..options import McpStdioServer
from .hooks import structured_output_hook
from .tools import IN_PROCESS_SERVER_NAME, build_in_process_server

if TYPE_CHECKING:
    from collections.abc import Iterator

    from claude_agent_sdk.types import SystemPromptFile

    from ..model import ModelConfig
    from ..options import AgentOptions, SubagentDefinition

logger = logging.getLogger(__name__)

_WEB_TOOLS: tuple[str, ...] = ("WebSearch", "WebFetch")
_MAX_BUFFER_SIZE = 4 * 1_048_576

# Claude Code 2.1.198 made Agent-tool subagents background by default, and a
# background subagent reports through a task notification that can only arrive
# on a later request. Any subagent still running when the agent's turn ends is
# abandoned, its work discarded. Disabling background tasks restores synchronous
# dispatch and drops run_in_background from the tool schemas; subagents batched
# into one assistant message still run in parallel.
_DISABLE_BACKGROUND_TASKS: dict[str, str] = {
    "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"
}

# The CLI writes this line to stderr on the first request for a model ID it has
# no built-in entry for, once per CLI process. A model newer than the CLI
# always trips it, so it is expected noise rather than a fault.
_UNRECOGNIZED_MODEL_MARKER = "[claude-code:unrecognized_model]"

# Neutral filesystem tool names to Claude Code built-in tool names. A None value
# marks a neutral tool with no built-in equivalent (dropped on translation); a
# name absent from this map passes through unchanged so SDK or MCP tool names can
# be used directly.
_TOOL_NAME_MAP: dict[str, str | None] = {
    "read_file": "Read",
    "write_file": "Write",
    "edit_file": "Edit",
    "multi_edit": "MultiEdit",
    "glob_files": "Glob",
    "grep_files": "Grep",
    "bash": "Bash",
    "todo_write": "TodoWrite",
    "ls": None,
    "todo_read": None,
}


def _log_cli_stderr(line: str) -> None:
    """Log one line of the Claude Code CLI's stderr.

    The SDK pipes the CLI's stderr only when a callback is registered; without
    one the CLI inherits this process's stderr and writes to the terminal
    unlabelled. The unrecognized-model diagnostic is demoted to debug; anything
    else stays visible as a warning.

    Args:
        line: One stderr line, already stripped by the SDK.
    """
    level = logging.DEBUG if _UNRECOGNIZED_MODEL_MARKER in line else logging.WARNING
    logger.log(level, "claude cli stderr: %s", line)


def _model_kwargs(model: ModelConfig) -> dict[str, Any]:
    """Return the SDK model and effort kwargs for a resolved model.

    The model name carries the [1m] marker when 1M context is requested; the
    effort tier is included only when set on the model.

    Args:
        model: Resolved model identity.
    """
    name = f"{model.name}[1m]" if model.uses_1m_context else model.name
    kwargs: dict[str, Any] = {"model": name}
    if model.raw_effort is not None:
        kwargs["effort"] = model.raw_effort
    return kwargs


def _translate_tools(tools: tuple[str, ...] | None) -> list[str] | None:
    """Translate neutral filesystem tool names to Claude Code built-in names.

    Known neutral names are rewritten to their built-in equivalent; a known name
    with no equivalent is dropped; any other name passes through unchanged so
    SDK or MCP tool names can be used directly. None is passed through, which a
    subagent reads as inheriting every available tool.

    Args:
        tools: Neutral filesystem tool names, or None.
    """
    if tools is None:
        return None
    out: list[str] = []
    for name in tools:
        sdk_name = _TOOL_NAME_MAP.get(name, name)
        if sdk_name is None:
            logger.debug("dropping tool %s with no built-in equivalent", name)
        elif sdk_name not in out:
            out.append(sdk_name)
    return out


def _to_agent_definition(definition: SubagentDefinition) -> AgentDefinition:
    """Map a neutral subagent definition to an SDK agent definition.

    The model is inherited from the parent when the definition carries no
    override, otherwise the resolved model name (with the [1m] marker) and its
    effort tier are set.

    Args:
        definition: Neutral subagent definition.
    """
    kwargs: dict[str, Any] = {
        "description": definition.description,
        "prompt": definition.prompt,
        "tools": _translate_tools(definition.tools),
        "maxTurns": definition.max_turns,
    }
    if definition.model is None:
        kwargs["model"] = "inherit"
    else:
        kwargs.update(_model_kwargs(definition.model))
    return AgentDefinition(**kwargs)


def _to_server_config(server: object) -> Any:
    """Map one ``AgentOptions.mcp_servers`` entry to an SDK server config.

    The CLI starts a stdio server with its own whole environment and sets no
    per-server limit on a tool call, so ``inherit_env`` and ``tool_timeout``
    have nothing to map to. An entry already in the SDK's dialect passes
    through.

    Args:
        server: A neutral stdio server or an SDK server config.
    """
    if not isinstance(server, McpStdioServer):
        return server
    config: dict[str, Any] = {"command": server.command}
    if server.args:
        config["args"] = list(server.args)
    if server.env:
        config["env"] = dict(server.env)
    return config


def build_anthropic_agent_options(options: AgentOptions[Any]) -> ClaudeAgentOptions:
    """Map a neutral ``AgentOptions`` to ``claude-agent-sdk`` ``ClaudeAgentOptions``.

    Builds the static, per-agent options once. The per-run fields ``resume`` /
    ``fork_session`` / ``max_turns`` are applied by ``AnthropicAgent.run`` via
    ``dataclasses.replace`` on this base. ``options.agents`` are mapped to SDK
    ``AgentDefinition`` entries and ``additional_tools`` to an MCP server running
    in this process.

    Args:
        options: Neutral options for a single agent run.

    Raises:
        ValueError: If ``options.harness_extra_options`` is non-empty — this
            harness consumes no dialect knobs, and dropping them silently
            would hide misrouted configuration.
    """
    if options.harness_extra_options:
        raise ValueError(
            "the claude harness consumes no harness_extra_options;"
            f" got keys {sorted(options.harness_extra_options)}"
        )
    # WebSearch/WebFetch are always blocked (pre-pydantic baseline).
    disallowed = _translate_tools(tuple(options.disallowed_tools)) or []
    for tool in _WEB_TOOLS:
        if tool not in disallowed:
            disallowed.append(tool)

    kwargs: dict[str, Any] = {
        **_model_kwargs(options.model),
        "system_prompt": options.system_prompt,
        "permission_mode": "bypassPermissions",
        "disallowed_tools": disallowed,
        "include_partial_messages": True,
        "thinking": {"type": "adaptive", "display": "summarized"},
        "output_format": {
            "type": "json_schema",
            "schema": options.output_model.model_json_schema(),
        },
        "max_buffer_size": _MAX_BUFFER_SIZE,
        "stderr": _log_cli_stderr,
        "env": {**_DISABLE_BACKGROUND_TASKS, **options.env},
        "hooks": {
            "PreToolUse": [
                HookMatcher(
                    matcher="StructuredOutput",
                    hooks=[structured_output_hook(options.output_model)],
                )
            ]
        },
    }

    servers: dict[str, Any] = {
        name: _to_server_config(server) for name, server in options.mcp_servers.items()
    }
    # Caller-supplied tools can't be imported by the CLI, so they're served over
    # an MCP server running in this process and named mcp__inproc__<tool>.
    if options.additional_tools:
        if IN_PROCESS_SERVER_NAME in servers:
            raise ValueError(
                f"mcp_servers cannot use the {IN_PROCESS_SERVER_NAME!r} name, "
                f"which is reserved for additional_tools"
            )
        servers[IN_PROCESS_SERVER_NAME] = build_in_process_server(
            options.additional_tools
        )
    kwargs["mcp_servers"] = servers

    # Map the neutral allowed_tools to SDK availability. None allows the
    # built-in preset; any other value names the built-ins to keep. The SDK
    # reads an empty allowed_tools as "no restriction", so the built-ins are
    # restricted through tools instead.
    if options.allowed_tools is not None:
        allowed = _translate_tools(tuple(options.allowed_tools)) or []
        # Keep the Agent tool (which dispatches subagents) available whenever
        # subagents are injected, so a restriction never blocks them: parity
        # with the pydantic backend, which never filters subagent tools.
        if options.agents and "Agent" not in allowed:
            allowed.append("Agent")
        kwargs["tools"] = allowed

    if options.agents:
        kwargs["agents"] = {
            name: _to_agent_definition(defn) for name, defn in options.agents.items()
        }

    if options.max_turns is not None:
        kwargs["max_turns"] = options.max_turns
    if options.cwd is not None:
        kwargs["cwd"] = options.cwd

    return ClaudeAgentOptions(**kwargs)


@contextlib.contextmanager
def system_prompt_file(prompt: str) -> Iterator[str | SystemPromptFile]:
    """Yield *prompt* as a file for the CLI to read, removed on exit.

    The SDK passes a string system prompt on the CLI's command line, which
    Windows caps at 32,767 characters. A long prompt next to the output schema
    exceeds that and the CLI fails to spawn (WinError 206, surfaced by the SDK
    as CLINotFoundError). A file keeps the prompt off the command line on every
    platform. An empty prompt is yielded unchanged, so the SDK still passes the
    explicit empty ``--system-prompt`` that suppresses the CLI's default prompt.

    Args:
        prompt: The system prompt text.
    """
    if not prompt:
        yield prompt
        return
    fd, path = tempfile.mkstemp(prefix="agentbackend-system-prompt-", suffix=".md")
    try:
        # newline="" keeps the text byte-identical on Windows, where the
        # default would rewrite every line ending.
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(prompt)
        yield {"type": "file", "path": path}
    finally:
        Path(path).unlink(missing_ok=True)
