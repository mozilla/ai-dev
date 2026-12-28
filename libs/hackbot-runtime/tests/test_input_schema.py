"""Tests for exporting an agent's inputs as JSON Schema."""

import json
import sys
from types import ModuleType
from typing import Annotated
from uuid import UUID

import pytest
from hackbot_runtime.input_schema import DefinitionError, input_schema, main
from pydantic import Field
from pydantic_settings import BaseSettings


class AgentInputs(BaseSettings):
    bug_id: int
    parent_run_id: UUID | None = None
    max_turns: Annotated[int, Field(ge=1)] = 30


def test_every_field_is_in_the_schema():
    schema = input_schema(AgentInputs)
    assert set(schema["properties"]) == {"bug_id", "parent_run_id", "max_turns"}
    assert schema["required"] == ["bug_id"]
    assert schema["properties"]["max_turns"]["minimum"] == 1


def _model(**fields) -> type[BaseSettings]:
    return type(
        "AgentInputs",
        (BaseSettings,),
        {
            "__module__": __name__,
            "__annotations__": {name: kind for name, (kind, _) in fields.items()},
            **{name: default for name, (_, default) in fields.items()},
        },
    )


@pytest.mark.parametrize(
    ("name", "kind", "default", "message"),
    [
        ("broker_url", str, "", "get it from the HackbotContext"),
        ("run_id", str, "", "get it from the HackbotContext"),
        ("runner", str, "", "the platform handles it"),
        ("bug_id", str, "", "must be .*integer"),
        ("parent_run_id", str, "", "must be .*uuid"),
        ("depth", int, Field(1, validation_alias="CLONE_DEPTH"), "alias"),
    ],
)
def test_inputs_the_platform_could_not_pass_are_refused(name, kind, default, message):
    with pytest.raises(DefinitionError, match=message):
        input_schema(_model(**{name: (kind, default)}))


def test_it_prints_the_schema(monkeypatch, capsys):
    module = ModuleType("hackbot_agents.my_agent.__main__")
    module.AgentInputs = AgentInputs
    for name in ("hackbot_agents", "hackbot_agents.my_agent"):
        monkeypatch.setitem(sys.modules, name, ModuleType(name))
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(sys, "argv", ["input_schema", "my-agent"])

    main()
    assert json.loads(capsys.readouterr().out) == input_schema(AgentInputs)
