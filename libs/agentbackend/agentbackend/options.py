"""Provider-neutral agent option and result types."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import TYPE_CHECKING

from pydantic import BaseModel

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    from .hooks import TurnHook
    from .model import ModelConfig

DEFAULT_AGENT_ENV: Mapping[str, str] = MappingProxyType(
    {"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
)


@dataclass(frozen=True)
class McpStdioServer:
    """An MCP server launched as a subprocess, described in no harness's dialect.

    Every backend translates this into its own server config, so a host
    describes a server once and it runs wherever the agent does.
    """

    command: str
    """Executable that starts the server, speaking MCP over stdio."""

    args: tuple[str, ...] = ()
    """Arguments passed to the command."""

    env: Mapping[str, str] = field(default_factory=dict)
    """Variables set for the server on top of the ones it inherits."""

    inherit_env: tuple[str, ...] | None = None
    """Names of the parent-environment variables forwarded to the server.

    None inherits the whole parent environment, read when the agent is built
    rather than when this value is constructed. A list narrows what is
    forwarded but is not an exact environment: a harness that honors it still
    starts the server with its own short baseline (PATH, HOME, USER and the
    like), without which a command given by bare name would not be found. A
    harness that always hands its servers the whole parent environment ignores
    the list.
    """

    tool_timeout: float | None = None
    """Seconds one tool call may run; None keeps the harness default.

    The defaults differ (no limit, two minutes, five minutes), so set this for
    a server whose calls run long. Ignored by a harness with no per-server
    limit to set.
    """


@dataclass(frozen=True)
class SubagentDefinition:
    """Provider-neutral subagent definition."""

    description: str
    """Human-readable purpose of the subagent."""

    prompt: str
    """Subagent system prompt."""

    tools: tuple[str, ...] | None = None
    """Filesystem tool names available to the subagent.

    Unset grants every tool the parent has; an empty tuple grants none.
    """

    model: ModelConfig | None = None
    """Resolved model for the subagent."""

    max_turns: int | None = None
    """Cap on model requests for one subagent invocation; None is uncapped."""


@dataclass(frozen=True)
class AgentOptions[OutputT: BaseModel]:
    """Provider-neutral options for a single agent."""

    backend: Backend
    """Execution backend used to run the agent."""

    system_prompt: str
    """System prompt establishing the agent's role and instructions."""

    output_model: type[OutputT]
    """Schema the agent's final structured output is validated against."""

    model: ModelConfig
    """Resolved model identity the agent runs on (provider, model, effort)."""

    max_turns: int | None = None
    """Cap on agent turns for the whole run; None inherits the configured default."""

    refusal_recovery_prompt: str | None = None
    """Follow-up turn sent when a run fails with a policy refusal.

    The facade resumes the conversation with this prompt (a bounded number of
    times) instead of failing the run; None disables recovery. The text is a
    prompt-layer concern — definitions supply it, backends never read it.
    """

    agents: Mapping[str, SubagentDefinition] = field(default_factory=dict)
    """Subagents exposed to this agent, keyed by name."""

    allowed_tools: Sequence[str] | None = None
    """Tool name allowlist for built-ins; None allows every tool."""

    disallowed_tools: Sequence[str] = ()
    """Tool names to block, built-ins and MCP tools as mcp__<server>__<tool>."""

    harness_extra_options: Mapping[str, object] = field(default_factory=dict)
    """Knobs in the executing harness's own vocabulary, e.g. codex's
    ``{"sandbox": "read-only"}``.

    Strict by design: the harness rejects any knob it does not recognize,
    and a harness with no knobs rejects any content at all — misrouted or
    mistyped dialect fails instead of silently no-opping. Callers set this
    only for the harness they are actually running.
    """

    mcp_servers: Mapping[str, object] = field(default_factory=dict)
    """MCP servers offered to the agent, keyed by server name.

    These are the only servers the agent gets: no backend adds one of its own,
    and ``allowed_tools`` does not withhold them, since it scopes built-ins.
    An ``McpStdioServer`` works on every backend. Any other value is taken to
    be an entry in the executing harness's own dialect. No backend translates
    another harness's dialect, so such an entry does not survive a change of
    backend: it is dropped with a warning or rejected by the harness.
    """

    additional_tools: Sequence[Callable[..., object]] = ()
    """In-process function tools for the agent."""

    turn_hooks: Sequence[TurnHook] = ()
    """Hooks invoked at each top-level turn boundary."""

    cwd: Path | None = None
    """Working directory for the agent's filesystem tools; None uses the process cwd."""

    env: Mapping[str, str] = DEFAULT_AGENT_ENV
    """Environment variables set for the agent's tool subprocesses."""

    label: str = ""
    """Identifier prefixing this agent's log lines; empty prints no prefix."""

    log_tool_io: bool = False
    """Log each tool call's input and each MCP tool result at DEBUG.

    Off by default: the lines are large, and a host that keeps DEBUG records
    would otherwise store every tool payload.
    """


class Backend(Enum):
    """Identifies which execution backend builds an agent."""

    PYDANTIC_AI = "pydantic_ai"
    NATIVE = "native"
