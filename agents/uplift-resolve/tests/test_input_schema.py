from hackbot_agents.uplift_resolve.__main__ import AgentInputs
from hackbot_runtime.input_schema import input_schema


def test_the_inputs_callers_can_set():
    schema = input_schema(AgentInputs)
    assert set(schema["properties"]) == {
        "target_branch",
        "target_commit",
        "sources",
        "bug_id",
        "model",
        "effort",
        "max_turns",
    }
    assert set(schema.get("required", [])) == {"sources", "target_branch"}
