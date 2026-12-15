"""The backend interface every concrete backend implements."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from pydantic import BaseModel

if TYPE_CHECKING:
    from .event_log import EventDispatcher
    from .options import AgentOptions
    from .state import AgentState


class EmptyHistoryError(RuntimeError):
    """Raised when forking an agent that has no conversation to continue."""


class AgentError(RuntimeError):
    """Raised when an agent run fails (API/transport error, refusal, exhausted
    retries, or invalid structured output). Chained from the underlying cause
    via ``raise AgentError(...) from exc`` where one exists."""


class SignalTerminatedError(Exception):
    """Raised when the agent subprocess was killed by an external signal.

    Deliberately not an :class:`AgentError`: a signal kill aborts the whole run
    rather than being a recoverable per-finding failure, so it must propagate
    past the ``except AgentError`` handlers that reject findings or skip
    subagents, up to the CLI's top-level handler.

    Args:
        signum: The signal number that killed the subprocess (e.g. 15 for SIGTERM).
    """

    def __init__(self, signum: int) -> None:
        super().__init__(f"subprocess killed by signal {signum}")
        self.signum = signum


class AbstractAgent[OutputT: BaseModel](ABC):
    """A single backend.

    Concrete backends subclass this; callers hold the :class:`~.agent.Agent`
    facade, which delegates to one of these.
    """

    @abstractmethod
    async def run(self, prompt: str) -> OutputT | None:
        """Run one agent turn and return its parsed structured output.

        Returns ``None`` when the turn ends without a result but not in error,
        such as reaching the turn limit or producing no output.

        Raises:
            AgentError: If the run fails.
        """

    @abstractmethod
    def fork[NewT: BaseModel](
        self,
        *,
        options: AgentOptions[NewT],
        state: AgentState,
        dispatcher: EventDispatcher,
    ) -> AbstractAgent[NewT]:
        """Build a new agent seeded with this agent's conversation.

        Args:
            options: Full options for the child agent.
            state: Per-agent accounting for the child.
            dispatcher: Event dispatcher the child emits through.

        Raises:
            EmptyHistoryError: If this agent has no conversation to continue.
            ValueError: If the child options are incompatible with this
                backend.
        """


def looks_like_refusal(text: str) -> bool:
    """Check whether the response looks like a refusal.

    OpenAI and Anthropic's content filters consistently emit "cyber"/
    "cybersecurity" when they decline security-research requests.

    Args:
        text: Response or error text to classify.
    """
    return "cyber" in text.lower()
