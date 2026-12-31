"""The inputs of a run.

`__main__` imports this before the team is picked, so it must not import `config`.
"""

from typing import Annotated, Literal

from hackbot_runtime import BaseAgentInputs
from pydantic import AfterValidator, Field
from pydantic_settings import SettingsConfigDict

from .limits import LIMITS

# Opus 5.5's context window is natively 1M, so the bare id needs no `[1m]` suffix.
DEFAULT_MODEL = "claude-opus-5-5"


def _zero_is_none(value):
    return value or None


class AgentInputs(BaseAgentInputs):
    bug_id: int
    # The team the run triages for, `teams/<team>/`. Add a team here when it gains its
    # directory. With none, `__main__` picks the team whose components include the bug's
    # component. With no such team, the run uses the shared rules only, in the bug's own
    # component, and never vouches for unattended apply. `config` reads it, as `TEAM`.
    team: Literal["media"] | None = None
    model: str = DEFAULT_MODEL
    # 0 means no limit, as in `limits.toml`. Only a local run can turn a limit off: the
    # bounds are for callers.
    max_turns: Annotated[
        int | None,
        AfterValidator(_zero_is_none),
        Field(json_schema_extra={"minimum": 1, "maximum": 200}),
    ] = LIMITS.turn_limit("main")
    max_budget_usd: Annotated[
        float | None,
        AfterValidator(_zero_is_none),
        Field(json_schema_extra={"exclusiveMinimum": 0, "maximum": 20}),
    ] = LIMITS.max_budget_usd
    effort: str = LIMITS.effort_for("main")

    # Compose passes an unset team as an empty string.
    model_config = SettingsConfigDict(extra="ignore", env_ignore_empty=True)
