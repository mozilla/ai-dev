from hackbot_agents.frontend_triage.__main__ import AgentInputs
from hackbot_runtime.input_schema import input_schema


def test_the_inputs_callers_can_set():
    schema = input_schema(AgentInputs)
    assert set(schema["properties"]) == {
        "bug_id",
        "model",
        "max_turns",
        "effort",
    }
    assert set(schema.get("required", [])) == {"bug_id"}
