"""Every AgentInputs field must be passed through by compose, or Docker drops it."""

from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

COMPOSE = Path(__file__).resolve().parents[1] / "compose.yml"


def _env() -> dict[str, str | None]:
    spec = yaml.safe_load(COMPOSE.read_text())
    env = spec["services"]["perf-confirm-culprit-agent"]["environment"]
    return {
        item.split("=", 1)[0].strip(): (item.split("=", 1)[1] if "=" in item else None)
        for item in env
    }


def test_every_agent_input_is_passed_through():
    from hackbot_agents.perf_confirm_culprit.__main__ import AgentInputs

    missing = {n.upper() for n in AgentInputs.model_fields} - set(_env())
    assert not missing
