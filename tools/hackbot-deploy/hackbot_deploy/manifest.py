"""Read what the repository says about each deployable.

An agent's ``[deploy]`` table, in its ``hackbot.toml``, and the version of an
agent or a service, in its ``VERSION`` file. An agent without a ``[deploy]``
table isn't deployed yet and is left out.
"""

import re
import tomllib
from pathlib import Path

from pydantic import ValidationError

from hackbot_deploy.deploy import ENVIRONMENTS
from hackbot_deploy.schema import NAME_PATTERN, DeployConfig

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
