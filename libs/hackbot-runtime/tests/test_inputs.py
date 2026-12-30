import pytest
from hackbot_runtime import BaseAgentInputs
from pydantic import ValidationError


class AgentInputs(BaseAgentInputs):
    bug_id: int


def test_an_agent_has_the_shared_inputs_and_its_own(monkeypatch):
    monkeypatch.setenv("BUG_ID", "1")
    monkeypatch.setenv("REQUIRE_REVIEW", "True")
    inputs = AgentInputs()
    assert inputs.model_dump() == {
        "require_review": True,
        "runner": "default",
        "bug_id": 1,
    }
    schema = AgentInputs.model_json_schema()
    assert set(schema["properties"]) == {"require_review", "runner", "bug_id"}
    assert schema["required"] == ["bug_id"]


def test_a_runner_has_a_valid_name():
    with pytest.raises(ValidationError):
        AgentInputs(bug_id=1, runner="Not A Runner")
