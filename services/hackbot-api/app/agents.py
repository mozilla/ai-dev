"""The agents Hackbot can run, and what the platform does for each.

An agent describes itself. Its ``hackbot.toml``, the description in its
``pyproject.toml`` and the JSON Schema of its ``AgentInputs`` make up its
*definition*, which its release writes to its deployment record. So a new agent
needs nothing here.

``AGENT_REGISTRY`` is only for the migration, and goes away after it. It holds the
agents registered by hand, and is the fallback for an agent whose record has no
definition yet. To migrate one, give it an ``[actions]`` table and release it: each
environment switches to the definition with that release. Once all of them have,
remove its entry and its input schema.
"""

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any, Literal
from uuid import UUID

from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app import registry
from app.bugzilla_proxy_token import (
    PUBLIC_READ_SCOPE,
    PUBLIC_READ_WITH_ATTACHMENTS,
    BugzillaScope,
    token_lifetime,
)
from app.config import settings
from app.schemas import (
    AgentInputs,
    AutowebcompatDiagnosisInputs,
    AutowebcompatEtpInputs,
    AutowebcompatInterventionInputs,
    AutowebcompatReproInputs,
    BugFixInputs,
    BuildRepairInputs,
    DatasetEvalInputs,
    FrontendTriageInputs,
    GeckoTriageInputs,
    PerfFixScoutInputs,
    PerfTriageInputs,
    TestPlanGeneratorInputs,
    TestRepairFixInputs,
    TestRepairInputs,
    UpliftInputs,
)

log = logging.getLogger(__name__)

# Shared run fields are not forwarded to the agent environment.
_PLATFORM_FIELDS = frozenset(AgentInputs.model_fields)


@dataclass(frozen=True)
class AgentSpec:
    name: str
    description: str
    job_name: str
    input_schema: type[BaseModel]
    # Optional override for the rare agent whose env vars don't map 1:1 from
    # its input schema. Defaults to ``model_to_env`` (field -> UPPER_SNAKE env).
    build_env: Callable[[BaseModel], dict[str, str]] | None = None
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
    # How long an execution may run; the API-wide default when unset.
    execution_timeout_seconds: int | None = None
    # The one GitHub repository ("owner/repo") this agent's `github.submit_patch`
    # actions may open pull requests on; unset, they are refused. It is set here,
    # not taken from the run, because the run's artifact is agent-written. It must
    # be the repository of the agent's `[source].repo_url`, since its commit is
    # built on that checkout.
    github_repository: str | None = None

    def __post_init__(self) -> None:
        # A run's Bugzilla token must outlive it, and IAM caps how long a token
        # can live, so an agent with a scope and too long a timeout could never
        # be served. Refused here, when the registry is built, rather than as a
        # failed start on every run.
        if self.bugzilla_scope is not None:
            token_lifetime(
                self.execution_timeout_seconds or settings.job_execution_timeout_seconds
            )


DEFAULT_RUNNER = "default"


def runner_job_name(agent: AgentSpec, runner: str) -> str:
    """The Cloud Run Job of one of the agent's runners, without the suffix.

    ``default`` is the agent's own Job; any other runner's adds ``--<runner>``,
    as Terraform names it.
    """
    return agent.job_name if runner == DEFAULT_RUNNER else f"{agent.job_name}--{runner}"


def model_to_env(inputs: BaseModel) -> dict[str, str]:
    """Serialise validated inputs into Cloud Run Job env overrides.

    Each schema field maps to an upper-cased env var (``bug_id`` -> ``BUG_ID``);
    ``None`` fields are skipped, and the agent reads them back via
    ``pydantic_settings.BaseSettings`` (which upper-cases field names by
    default). Lists/dicts are JSON-encoded. Deploy-time constants (e.g. the
    broker loopback URL) are NOT inputs — they belong in the Job's static env
    config, not here. Shared run fields are skipped.
    """
    env: dict[str, str] = {}
    for name, value in inputs.model_dump(mode="json").items():
        if value is None or name in _PLATFORM_FIELDS:
            continue
        if isinstance(value, str):
            env[name.upper()] = value
        elif isinstance(value, (list, dict)):
            env[name.upper()] = json.dumps(value)
        else:
            env[name.upper()] = str(value)
    return env


# TODO: Drop this once every agent has a definition in its deployment record. It is
# only the fallback for those that don't yet (see the top of this file), so don't
# add agents here. Remove each entry, and its inputs in schemas.py, as its agent
# migrates.
AGENT_REGISTRY: dict[str, AgentSpec] = {
    "bug-fix": AgentSpec(
        name="bug-fix",
        description="Investigate a Bugzilla bug and produce a candidate fix patch against the Firefox source tree.",
        job_name="hackbot-agent-bug-fix",
        input_schema=BugFixInputs,
        bugzilla_scope=PUBLIC_READ_WITH_ATTACHMENTS,
        auto_apply_actions=True,
        expects_actions=True,
    ),
    "autowebcompat-repro": AgentSpec(
        name="autowebcompat-repro",
        description=(
            "Reproduce a Firefox web-compatibility issue in headless Firefox "
            "(from inline report text or a Bugzilla bug id) and return findings."
        ),
        job_name="hackbot-agent-autowebcompat-repro",
        input_schema=AutowebcompatReproInputs,
    ),
    "autowebcompat-diagnosis": AgentSpec(
        name="autowebcompat-diagnosis",
        description=(
            "Diagnose the root cause of a Firefox web-compatibility "
            "issue by comparing Firefox and Chrome, and "
            "produce a reduced HTML testcase."
        ),
        job_name="hackbot-agent-autowebcompat-diagnosis",
        input_schema=AutowebcompatDiagnosisInputs,
    ),
    "autowebcompat-etp": AgentSpec(
        name="autowebcompat-etp",
        description=(
            "Investigate a site breakage report caused by Firefox's Enhanced "
            "Tracking Protection and propose a fix."
        ),
        job_name="hackbot-agent-autowebcompat-etp",
        input_schema=AutowebcompatEtpInputs,
    ),
    "build-repair": AgentSpec(
        name="build-repair",
        description="Analyze a Firefox build failure at a specific commit and produce a candidate fix patch.",
        job_name="hackbot-agent-build-repair",
        input_schema=BuildRepairInputs,
        auto_apply_actions=False,
        always_apply_actions=frozenset({"email.send"}),
    ),
    "frontend-triage": AgentSpec(
        name="frontend-triage",
        description=(
            "Triage a user-facing Firefox bug (read-only): desktop frontend, "
            "Firefox for Android, the Windows installer, or the application "
            "updater. Produce a root-cause analysis and proposed fix plan."
        ),
        job_name="hackbot-agent-frontend-triage",
        input_schema=FrontendTriageInputs,
        # Triage results reach a real bug unattended, so only the ones the agent
        # marked `auto_apply` qualify. Everything else stays for manual apply.
        auto_apply_actions=True,
        auto_apply_requires_consent=True,
        # Except the Slack notification: for a held run it is the only signal that
        # an analysis is waiting, so holding it with the comment hides the run.
        always_apply_actions=frozenset({"slack.post_message"}),
    ),
    "gecko-triage": AgentSpec(
        name="gecko-triage",
        description=(
            "Triage a Gecko bug. Each team can add its own rules. With no "
            "team, the run uses the shared rules for the bug's component. Inventory "
            "what the report contains and read its "
            "profiles and logs. Ask the reporter for what is missing, or set severity "
            "and priority. Come back when the bug changes."
        ),
        job_name="hackbot-agent-gecko-triage",
        input_schema=GeckoTriageInputs,
        # Human-gated while the agent is checked by hand: every run waits in the UI.
        # Set `auto_apply_actions=True` to let vouched runs (`findings.auto_apply`)
        # reach the bug with nobody in between.
        auto_apply_actions=False,
        auto_apply_requires_consent=True,
    ),
    "perf-fix-scout": AgentSpec(
        name="perf-fix-scout",
        description=(
            "Decide whether a Bugzilla bug is simple enough to solve unattended, "
            "and if so post the analysis on the bug and start the bug-fix agent "
            "on it."
        ),
        job_name="hackbot-agent-perf-fix-scout",
        input_schema=PerfFixScoutInputs,
        # A run records its comment and the bug-fix hand-off only when it judged
        # the bug simple enough, and vouches for exactly those runs with
        # `findings.auto_apply`.
        auto_apply_actions=True,
        auto_apply_requires_consent=True,
        # The timeout the agent's hackbot.toml declares. Unset, a run started
        # through the API gets the API-wide default instead, hours longer than
        # a verdict should ever take.
        execution_timeout_seconds=30 * 60,
    ),
    "perf-triage": AgentSpec(
        name="perf-triage",
        description=(
            "Rate a Firefox performance bug with the Performance Impact "
            "Calculator, analysing a linked profile, and set Performance Impact."
        ),
        job_name="hackbot-agent-perf-triage",
        input_schema=PerfTriageInputs,
        # Writes cf_performance_impact unattended, but only for runs whose rating
        # held under every value of the inputs the bug left open (findings.auto_apply).
        auto_apply_actions=True,
        auto_apply_requires_consent=True,
        # The #perf-triage notice is how anyone learns a run was held or failed.
        always_apply_actions=frozenset({"slack.post_message"}),
    ),
    "test-repair": AgentSpec(
        name="test-repair",
        description=(
            "Analyze a Firefox CI test failure: classify it as a regression or an "
            "intermittent, blame the culprit commit, and propose a fix patch for "
            "regressions."
        ),
        job_name="hackbot-agent-test-repair",
        input_schema=TestRepairInputs,
        auto_apply_actions=False,
        always_apply_actions=frozenset(
            {"email.send", "slack.post_message", "agents.start_run"}
        ),
    ),
    "test-repair-fix": AgentSpec(
        name="test-repair-fix",
        description=(
            "Propose a patch for the regression a test-repair run blamed, for the "
            "culprit's author to squash into their patch and reland."
        ),
        job_name="hackbot-agent-test-repair-fix",
        input_schema=TestRepairFixInputs,
        auto_apply_actions=False,
        always_apply_actions=frozenset({"email.send"}),
    ),
    "test-plan-generator": AgentSpec(
        name="test-plan-generator",
        description=(
            "Generate Firefox QA test cases from feature details (up to 20 test cases), "
            "run them in Firefox through DevTools MCP, and report pass/fail/unsuitable results."
        ),
        job_name="hackbot-agent-test-plan-generator",
        input_schema=TestPlanGeneratorInputs,
    ),
    "uplift-resolve": AgentSpec(
        name="uplift-resolve",
        description=(
            "Resolve the merge conflicts from cherry-picking patches (git commits "
            "and/or Phabricator revisions) onto a stable uplift branch, and return "
            "the resolved patch with a confidence level for human review."
        ),
        job_name="hackbot-agent-uplift-resolve",
        input_schema=UpliftInputs,
    ),
    "autowebcompat-intervention": AgentSpec(
        name="autowebcompat-intervention",
        description=(
            "Write a Firefox webcompat intervention for a broken-site bug: "
            "confirm the breakage reproduces, write the intervention and a "
            "test, verify that it fixes the site, and submit a patch. Also "
            "follows up on review comments on revisions it filed."
        ),
        job_name="hackbot-agent-autowebcompat-intervention",
        input_schema=AutowebcompatInterventionInputs,
        auto_apply_actions=True,
        submit_patches_for_review=True,
    ),
    "dataset-eval": AgentSpec(
        name="dataset-eval",
        description=(
            "Run an agent over an eval dataset, grade every example, and log the "
            "evaluation to Weave."
        ),
        job_name="hackbot-agent-dataset-eval",
        input_schema=DatasetEvalInputs,
        execution_timeout_seconds=48 * 60 * 60,
    ),
}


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


@lru_cache(maxsize=128)
def _inputs_model(schema_json: str) -> type[AgentInputs]:
    """A model that validates inputs against an agent's own JSON Schema.

    Cached by the schema, as JSON, so an agent's model is built once per version.
    """
    schema = json.loads(schema_json)
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(
        schema, format_checker=Draft202012Validator.FORMAT_CHECKER
    )
    properties = schema.get("properties", {})

    class DeclaredInputs(AgentInputs):
        model_config = ConfigDict(extra="allow")

        @model_validator(mode="before")
        @classmethod
        def _check_declared(cls, payload: dict[str, Any]) -> dict[str, Any]:
            # As with a handwritten schema: null means unset, and an input the
            # agent doesn't declare is dropped, so it never reaches its environment.
            given = {k: v for k, v in payload.items() if v is not None}
            declared = {k: v for k, v in given.items() if k in properties}
            errors = sorted(validator.iter_errors(declared), key=lambda e: e.json_path)
            if errors:
                raise ValueError(
                    "; ".join(f"{e.json_path}: {e.message}" for e in errors)
                )
            if "parent_run_id" in declared:
                declared["parent_run_id"] = UUID(declared["parent_run_id"])
            return declared | {k: v for k, v in given.items() if k in _PLATFORM_FIELDS}

        @classmethod
        def model_json_schema(cls, *args: Any, **kwargs: Any) -> dict[str, Any]:
            shared = AgentInputs.model_json_schema(*args, **kwargs)
            return {**schema, "properties": {**shared["properties"], **properties}}

    return DeclaredInputs


def _spec_from_record(name: str, record: dict[str, Any]) -> AgentSpec:
    """The agent as its deployment record defines it."""
    definition = AgentDefinition.model_validate(record["definition"])
    default_runner = next(
        r for r in record["shape"]["runner"] if r["name"] == DEFAULT_RUNNER
    )
    actions = definition.config.actions
    scope = definition.config.bugzilla.scope
    return AgentSpec(
        name=name,
        description=definition.description,
        job_name=f"hackbot-agent-{name}",
        input_schema=_inputs_model(json.dumps(definition.input_schema, sort_keys=True)),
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
    as an error. It doesn't fall back to ``AGENT_REGISTRY``, whose entry may be out
    of date and apply actions that the definition holds.
    """
    record = await registry.record(name)
    if not record or "definition" not in record:
        # TODO: Return None once AGENT_REGISTRY is dropped.
        return AGENT_REGISTRY.get(name)
    try:
        return _spec_from_record(name, record)
    except Exception:
        log.exception("The deployed definition of agent %s is not usable", name)
        return None


async def all_agents() -> list[AgentSpec]:
    """Every agent this environment can run."""
    names = {*AGENT_REGISTRY, *await registry.deployed_agents()}
    specs = await asyncio.gather(*(get_agent(name) for name in sorted(names)))
    return [spec for spec in specs if spec is not None]
