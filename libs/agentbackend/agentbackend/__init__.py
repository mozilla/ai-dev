"""The backend abstraction: the Agent facade, the enum, the interface, and errors."""

from __future__ import annotations

from .agent import Agent
from .base import AbstractAgent, AgentError, EmptyHistoryError, SignalTerminatedError
from .hooks import TurnContext, TurnDecision, TurnHook
from .options import Backend

__all__ = [
    "AbstractAgent",
    "Agent",
    "AgentError",
    "Backend",
    "EmptyHistoryError",
    "SignalTerminatedError",
    "TurnContext",
    "TurnDecision",
    "TurnHook",
]
