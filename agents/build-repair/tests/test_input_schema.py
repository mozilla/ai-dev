from hackbot_agents.build_repair.__main__ import AgentInputs
from hackbot_runtime.input_schema import input_schema


def test_the_inputs_callers_can_set():
    schema = input_schema(AgentInputs)
    assert set(schema["properties"]) == {
        "failure_tasks",
        "git_commit",
        "bug_id",
        "run_try_push",
        "model",
        "max_turns",
    }
    assert set(schema.get("required", [])) == {"failure_tasks"}
