"""Tests for the shared `require_review` run input."""

import pytest
from app import gcs, jobs
from app.routers.runs import create_run
from conftest import FakeSession, agent_record


@pytest.fixture(autouse=True)
def _agents(records):
    bug = {"bug_id": {"type": "integer"}}
    tasks = {"failure_tasks": {"type": "object"}}
    records["bug-fix"] = agent_record("bug-fix", **bug)
    records["autowebcompat-repro"] = agent_record("autowebcompat-repro", **bug)
    records["build-repair"] = agent_record("build-repair", **tasks)


async def _create(monkeypatch, payload: dict, agent: str = "bug-fix"):
    triggered = {}

    async def fake_policy(run_id, timeout_seconds):
        return {"url": "https://upload.example/", "fields": {"key": "v"}}

    async def fake_trigger(job_name, env, timeout_seconds, broker_env=None):
        triggered["job_name"] = job_name
        triggered["env"] = env
        return "projects/p/locations/l/jobs/j/executions/e"

    monkeypatch.setattr(gcs, "run_prefix", lambda run_id: f"results/{run_id}/")
    monkeypatch.setattr(gcs, "generate_results_policy", fake_policy)
    monkeypatch.setattr(jobs, "trigger_execution", fake_trigger)

    db = FakeSession()
    await create_run(
        agent,
        payload,
        requested_via=None,
        account_id=None,
        on_behalf_of=None,
        dedupe_key=None,
        db=db,
    )
    return db.added, triggered


# --- what reaches the database ------------------------------------------- #


async def test_omitted_flag_defaults_to_false(monkeypatch):
    run, _ = await _create(monkeypatch, {"bug_id": 1889001})
    assert run.inputs["require_review"] is False


async def test_every_agent_accepts_and_persists_the_flag(monkeypatch):
    for agent, payload in (
        ("bug-fix", {"bug_id": 1}),
        ("autowebcompat-repro", {"bug_id": 1}),
        ("build-repair", {"failure_tasks": {"t": "1"}}),
    ):
        for value in (True, False):
            run, _ = await _create(
                monkeypatch, {**payload, "require_review": value}, agent=agent
            )
            assert run.inputs["require_review"] is value


# --- what the agent sees -------------------------------------------------- #


async def test_the_agent_gets_the_flag_as_an_input(monkeypatch):
    _, triggered = await _create(
        monkeypatch, {"bug_id": 1889001, "require_review": True}
    )
    assert triggered["env"]["REQUIRE_REVIEW"] == "True"
    assert triggered["env"]["BUG_ID"] == "1889001"


# --- validation ---------------------------------------------------------- #


async def test_non_boolean_flag_is_rejected(monkeypatch):
    with pytest.raises(Exception) as exc:
        await _create(monkeypatch, {"bug_id": 1889001, "require_review": "sometimes"})
    assert getattr(exc.value, "status_code", None) == 422
