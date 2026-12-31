"""The agents Hackbot can run, and what the platform does for each.

An agent describes itself. Its ``hackbot.toml``, the description in its
``pyproject.toml`` and the JSON Schema of its ``AgentInputs`` make up its
*definition*, which its release writes to its deployment record. So a new agent
needs nothing here.
"""

import asyncio
import json
import logging
from dataclasses import dataclass
from typing import Annotated, Any, Literal

import jsonschema_rs
from pydantic import BaseModel, ConfigDict, Field

from app import registry
from app.bugzilla_proxy_token import (
    PUBLIC_READ_SCOPE,
    PUBLIC_READ_WITH_ATTACHMENTS,
    BugzillaScope,
    token_lifetime,
)

log = logging.getLogger(__name__)


# Inputs this API acts on, so it needs their values even if a request omits them.
_API_INPUTS = ("require_review", "runner")


def _api_input_defaults(schema: dict[str, Any]) -> dict[str, Any]:
    """The defaults an agent's JSON Schema gives the inputs this API acts on."""
    properties = schema["properties"]
    return {
        name: properties[name]["default"]
        for name in _API_INPUTS
        if name in properties and "default" in properties[name]
    }


@dataclass(frozen=True)
class AgentSpec:
    name: str
    description: str
    job_name: str
    # The JSON Schema of the agent's inputs.
    input_schema: dict[str, Any]
    # How long an execution may run.
    execution_timeout_seconds: int
    # Whether this agent's recorded actions are applied AUTOMATICALLY when a run
    # succeeds. Off by default: actions are still recorded and can always be
    # applied manually from the UI; only opted-in agents auto-apply.
    auto_apply_actions: bool = False
    # The Bugzilla access this agent's runs get, minted per run as a capability
    # token for `bugzilla-proxy` and handed to the broker container. None means
    # the broker falls back to its own Bugzilla credential.
    #
    # Takes effect only where `bugzilla_proxy_url` is set. Until then no token is
    # minted, so an agent can declare its scope before the proxy
    # is deployed. See docs/hackbot/platform/bugzilla-proxy.md.
    bugzilla_scope: BugzillaScope | None = None
    # Whether auto-apply additionally needs the run's own say-so: `findings.auto_apply`
    # must be True, or the actions are recorded and held. Set this for agents that
    # judge their results one run at a time, since only the agent knows how sure it
    # was; this is where that verdict is honored. Fails closed, so a run that reports
    # no verdict never qualifies.
    auto_apply_requires_consent: bool = False
    # Per-action overrides for the agent-level auto-apply policy.
    always_apply_actions: frozenset[str] = frozenset()
    never_apply_actions: frozenset[str] = frozenset()
    # Whether a successful run is expected to deliver its result as recorded actions.
    # When set, a run that records none, or leaves a patch without a patch action, is
    # reported as an error. Agents that may legitimately finish without acting (or
    # without Phabricator submission tools) must not set it.
    expects_actions: bool = False
    # Whether this agent's `phabricator.submit_patch` revisions are filed ready for
    # review. Off by default: new revisions are filed as drafts, so an engineer can
    # commandeer them and submit for review.
    submit_patches_for_review: bool = False
    # The one GitHub repository ("owner/repo") this agent's `github.submit_patch`
    # actions may open pull requests on; unset, they are refused. It is set here,
    # not taken from the run, because the run's artifact is agent-written. It must
    # be the repository of the agent's `[source].repo_url`, since its commit is
    # built on that checkout.
    github_repository: str | None = None

    def __post_init__(self) -> None:
        # A run's Bugzilla token must outlive it, and IAM caps how long a token
        # can live, so an agent with a scope and too long a timeout could never
        # be served. Refused here, when its definition is read, rather than as a
        # failed start on every run.
        if self.bugzilla_scope is not None:
            token_lifetime(self.execution_timeout_seconds)

    def validate_inputs(self, payload: dict[str, Any]) -> dict[str, Any]:
        """The agent's inputs from a request, or ValueError if they are invalid."""
        # Null means unset. An input the agent doesn't declare is dropped, so it
        # never reaches its environment.
        declared = self.input_schema["properties"]
        given = {k: v for k, v in payload.items() if k in declared and v is not None}
        inputs = {**_api_input_defaults(self.input_schema), **given}
        validator = jsonschema_rs.Draft202012Validator(
            self.input_schema, validate_formats=True
        )
        errors = [
            ".".join(["$", *map(str, error.instance_path)]) + f": {error.message}"
            for error in validator.iter_errors(inputs)
        ]
        if errors:
            raise ValueError("; ".join(errors))
        return inputs


DEFAULT_RUNNER = "default"


def runner_job_name(agent: AgentSpec, runner: str) -> str:
    """The Cloud Run Job of one of the agent's runners, without the suffix.

    ``default`` is the agent's own Job; any other runner's adds ``--<runner>``,
    as Terraform names it.
    """
    return agent.job_name if runner == DEFAULT_RUNNER else f"{agent.job_name}--{runner}"


def inputs_to_env(inputs: dict[str, Any]) -> dict[str, str]:
    """Serialise an agent's validated inputs into Cloud Run Job env overrides.

    Each schema field maps to an upper-cased env var (``bug_id`` -> ``BUG_ID``);
    ``None`` values are skipped, and the agent reads them back via
    ``pydantic_settings.BaseSettings`` (which upper-cases field names by
    default). Lists/dicts are JSON-encoded. Deploy-time constants (e.g. the
    broker loopback URL) are NOT inputs — they belong in the Job's static env
    config, not here.
    """
    env: dict[str, str] = {}
    for name, value in inputs.items():
        if value is None:
            continue
        if isinstance(value, str):
            env[name.upper()] = value
        elif isinstance(value, (list, dict)):
            env[name.upper()] = json.dumps(value)
        else:
            env[name.upper()] = str(value)
    return env


_BUGZILLA_SCOPES = {
    "public_read": PUBLIC_READ_SCOPE,
    "public_read_with_attachments": PUBLIC_READ_WITH_ATTACHMENTS,
}


class _Table(BaseModel):
    """A table of ``hackbot.toml`` that this API applies.

    A setting it doesn't know makes the agent unavailable, since ignoring it could
    apply actions that it was meant to hold.
    """

    model_config = ConfigDict(extra="forbid")


class PhabricatorActions(_Table):
    """``[actions.phabricator]``."""

    ready_for_review: bool = False


class GitHubActions(_Table):
    """``[actions.github]``."""

    repository: Annotated[
        str | None, Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    ] = None


class ActionsConfig(_Table):
    """``[actions]``: what happens to the actions a run records.

    Empty, they all wait for a person. `AgentSpec` documents each setting.
    """

    auto_apply: bool = False
    requires_consent: bool = False
    always_apply: frozenset[str] = frozenset()
    never_apply: frozenset[str] = frozenset()
    expected: bool = False
    phabricator: PhabricatorActions = PhabricatorActions()
    github: GitHubActions = GitHubActions()


class BugzillaConfig(_Table):
    """``[bugzilla]``: what a run may read there."""

    # Named scopes only: one that reaches private bugs has to be added here.
    scope: Literal["public_read", "public_read_with_attachments"] | None = None


class AgentConfig(BaseModel):
    """An agent's ``hackbot.toml``, without ``[deploy]``: what this API reads of it.

    The rest is for the runtime and the build, so it is ignored. A new setting only
    has to be added here, but the API that knows it has to be running in an
    environment before an agent there uses it.
    """

    actions: ActionsConfig
    bugzilla: BugzillaConfig = BugzillaConfig()


class AgentDefinition(BaseModel):
    """What an agent's deployment record says about it, besides its shape."""

    description: str
    input_schema: dict[str, Any]
    config: AgentConfig


def _spec_from_record(name: str, record: dict[str, Any]) -> AgentSpec:
    """The agent as its deployment record defines it."""
    definition = AgentDefinition.model_validate(record["definition"])
    jsonschema_rs.meta.validate(definition.input_schema)
    default_runner = next(
        r for r in record["shape"]["runner"] if r["name"] == DEFAULT_RUNNER
    )
    actions = definition.config.actions
    scope = definition.config.bugzilla.scope
    return AgentSpec(
        name=name,
        description=definition.description,
        job_name=f"hackbot-agent-{name}",
        input_schema=definition.input_schema,
        execution_timeout_seconds=default_runner["timeout_seconds"],
        bugzilla_scope=_BUGZILLA_SCOPES[scope] if scope else None,
        auto_apply_actions=actions.auto_apply,
        auto_apply_requires_consent=actions.requires_consent,
        always_apply_actions=actions.always_apply,
        never_apply_actions=actions.never_apply,
        expects_actions=actions.expected,
        submit_patches_for_review=actions.phabricator.ready_for_review,
        github_repository=actions.github.repository,
    )


async def get_agent(name: str) -> AgentSpec | None:
    """The agent called ``name``, or None if this environment can't run one.

    That includes an agent whose definition this API can't use, which is logged
    as an error.
    """
    record = await registry.record(name)
    if not record:
        return None
    try:
        return _spec_from_record(name, record)
    except Exception:
        log.exception("The deployed definition of agent %s is not usable", name)
        return None


async def all_agents() -> list[AgentSpec]:
    """Every agent this environment can run."""
    names = await registry.deployed_agents()
    specs = await asyncio.gather(*(get_agent(name) for name in names))
    return [spec for spec in specs if spec is not None]
