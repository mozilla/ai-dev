import json
from pathlib import Path

import pytest
from hackbot_deploy import manifest
from hackbot_deploy.schema import DeployConfig, config_hash, resource_stem
from pydantic import ValidationError

JOB = {"name": "default", "runtime": "cloud_run_job", "cpu": "6", "memory": "24Gi"}
BATCH = {"name": "android", "runtime": "cloud_batch", "machine_type": "n2-standard-8"}

# A secret a shape may hand the agent (schema.py's limits).
AGENT_SECRET = "wandb-api-key"  # pragma: allowlist secret

TOML = '[[deploy.runner]]\nname = "default"\nruntime = "cloud_run_job"\ncpu = "1"\n'


def config(
    *, secret_env: dict | None = None, runners: tuple = (), **fields: object
) -> DeployConfig:
    """A [deploy] table: ``fields`` go on the default runner, ``runners`` follow it."""
    table: dict = {"runner": [{**JOB, **fields}, *runners]}
    if secret_env is not None:
        table["secret_env"] = secret_env
    return DeployConfig.model_validate(table)


def test_agents_without_a_deploy_table_are_left_out(tmp_path: Path) -> None:
    (tmp_path / "deployed").mkdir()
    (tmp_path / "deployed" / "hackbot.toml").write_text(TOML + 'memory = "2Gi"\n')
    (tmp_path / "in-progress").mkdir()
    (tmp_path / "in-progress" / "hackbot.toml").write_text(
        '[source]\nrepo_url = "https://example.com/x.git"\n'
    )

    assert list(manifest.load_configs(tmp_path)) == ["deployed"]


def test_no_agent_can_be_called_all(tmp_path: Path) -> None:
    (tmp_path / "all").mkdir()
    (tmp_path / "all" / "hackbot.toml").write_text(TOML + 'memory = "2Gi"\n')
    with pytest.raises(manifest.ManifestError, match="'all'"):
        manifest.load_configs(tmp_path)


def test_an_invalid_table_names_the_file(tmp_path: Path) -> None:
    (tmp_path / "typo").mkdir()
    path = tmp_path / "typo" / "hackbot.toml"
    path.write_text(TOML + 'memory_gb = "2Gi"\n')

    with pytest.raises(manifest.ManifestError, match=str(path)):
        manifest.load_configs(tmp_path)


def test_an_agent_and_another_agents_runner_never_share_a_name() -> None:
    # bug-fix's android runner and an agent called bug-fix-android coexist.
    configs = {
        "bug-fix": config(runners=(BATCH,)),
        "bug-fix-android": config(),
    }
    manifest.check_names(configs)
    stems = {
        resource_stem(agent, runner.name)
        for agent, cfg in configs.items()
        for runner in cfg.runner
    }
    assert stems == {"bug-fix", "bug-fix--android", "bug-fix-android"}


@pytest.mark.parametrize("agent", ["bug--fix", "Bug-fix", "bug-fix-", "1-fix"])
def test_agent_names_follow_the_runner_name_rule(agent: str) -> None:
    with pytest.raises(manifest.ManifestError, match="single hyphens"):
        manifest.check_names({agent: config()})


@pytest.mark.parametrize("runner", ["a--b", "a-", "-a"])
def test_runner_names_cannot_hold_the_separator(runner: str) -> None:
    with pytest.raises(ValidationError):
        config(runners=({**BATCH, "name": runner},))


def test_job_names_must_fit() -> None:
    agent = "autowebcompat-intervention"  # the longest agent name so far
    # hackbot-agent-autowebcompat-intervention--<runner>-stage: 48 plus the runner.
    manifest.check_names({agent: config(runners=({**BATCH, "name": "a" * 15},))})
    with pytest.raises(manifest.ManifestError, match="64-character"):
        manifest.check_names({agent: config(runners=({**BATCH, "name": "a" * 16},))})


def test_the_hash_includes_the_agent_name() -> None:
    entry = config().manifest_entry()
    assert config_hash("one", entry) != config_hash("other", entry)


def test_the_hash_never_changes() -> None:
    # Images and deployment records already carry these hashes, so what this
    # shape hashed to when the first ones were built must stay the same.
    entry = config(
        timeout_seconds=7200, broker={"cpu": "1", "memory": "512Mi"}
    ).manifest_entry()
    assert config_hash("build-repair", entry) == "bac6c569bdff95f7"


def test_the_hash_ignores_key_order() -> None:
    entry = config(secret_env={"B": AGENT_SECRET, "A": AGENT_SECRET}).manifest_entry()
    reordered = dict(reversed(list(entry.items())))
    assert config_hash("a", entry) == config_hash("a", reordered)


def test_an_empty_table_hashes_like_a_missing_one() -> None:
    assert config_hash("a", config().manifest_entry()) == config_hash(
        "a", config(secret_env={}).manifest_entry()
    )


def test_package_versions(tmp_path: Path) -> None:
    for name, content in (("agents/a", "0.3.1\n"), ("services/ui", "1.2.0")):
        (tmp_path / name).mkdir(parents=True)
        (tmp_path / name / "VERSION").write_text(content)
    (tmp_path / "services" / "none").mkdir(parents=True)
    (tmp_path / "services" / "two").mkdir(parents=True)
    (tmp_path / "services" / "two" / "VERSION").write_text("1.0\n2.0\n")

    assert manifest.package_version(tmp_path, "agents/a") == "0.3.1"
    assert manifest.package_version(tmp_path, "services/ui") == "1.2.0"
    with pytest.raises(manifest.ManifestError, match="no VERSION file"):
        manifest.package_version(tmp_path, "services/none")
    with pytest.raises(manifest.ManifestError, match="one version"):
        manifest.package_version(tmp_path, "services/two")


def _schema(**inputs: dict) -> str:
    """The JSON Schema of an AgentInputs with these fields and the shared ones."""
    shared = {"require_review": {"type": "boolean"}, "runner": {"type": "string"}}
    return json.dumps({"type": "object", "properties": {**shared, **inputs}})


def _agent(root: Path, table: str, schema: str | None = None) -> tuple[Path, Path]:
    toml, inputs = root / "hackbot.toml", root / "my-agent.inputs.json"
    toml.write_text(table)
    (root / "pyproject.toml").write_text('[project]\ndescription = "Mine."\n')
    if schema is not None:
        inputs.write_text(schema)
    return toml, inputs


def test_the_definition_carries_the_whole_file_but_the_shape(tmp_path: Path) -> None:
    table = (
        "[actions]\nauto_apply = true\n[actions.github]\nrepository = 'a/b'\n"
        "[not_known_here]\nx = 1\n"
        "[[deploy.runner]]\nname = 'default'\n"
    )
    assert manifest.load_definition(*_agent(tmp_path, table, _schema())) == {
        "description": "Mine.",
        "input_schema": json.loads(_schema()),
        "config": {
            "actions": {"auto_apply": True, "github": {"repository": "a/b"}},
            "not_known_here": {"x": 1},
        },
    }


def test_an_empty_actions_table_is_enough(tmp_path: Path) -> None:
    definition = manifest.load_definition(*_agent(tmp_path, "[actions]\n", _schema()))
    assert definition and definition["config"] == {"actions": {}}


def test_an_agent_without_the_table_has_no_definition(tmp_path: Path) -> None:
    assert manifest.load_definition(*_agent(tmp_path, "[source]\n")) is None


@pytest.mark.parametrize("schema", [None, "not json"])
def test_a_definition_needs_the_input_schema(
    tmp_path: Path, schema: str | None
) -> None:
    with pytest.raises(manifest.ManifestError, match="no usable input schema"):
        manifest.load_definition(*_agent(tmp_path, "[actions]\n", schema))


@pytest.mark.parametrize(
    ("name", "declared", "message"),
    [
        ("broker_url", {"type": "string"}, "the platform sets BROKER_URL"),
        ("sentry_environment", {"type": "string"}, "sets SENTRY_ENVIRONMENT"),
        ("run_id", {"type": "string"}, "the platform sets RUN_ID"),
        ("runner", {"type": "integer"}, "must be .*string"),
        ("bug_id", {"type": "string"}, "must be .*integer"),
        ("parent_run_id", {"type": "string"}, "must be .*uuid"),
    ],
)
def test_inputs_the_platform_could_not_pass_are_refused(
    tmp_path: Path, name: str, declared: dict, message: str
) -> None:
    schema = _schema(**{name: declared})
    with pytest.raises(manifest.ManifestError, match=f"input {name}: .*{message}"):
        manifest.load_definition(*_agent(tmp_path, "[actions]\n", schema))


@pytest.mark.parametrize(
    ("name", "declared"),
    [
        ("weave_project", {"type": "string"}),
        ("bug_id", {"anyOf": [{"type": "integer"}, {"type": "null"}]}),
        ("parent_run_id", {"type": "string", "format": "uuid", "title": "Parent"}),
    ],
)
def test_inputs_the_platform_can_pass_are_accepted(
    tmp_path: Path, name: str, declared: dict
) -> None:
    schema = _schema(**{name: declared})
    assert manifest.load_definition(*_agent(tmp_path, "[actions]\n", schema))


def test_an_agent_has_to_have_the_shared_inputs(tmp_path: Path) -> None:
    schema = json.dumps({"properties": {"bug_id": {"type": "integer"}}})
    with pytest.raises(manifest.ManifestError, match="BaseAgentInputs"):
        manifest.load_definition(*_agent(tmp_path, "[actions]\n", schema))


def test_a_definition_needs_a_description(tmp_path: Path) -> None:
    toml, inputs = _agent(tmp_path, "[actions]\n", "{}")
    (tmp_path / "pyproject.toml").write_text("[project]\n")
    with pytest.raises(manifest.ManifestError, match="no project description"):
        manifest.load_definition(toml, inputs)
