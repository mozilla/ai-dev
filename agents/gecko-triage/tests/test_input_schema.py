from typing import get_args

from hackbot_agents.gecko_triage.__main__ import AgentInputs
from hackbot_agents.gecko_triage.teamconfig import TEAMS_DIR
from hackbot_runtime.input_schema import input_schema


def test_the_inputs_callers_can_set():
    schema = input_schema(AgentInputs)
    assert set(schema["properties"]) == {
        "bug_id",
        "team",
        "model",
        "max_turns",
        "max_budget_usd",
        "effort",
    }
    assert set(schema.get("required", [])) == {"bug_id"}


def test_callers_cannot_turn_a_limit_off():
    properties = input_schema(AgentInputs)["properties"]
    assert properties["max_turns"]["minimum"] == 1
    assert properties["max_budget_usd"]["exclusiveMinimum"] == 0


def test_every_team_can_be_asked_for():
    choices, _ = get_args(AgentInputs.model_fields["team"].annotation)
    teams = {path.parent.name for path in TEAMS_DIR.glob("*/team.toml")}
    assert set(get_args(choices)) == teams
