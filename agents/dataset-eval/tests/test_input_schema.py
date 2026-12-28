from hackbot_agents.dataset_eval.__main__ import AgentInputs
from hackbot_runtime.input_schema import input_schema


def test_the_inputs_callers_can_set():
    schema = input_schema(AgentInputs)
    assert set(schema["properties"]) == {
        "dataset",
        "agent",
        "harness",
        "model",
        "effort",
        "reps",
        "tasks",
        "example_timeout_min",
        "judge_model",
        "judge_effort",
        "judge_rubric",
        "label",
        "weave_project",
    }
    assert set(schema.get("required", [])) == {"dataset", "judge_rubric"}
