from hackbot_agents.test_plan_generator.__main__ import AgentInputs
from hackbot_runtime.input_schema import input_schema


def test_the_inputs_callers_can_set():
    schema = input_schema(AgentInputs)
    assert set(schema["properties"]) == {
        "feature_name",
        "feature_description",
        "test_scope",
        "channel",
        "model",
        "max_turns",
        "effort",
    }
    assert set(schema.get("required", [])) == {
        "feature_name",
        "test_scope",
        "feature_description",
    }
