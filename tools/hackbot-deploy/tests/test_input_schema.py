"""scripts/input_schema.py: exporting an agent's inputs as JSON Schema."""

import json
import os
import runpy
import subprocess
import sys
import tomllib
from pathlib import Path
from types import ModuleType
from typing import Annotated

import pytest
from hackbot_deploy import manifest
from pydantic import BaseModel, Field

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "tools/hackbot-deploy/scripts/input_schema.py"
# TODO: Every agent, once hackbot-api's AGENT_REGISTRY is dropped.
DEFINED_AGENTS = sorted(
    path.parent.name
    for path in REPO.glob("agents/*/hackbot.toml")
    if "actions" in tomllib.loads(path.read_text())
)


@pytest.fixture(scope="session")
def agents_python(tmp_path_factory):
    """The Python of an environment with every defined agent installed."""
    venv = tmp_path_factory.mktemp("agents") / "venv"
    packages = [f"--package=hackbot-agent-{name}" for name in DEFINED_AGENTS]
    subprocess.run(
        ["uv", "sync", "--frozen", "--quiet", *packages],
        cwd=REPO,
        env={**os.environ, "UV_PROJECT_ENVIRONMENT": str(venv)},
        check=True,
    )
    return venv / "bin" / "python"


@pytest.mark.parametrize("agent", DEFINED_AGENTS)
def test_every_agent_has_a_definition_that_can_be_released(
    agent, agents_python, tmp_path
):
    """As the build and the release do it, so a mistake fails here and not the release."""
    with SCRIPT.open() as script:
        result = subprocess.run(
            [agents_python, "-", agent],
            stdin=script,
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )
    assert result.returncode == 0, result.stderr
    inputs = tmp_path / "inputs.json"
    inputs.write_text(result.stdout)
    assert manifest.load_definition(REPO / "agents" / agent / "hackbot.toml", inputs)


class BaseAgentInputs(BaseModel):
    """Stands in for hackbot-runtime's, which isn't installed here."""


def _print_schema(monkeypatch, inputs: type | None) -> None:
    """Run the script on an agent whose ``AgentInputs`` is ``inputs``."""
    runtime = ModuleType("hackbot_runtime")
    runtime.BaseAgentInputs = BaseAgentInputs
    module = ModuleType("hackbot_agents.my_agent.__main__")
    module.AgentInputs = inputs
    packages = (ModuleType("hackbot_agents"), ModuleType("hackbot_agents.my_agent"))
    for fake in (runtime, *packages, module):
        monkeypatch.setitem(sys.modules, fake.__name__, fake)
    monkeypatch.setattr(sys, "argv", ["input_schema", "my-agent"])
    runpy.run_path(str(SCRIPT), run_name="__main__")


def test_it_prints_the_schema(monkeypatch, capsys):
    class AgentInputs(BaseAgentInputs):
        bug_id: int
        max_turns: Annotated[int, Field(ge=1)] = 30

    _print_schema(monkeypatch, AgentInputs)
    schema = json.loads(capsys.readouterr().out)
    assert set(schema["properties"]) == {"bug_id", "max_turns"}
    assert schema["required"] == ["bug_id"]
    assert schema["properties"]["max_turns"]["minimum"] == 1


@pytest.mark.parametrize("inputs", [None, BaseModel])
def test_only_inputs_with_the_shared_ones_count(monkeypatch, capsys, inputs):
    with pytest.raises(SystemExit):
        _print_schema(monkeypatch, inputs)
    assert "based on BaseAgentInputs" in capsys.readouterr().err
