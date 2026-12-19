"""Per-agent and run-global state plus per-run usage accounting."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .events import ToolResult, TurnCompleted
from .usage import TokenUsage

if TYPE_CHECKING:
    from .events import AgentEvent


@dataclass
class AgentState:
    """Per-agent accounting rolled into a LoopState when the agent closes.

    Tracks one agent's own turn count, tool-error count, token usage, and cost,
    plus a liveness timestamp updated on every event the agent emits. The turn
    count starts at 1 and advances on the agent's own top-level turns, so
    human-log lines number each agent's turns from 1.
    """

    turn_count: int = 1
    tool_errors: int = 0
    total_cost_usd: float = 0.0
    usage: TokenUsage = field(default_factory=TokenUsage)
    last_activity: float = field(default_factory=time.monotonic)

    def absorb(self, other: AgentState) -> None:
        """Fold an owned helper agent's usage and cost into this one.

        Used when a turn hook that owns its own agent closes, so the helper's
        spend rolls into this agent's accounting and then into the run total
        through the unchanged LoopState absorb. Turn count, tool errors, and
        the liveness timestamp stay this agent's own.

        Args:
            other: The closing helper agent's accounting.
        """
        self.usage.incr(other.usage)
        self.total_cost_usd += other.total_cost_usd


@dataclass
class LoopState:
    """Run-global totals aggregated across every agent in one orchestration.

    Each agent's accounting is summed in through absorb when the agent closes.
    """

    turns: int = 0
    tool_errors: int = 0
    total_cost_usd: float = 0.0
    usage: TokenUsage = field(default_factory=TokenUsage)

    def absorb(self, agent_state: AgentState) -> None:
        """Roll one finished agent's accounting into the run totals.

        Args:
            agent_state: The closing agent's per-agent accounting.
        """
        # turn_count starts at 1 and advances after each top-level turn, so the
        # turns actually taken is one less than the final count.
        self.turns += max(0, agent_state.turn_count - 1)
        self.tool_errors += agent_state.tool_errors
        self.total_cost_usd += agent_state.total_cost_usd
        self.usage.incr(agent_state.usage)


def accumulate_usage(
    state: AgentState,
    usage: TokenUsage,
    cost: float | None,
) -> None:
    """Roll a per-call usage delta into the agent's usage and add its cost.

    Reporting is the caller's job: after accounting, the backend emits a Usage
    event so the usage line is rendered by the agent's labeled sink and traced
    (mirrors advance_state, which the caller pairs with its own event emit).

    Args:
        state: Agent state to accumulate into.
        usage: Token counts for one model call (a delta, not a cumulative total).
        cost: Cost in USD for this call, or ``None`` when no price is available.
    """
    state.usage.incr(usage)
    if cost is not None:
        state.total_cost_usd += cost


def advance_state(state: AgentState, event: AgentEvent) -> None:
    """Update the agent's accounting from one event it just emitted.

    Advances the liveness timestamp for every event, increments the tool-error
    count on an errored tool result, and increments the turn count on a
    top-level turn boundary. Lives here, called by the agent, so counting
    happens regardless of which sinks (if any) the dispatcher fans out to.

    Args:
        state: Agent state to update.
        event: The event the agent just emitted.
    """
    state.last_activity = time.monotonic()
    if isinstance(event, ToolResult) and event.is_error:
        state.tool_errors += 1
    elif isinstance(event, TurnCompleted) and event.top_level:
        state.turn_count += 1
