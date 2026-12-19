"""Default helper subagents provided by the pydantic-ai backend.

These reimplement, for the pydantic backend, the helper agents Claude Code
exposes natively (general-purpose / explore-style delegation). Their prompts
are written against this backend's filesystem tool names, so they are backend
-specific and live here rather than in the provider-neutral prompt layer.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from pydantic import BaseModel
from pydantic_ai import Agent
from pydantic_ai_harness.subagents import SubAgent, SubAgents

from ..options import SubagentDefinition
from .capabilities import CapabilityConfig
from .model import PydanticAIModelConfig
from .tools import build_filesystem_tools
from .toolsets import filter_mcp_toolsets, filter_tools

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from pydantic_ai.toolsets import AbstractToolset

    from ..options import AgentOptions
    from .pricing import RequestPricing

DELEGATE_TOOL_NAME = "delegate_task"

SEARCH_TOOLS: tuple[str, ...] = (
    "read_file",
    "glob_files",
    "ls",
    "grep_files",
    "bash",
    "todo_write",
    "todo_read",
)

_SUBAGENTS_DIR = Path(__file__).resolve().parent / "subagents"
_ENV = Environment(
    loader=FileSystemLoader(str(_SUBAGENTS_DIR)),
    undefined=StrictUndefined,
    autoescape=False,
    keep_trailing_newline=True,
)


@cache
def build_default_subagents() -> Mapping[str, SubagentDefinition]:
    """Return the standard explore / plan / dispatch subagent defs.

    Cached: the prompt files don't change at runtime, and the result is wrapped
    in a ``MappingProxyType`` so a caller can't poison the cache by mutating the
    top-level mapping.
    """
    raw: dict[str, SubagentDefinition] = {
        "explore": SubagentDefinition(
            description=(
                "Read-only search agent for locating code. Use it to find files "
                "by pattern, grep for symbols or keywords, or answer 'where is X "
                "defined / which files reference Y.' Specify search breadth in "
                "your prompt: 'quick' for a targeted lookup, 'medium' for "
                "moderate exploration, or 'very thorough' for broad sweeps."
            ),
            prompt=_ENV.get_template("explore.md").render(),
            tools=SEARCH_TOOLS,
        ),
        "plan": SubagentDefinition(
            description=(
                "Software architect agent for designing implementation plans. "
                "Use this when you need to plan the implementation strategy for "
                "a task. Returns step-by-step plans, identifies critical files, "
                "and considers architectural trade-offs."
            ),
            prompt=_ENV.get_template("plan.md").render(),
            tools=SEARCH_TOOLS,
        ),
        "dispatch": SubagentDefinition(
            description=(
                "General-purpose agent for researching complex questions, "
                "searching for code, and executing multi-step tasks. Use when "
                "you need a helper that can both read and write files."
            ),
            prompt=_ENV.get_template("general_purpose.md").render(),
        ),
    }
    return MappingProxyType(raw)


def build_subagents[OutputT: BaseModel](
    agents: Mapping[str, SubagentDefinition],
    parent: AgentOptions[OutputT],
    shared_toolsets: Sequence[AbstractToolset[None]],
    *,
    pricing: RequestPricing | None = None,
) -> SubAgents[None]:
    """Build the harness delegation capability for *agents*.

    Each definition becomes one delegate reachable through ``delegate_task``.
    Tools are resolved per subagent rather than inherited so the definition's
    allowlist keeps its meaning: unset grants every tool the parent has, and an
    empty tuple grants none.

    Delegates share the parent's token budget, but each response is priced at
    the delegate's model rates when a pricing capability is provided.

    Args:
        agents: Subagent definitions, keyed by the name the parent delegates to.
        parent: The delegating agent's options, supplying the fallback model,
            shell environment, and working directory.
        shared_toolsets: The parent's MCP toolsets, filtered per subagent.
        pricing: Shared request-cost accounting for the parent and delegates.

    Raises:
        ValueError: If a definition sets max_turns.
    """
    entries: list[SubAgent[None]] = []
    for name, definition in agents.items():
        if definition.max_turns is not None:
            # A per-delegate budget puts that subagent on its own usage
            # accounting, which would exempt it from the run's request budget
            # and drop its tokens from the reported cost. Refuse rather than
            # quietly open a hole in the thing that caps spend.
            raise ValueError(
                f"subagent {name!r} sets max_turns, which the pydantic backend"
                " cannot honor without exempting it from the run's budget"
            )
        model = definition.model or parent.model
        model_config = PydanticAIModelConfig.from_config(model)
        # Each subagent gets its own session, so its cwd, todo list, and
        # seen-file set stay isolated from the parent's: a delegate's ``cd``
        # must not move the parent, its todo writes must not clear the
        # parent's checklist, and its reads must not satisfy the parent's
        # read-before-write guard.
        tools = filter_tools(
            build_filesystem_tools(parent.cwd, env=parent.env),
            definition.tools,
            (),
        )
        subagent: Agent[None, str] = Agent(
            model_config.agent_model(),
            output_type=str,
            name=name,
            description=definition.description,
            system_prompt=definition.prompt,
            tools=tools,
            toolsets=filter_mcp_toolsets(shared_toolsets, definition.tools, ()),
            model_settings=model_config.settings,
            capabilities=(
                *CapabilityConfig.resolve(model).entries,
                *((pricing.for_model(model.spec),) if pricing is not None else ()),
            ),
            retries={"tools": 5},
        )
        entries.append(
            SubAgent(subagent, name=name, description=definition.description)
        )
    return SubAgents(
        agents=entries,
        # Disk discovery is on by default and would sweep in every markdown
        # agent under ./.agents and ~/.agents plus their .claude equivalents.
        # Definitions come from this module alone.
        agent_folders=None,
        # Share the parent's usage, so a delegation's requests and tokens count
        # against the run's configured budget. That budget caps total activity
        # for cost control, not just the parent's own turns, so a subagent must
        # draw from it rather than run outside it.
        forward_usage=True,
    )
