from typing import get_args

from hackbot_agents.gecko_triage.__main__ import AgentInputs
from hackbot_agents.gecko_triage.teamconfig import TEAMS_DIR


def test_callers_cannot_turn_a_limit_off():
    properties = AgentInputs.model_json_schema()["properties"]
    assert properties["max_turns"]["minimum"] == 1
    assert properties["max_budget_usd"]["exclusiveMinimum"] == 0


def test_every_team_can_be_asked_for():
    choices, _ = get_args(AgentInputs.model_fields["team"].annotation)
    teams = {path.parent.name for path in TEAMS_DIR.glob("*/team.toml")}
    assert set(get_args(choices)) == teams
