"""Read what the repository says about each deployable.

An agent's ``hackbot.toml``, checking its ``[deploy]`` table, and the version of an
agent or a service, in its ``VERSION`` file. An agent without a ``[deploy]``
table isn't deployed yet and is left out.
"""

import json
import re
import tomllib
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from hackbot_deploy.deploy import ENVIRONMENTS
from hackbot_deploy.schema import (
    INPUT_RESERVED_ENV,
    INPUT_SCHEMAS,
    NAME_PATTERN,
    SHARED_INPUTS,
    DeployConfig,
)

# A Cloud Run Job name is a DNS label, so at most 63 characters (tested: Cloud
# Run creates and runs a Job with a 63-character name, shortening its
# executions' names to fit). 49 is the limit for services, not Jobs.
MAX_JOB_NAME = 63


class ManifestError(Exception):
    """An agent's ``[deploy]`` table, or a ``VERSION`` file, is invalid."""


def load_config(path: Path) -> DeployConfig | None:
    """Return the ``[deploy]`` table of one ``hackbot.toml``, or None without one."""
    with path.open("rb") as fh:
        data = tomllib.load(fh)
    if "deploy" not in data:
        return None
    try:
        return DeployConfig.model_validate(data["deploy"])
    except ValidationError as exc:
        raise ManifestError(f"{path}: invalid [deploy] table\n{exc}") from exc


def check_input_schema(schema: dict[str, Any]) -> None:
    """Raise ManifestError if hackbot-api couldn't use the agent's inputs."""
    properties = schema.get("properties", {})
    for name in SHARED_INPUTS:
        if name not in properties:
            raise ManifestError(
                f"input {name}: missing; AgentInputs has to inherit from "
                "hackbot-runtime's BaseAgentInputs"
            )
    for name, declared in properties.items():
        if name.upper() in INPUT_RESERVED_ENV:
            raise ManifestError(
                f"input {name}: the platform sets {name.upper()}, so it can't be an "
                "input"
            )
        expected = INPUT_SCHEMAS.get(name)
        if not expected:
            continue
        for option in declared.get("anyOf", [declared]):
            if option != {"type": "null"} and not option.items() >= expected.items():
                raise ManifestError(f"input {name}: its schema must be {expected}")


def load_definition(path: Path, input_schema: Path | None) -> dict[str, Any] | None:
    """Return what hackbot-api needs to know about the agent of a ``hackbot.toml``.

    The description in the ``pyproject.toml`` next to it, its inputs' JSON Schema,
    which its image printed into ``input_schema`` (scripts/input_schema.py),
    and, as ``config``, the file itself. What the config means is the API's concern,
    so a new setting needs no change here. ``[deploy]`` is left out: the record has
    it as the shape.
    """
    with path.open("rb") as fh:
        config = tomllib.load(fh)
    # TODO: Require it once hackbot-api's AGENT_REGISTRY is dropped. Until then, an
    # agent without it is one that is still registered there.
    if "actions" not in config:
        return None
    config.pop("deploy", None)
    pyproject = path.with_name("pyproject.toml")
    try:
        with pyproject.open("rb") as fh:
            description = tomllib.load(fh)["project"]["description"]
    except (OSError, KeyError) as exc:
        raise ManifestError(f"{pyproject}: no project description ({exc})") from exc
    if not input_schema:
        raise ManifestError(f"{path}: an [actions] table needs the inputs' JSON Schema")
    try:
        schema = json.loads(input_schema.read_text())
    except (OSError, ValueError) as exc:
        raise ManifestError(f"{path}: no usable input schema: {exc}") from exc
    try:
        check_input_schema(schema)
    except ManifestError as exc:
        raise ManifestError(f"{path}: {exc}") from exc
    return {
        "description": description,
        "input_schema": schema,
        "config": config,
    }


def package_version(root: Path, deployable: str) -> str:
    """Return a deployable's version: its VERSION file, which its package reads.

    Bumping it is what releases it.
    """
    try:
        version = (root / deployable / "VERSION").read_text().strip()
    except OSError as exc:
        raise ManifestError(f"{deployable}: no VERSION file ({exc})") from exc
    if not version or any(c.isspace() for c in version):
        raise ManifestError(
            f"{deployable}: VERSION must hold one version, not {version!r}"
        )
    return version


def load_configs(agents_dir: Path) -> dict[str, DeployConfig]:
    """Return every deployable agent under ``agents_dir``, keyed by directory name."""
    configs: dict[str, DeployConfig] = {}
    for path in sorted(agents_dir.glob("*/hackbot.toml")):
        config = load_config(path)
        if config is not None:
            configs[path.parent.name] = config
    # Deploys say "all" for every agent (dev/agents/all, promote all).
    if "all" in configs:
        raise ManifestError(f"{agents_dir}/all: no agent can be called 'all'")
    check_names(configs)
    return configs


def check_names(configs: dict[str, DeployConfig]) -> None:
    """Refuse names that can't name an agent's infrastructure.

    An agent's name follows the same rule as a runner's: no ``--``, which
    joins the two in resource names, so names never collide. And every
    runner's Job name has to fit, in every environment.
    """
    for agent in sorted(configs):
        if not re.match(NAME_PATTERN, agent):
            raise ManifestError(
                f"agents/{agent}: an agent name is lowercase words joined by single hyphens"
            )
        for runner in configs[agent].runner:
            for env in ENVIRONMENTS.values():
                name = env.job_name(agent, runner.name)
                if len(name) > MAX_JOB_NAME:
                    raise ManifestError(
                        f"{agent}'s {runner.name!r} runner would need the {len(name)}-character "
                        f"name {name!r}; the limit is {MAX_JOB_NAME}, so shorten the runner's name"
                    )
