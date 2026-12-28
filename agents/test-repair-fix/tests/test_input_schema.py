from hackbot_agents.test_repair_fix.__main__ import AgentInputs
from hackbot_runtime.input_schema import input_schema


def test_the_inputs_callers_can_set():
    schema = input_schema(AgentInputs)
    assert set(schema["properties"]) == {
        "parent_run_id",
        "skip_firefox_build",
        "model",
        "max_turns",
    }
    assert set(schema.get("required", [])) == {"parent_run_id"}
