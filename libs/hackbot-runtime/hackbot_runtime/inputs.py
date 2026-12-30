"""The inputs every agent has."""

from typing import Annotated

from pydantic import Field
from pydantic_settings import BaseSettings


class BaseAgentInputs(BaseSettings):
    """What an agent's ``AgentInputs`` inherits: the inputs callers can set on any agent.

    They are part of each agent's JSON Schema, so a change here only reaches an agent
    with its next release.
    """

    # Hold the run's actions for a person to review. hackbot-api enforces it.
    require_review: bool = False
    # Where the run executes: one of the runners in the agent's [deploy] table
    # (hackbot.toml), which have the same rule for names. Every agent has "default".
    runner: Annotated[str, Field(pattern=r"^[a-z](-?[a-z0-9])*$", max_length=20)] = (
        "default"
    )
