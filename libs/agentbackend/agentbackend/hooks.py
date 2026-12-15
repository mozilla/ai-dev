"""Neutral per-turn hook types honored by every backend's run loop.

A turn hook is called at each top-level turn boundary with that turn's events
and returns a decision: None to let the run continue, or a TurnDecision to
redirect the run with a new prompt or stop it. The supervisor agent is one
implementation; a hook that always returns None is a pure observer.

A hook may optionally expose a state attribute and a close method; the owning
agent folds that state into its own accounting and calls close when it closes.
These are discovered structurally (via getattr), so a plain async callable
also satisfies the hook contract.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Protocol

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .events import AgentEvent

logger = logging.getLogger(__name__)


class TurnHook(Protocol):
    """A callable invoked at each top-level turn boundary."""

    async def __call__(self, ctx: TurnContext, /) -> TurnDecision | None:
        """Judge the turn that just completed.

        Args:
            ctx: The completed turn's number and events.
        """


@dataclass(frozen=True)
class TurnContext:
    """The state handed to a turn hook at a top-level turn boundary."""

    turn: int
    events: tuple[AgentEvent, ...]


@dataclass(frozen=True)
class TurnDecision:
    """A hook's instruction to the run loop.

    A redirect continues the same conversation with prompt as the next user
    turn; a stop ends the run with no further turns. A decision returned for
    the final turn supersedes that turn's output, so the run yields no result.
    """

    kind: Literal["redirect", "stop"]
    prompt: str | None = None

    def __post_init__(self) -> None:
        """Enforce that a redirect carries a prompt to continue with.

        Raises:
            ValueError: If a redirect decision has no prompt.
        """
        if self.kind == "redirect" and not self.prompt:
            raise ValueError("a redirect TurnDecision requires a non-empty prompt")


async def first_decision(
    hooks: Sequence[TurnHook], ctx: TurnContext
) -> TurnDecision | None:
    """Run hooks in order and return the first decision, or None.

    A hook is advisory: it observes a turn the agent could have taken on its
    own, so a hook that raises must not take the run down with it. A missing
    prompt template once killed four analyzer runs at turn 1400 of 1500, each
    two and a half hours in, and the hook that raised was the one whose whole
    job was to salvage a verdict before the budget ran out. Failures are logged
    and the run continues as if that hook had abstained.

    Args:
        hooks: The hooks to consult, in priority order.
        ctx: The completed turn's number and events.
    """
    for hook in hooks:
        try:
            decision = await hook(ctx)
        except Exception:  # pylint: disable=broad-except
            logger.exception("Turn hook failed; continuing without its decision")
            continue
        if decision is not None:
            return decision
    return None
