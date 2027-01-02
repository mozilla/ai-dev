"""Tests for agents defined by their deployment record."""

import json
import tomllib
from pathlib import Path
from uuid import uuid4

import pytest
from app import agents, gcs, jobs, registry
from app.bugzilla_proxy_token import PUBLIC_READ_SCOPE
from app.config import settings

DEFINITION = {
    "description": "Does something new.",
    "config": {
        "actions": {
            "auto_apply": True,
            "always_apply": ["email.send"],
            "phabricator": {"ready_for_review": True},
            "github": {"repository": "mozilla/example"},
        },
        "bugzilla": {"scope": "public_read"},
        # For the runtime, so none of the API's business.
        "firefox": {"enabled": True},
    },
    "input_schema": {
        "type": "object",
        "properties": {
            "require_review": {"type": "boolean", "default": False},
            "runner": {"type": "string", "pattern": "^[a-z]+$", "default": "default"},
            "bug_id": {"type": "integer"},
            "mode": {"enum": ["fast", "slow"], "default": "fast"},
            "tasks": {"type": "object", "additionalProperties": {"type": "string"}},
            "parent_run_id": {"type": "string", "format": "uuid"},
            "commit": {
                "anyOf": [
                    {"type": "string", "pattern": "^[0-9a-f]{40}$"},
                    {"type": "null"},
                ]
            },
        },
        "required": ["bug_id"],
    },
}


def _configured(**tables: dict) -> dict:
    """The definition with some tables of its config replaced."""
    return {**DEFINITION, "config": {**DEFINITION["config"], **tables}}


def _record(definition: dict | None = None) -> dict:
    record = {
        "images": {"agent": "a"},
        "shape": {
            "runner": [
                {"name": "default", "runtime": "cloud_run_job", "timeout_seconds": 1800}
            ]
        },
    }
    if definition is not None:
        record["definition"] = definition
    return record


@pytest.fixture
def records(monkeypatch):
    """The environment's deployment records, by agent."""
    store: dict = {"new-agent": _record(DEFINITION)}

    async def read_json(name):
        return store.get(name.removeprefix("deployments/agents/").removesuffix(".json"))

    async def list_names(prefix):
        return [f"{prefix}{name}.json" for name in store]

    monkeypatch.setattr(registry, "_read_json", read_json)
    monkeypatch.setattr(registry, "_list_names", list_names)
    return store


@pytest.fixture
def triggered(monkeypatch):
    """What the last run was started with."""
    call: dict = {}

    async def policy(run_id, timeout_seconds):
        return {"url": "https://upload.example/", "fields": {}}

    async def trigger(job_name, env, timeout_seconds, broker_env=None):
        call.update(job=job_name, env=env, timeout=timeout_seconds)
        return "executions/e"

    monkeypatch.setattr(gcs, "generate_results_policy", policy)
    monkeypatch.setattr(jobs, "trigger_execution", trigger)
    return call


async def test_the_spec_comes_from_the_record(records):
    spec = await agents.get_agent("new-agent")
    assert spec.job_name == "hackbot-agent-new-agent"
    assert spec.description == "Does something new."
    assert spec.auto_apply_actions is True
    assert spec.auto_apply_requires_consent is False
    assert spec.always_apply_actions == {"email.send"}
    assert spec.submit_patches_for_review is True
    assert spec.github_repository == "mozilla/example"
    assert spec.bugzilla_scope is PUBLIC_READ_SCOPE
    # The default runner's own limit, so it is declared once.
    assert spec.execution_timeout_seconds == 1800


async def test_a_definition_wins_over_the_registry(records):
    records["bug-fix"] = _record(DEFINITION)
    assert (await agents.get_agent("bug-fix")).description == "Does something new."
    listed = [s for s in await agents.all_agents() if s.name == "bug-fix"]
    assert [spec.description for spec in listed] == ["Does something new."]


async def test_the_registry_is_the_fallback(records):
    # Released before it had a definition, and never released here at all.
    records["bug-fix"] = _record()
    for name in ("bug-fix", "build-repair"):
        assert await agents.get_agent(name) is agents.AGENT_REGISTRY[name]
    names = {spec.name for spec in await agents.all_agents()}
    assert names == {*agents.AGENT_REGISTRY, "new-agent"}


async def test_an_unusable_definition_does_not_fall_back(records):
    # The old entry could apply what the definition meant to hold.
    records["bug-fix"] = _record(_configured(actions={"hold_on_fridays": True}))
    assert await agents.get_agent("bug-fix") is None


async def test_an_unknown_agent(records):
    assert await agents.get_agent("nope") is None


@pytest.mark.parametrize(
    "definition",
    [
        None,
        # A setting this API doesn't know may hold actions back.
        _configured(actions={"hold_on_fridays": True}),
        _configured(actions={"github": {"repo": "mozilla/example"}}),
        _configured(actions={"github": {"repository": "https://github.com/a/b"}}),
        _configured(bugzilla={"scope": "everything"}),
        {**DEFINITION, "config": {}},
        {**DEFINITION, "input_schema": {"type": "nonsense"}},
    ],
)
async def test_an_unusable_definition_only_affects_its_agent(records, definition):
    records["broken"] = _record(definition)
    assert await agents.get_agent("broken") is None
    names = [spec.name for spec in await agents.all_agents()]
    assert "broken" not in names
    assert "new-agent" in names


@pytest.mark.parametrize("bucket", [None, ""])
async def test_a_local_api_has_only_the_registry(monkeypatch, bucket):
    monkeypatch.setattr(settings, "registry_bucket", bucket)
    assert await agents.get_agent("new-agent") is None
    assert len(await agents.all_agents()) == len(agents.AGENT_REGISTRY)


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"bug_id": "1"},
        {"bug_id": None},
        {"bug_id": 1, "mode": "medium"},
        {"bug_id": 1, "tasks": {"a": 1}},
        {"bug_id": 1, "commit": "abc"},
        {"bug_id": 1, "commit": "a" * 40 + "\n"},
        {"bug_id": 1, "parent_run_id": "not-a-uuid"},
        {"bug_id": 1, "require_review": "sometimes"},
        {"bug_id": 1, "runner": "Not A Runner"},
    ],
)
async def test_invalid_inputs_are_refused(records, payload):
    spec = await agents.get_agent("new-agent")
    with pytest.raises(ValueError):
        spec.validate_inputs(payload)


async def test_only_declared_inputs_reach_the_environment(records):
    spec = await agents.get_agent("new-agent")
    parent = uuid4()
    inputs = spec.validate_inputs(
        {
            "bug_id": 1,
            "tasks": {"a": "b"},
            "commit": None,
            "parent_run_id": str(parent),
            "require_review": True,
            "broker_url": "https://evil.example",
        }
    )
    env = agents.inputs_to_env(inputs)
    assert json.loads(env.pop("TASKS")) == {"a": "b"}
    assert env == {
        "BUG_ID": "1",
        "PARENT_RUN_ID": str(parent),
        "REQUIRE_REVIEW": "True",
        "RUNNER": "default",
    }


def test_a_run_starts(records, triggered, client, db):
    response = client.post("/agents/new-agent/runs", json={"bug_id": 7, "mode": "slow"})
    assert response.status_code == 201, response.text
    assert triggered["job"] == "hackbot-agent-new-agent"
    assert triggered["timeout"] == 1800
    assert triggered["env"]["BUG_ID"] == "7"
    assert db.added.bug_id == 7
    assert triggered["env"]["HACKBOT_RUNNER"] == "default"
    # Only the defaults this API needs: the agent has its own for the rest.
    assert db.added.inputs == {
        "require_review": False,
        "runner": "default",
        "bug_id": 7,
        "mode": "slow",
    }


@pytest.mark.parametrize(
    ("given", "expected"),
    [({}, True), ({"require_review": None}, True), ({"require_review": False}, False)],
)
def test_an_agent_can_have_its_own_default_for_review(
    records, triggered, client, db, given, expected
):
    properties = {
        **DEFINITION["input_schema"]["properties"],
        "require_review": {"type": "boolean", "default": True},
    }
    schema = {**DEFINITION["input_schema"], "properties": properties}
    records["new-agent"] = _record({**DEFINITION, "input_schema": schema})
    client.post("/agents/new-agent/runs", json={"bug_id": 7, **given})
    assert db.added.inputs["require_review"] is expected


def test_bad_inputs_are_a_422(records, triggered, client):
    response = client.post("/agents/new-agent/runs", json={"mode": "slow"})
    assert response.status_code == 422
    assert '$: "bug_id" is a required property' in response.json()["detail"]
    assert not triggered


def test_an_input_cannot_replace_what_the_platform_sets(records, triggered, client):
    schema = {"type": "object", "properties": {"results_prefix": {"type": "string"}}}
    records["new-agent"] = _record({**DEFINITION, "input_schema": schema})
    client.post("/agents/new-agent/runs", json={"results_prefix": "runs/other/"})
    assert triggered["env"]["RESULTS_PREFIX"] != "runs/other/"


def test_the_agent_is_listed_with_its_inputs(records, client):
    listed = {agent["name"]: agent for agent in client.get("/agents").json()}
    assert listed["new-agent"]["input_schema"] == DEFINITION["input_schema"]


AGENTS_DIR = Path(__file__).parents[3] / "agents"
# Every table an agent can have, whoever reads it. A misspelt one would be ignored.
KNOWN_TABLES = {
    "actions",
    "bugzilla",
    "build",
    "deploy",
    "firefox",
    "llm_provider",
    "source",
    "tracing",
}


@pytest.mark.parametrize(
    "path", sorted(AGENTS_DIR.glob("*/hackbot.toml")), ids=lambda path: path.parent.name
)
def test_every_agent_config_is_one_this_api_can_use(path):
    """The deploy carries the file as it is, so a mistake has to be caught here."""
    config = tomllib.loads(path.read_text())
    assert set(config) <= KNOWN_TABLES
    # TODO: Require it once AGENT_REGISTRY is dropped.
    if "actions" not in config:
        assert path.parent.name in agents.AGENT_REGISTRY
        return
    shape = config.pop("deploy")
    for runner in shape["runner"]:
        runner.setdefault("timeout_seconds", 7200)
    definition = {**DEFINITION, "config": config}
    agents._spec_from_record(
        path.parent.name, {"shape": shape, "definition": definition}
    )
