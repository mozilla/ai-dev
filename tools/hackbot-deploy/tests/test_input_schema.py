"""scripts/input_schema.py: exporting an agent's inputs as JSON Schema."""

import importlib.util
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path
from types import ModuleType
from typing import Annotated
from uuid import UUID

import pytest
from hackbot_deploy import manifest
from pydantic import Field
from pydantic_settings import BaseSettings

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "tools/hackbot-deploy/scripts/input_schema.py"
# TODO: Every agent, once hackbot-api's AGENT_REGISTRY is dropped.
DEFINED_AGENTS = sorted(
    path.parent.name
    for path in REPO.glob("agents/*/hackbot.toml")
    if "actions" in tomllib.loads(path.read_text())
)


@pytest.fixture(scope="session")
def script():
    # A standalone script, not part of the package: load it from its path.
    spec = importlib.util.spec_from_file_location("input_schema", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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


class AgentInputs(BaseSettings):
    bug_id: int
    parent_run_id: UUID | None = None
    max_turns: Annotated[int, Field(ge=1)] = 30


def test_it_prints_the_schema(script, monkeypatch, capsys):
    module = ModuleType("hackbot_agents.my_agent.__main__")
    module.AgentInputs = AgentInputs
    for name in ("hackbot_agents", "hackbot_agents.my_agent"):
        monkeypatch.setitem(sys.modules, name, ModuleType(name))
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(sys, "argv", ["input_schema", "my-agent"])

    script.main()
    schema = json.loads(capsys.readouterr().out)
    assert set(schema["properties"]) == {"bug_id", "parent_run_id", "max_turns"}
    assert schema["required"] == ["bug_id"]
    assert schema["properties"]["max_turns"]["minimum"] == 1
