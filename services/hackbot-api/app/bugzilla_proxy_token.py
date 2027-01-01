"""Minting the per-run Bugzilla capability token.

Lets a run read Bugzilla through `bugzilla-proxy` without holding a BMO
credential. Built entirely from the agent's registered scope template: **a
caller never supplies a scope**.

Signing goes through IAM's `signJwt`, as this service's own identity, using a
Google-managed key. Nothing here holds or provisions key material, and the proxy
verifies against the certificates Google publishes for the same account, so the
two share one string (that account's email) and no keys are exchanged.
"""

import json
import logging
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app import gcs
from app.config import settings

log = logging.getLogger(__name__)

# IAM refuses to sign a JWT more than 12 hours out. Comfortably past the 8 hour
# default job timeout, but a hard ceiling on one token's reach.
MAX_TOKEN_LIFETIME_SECONDS = 12 * 60 * 60


# The `bugzilla-proxy` service verifies against the same literal.
TOKEN_AUDIENCE = "hackbot-bugzilla-proxy"


# Stands in for the run's bug in a template's `static_bugs` and `related_to`.
BUG_ID_PLACEHOLDER = "$bug_id"

# What `bugzilla-proxy` accepts in a scope. Mirrored here so a template asking
# for something else fails when this module is imported, rather than minting a
# token the proxy then rejects mid-run. The proxy remains the authority, and its
# tests read these definitions to check that the two sides match.
Endpoint = Literal[
    "bug",
    "bug/*/comment",
    "bug/*/history",
    "bug/*/attachment",
    "bug/attachment/*",
]
Tier = Literal["metadata", "full"]
FilterMode = Literal["off"]
# Anchor rules that can carry a private grant, because they say where it applies.
# The others match bugs in every product, so they may only narrow one of these.
STRUCTURAL_RULES = frozenset({"static_bugs", "related_to", "product", "component"})
# All a metadata grant may name: the others serve more than a bug's basic fields.
METADATA_ENDPOINTS = frozenset({"bug"})

_STRICT = ConfigDict(extra="forbid", frozen=True)


# `product::component`, the way Mozilla writes it. The product is required because
# component names like `General` are reused across products.
Component = Annotated[str, Field(pattern=r"^.+?::.+$")]


class Anchor(BaseModel):
    """Which bugs a grant covers, in the wire shape the proxy parses."""

    model_config = _STRICT

    static_bugs: tuple[int | Literal["$bug_id"], ...] = ()
    # These bugs, what they depend on, their see-alsos and their duplicates. The
    # link has to show on the other bug too, which a see-also's may not.
    related_to: tuple[int | Literal["$bug_id"], ...] = ()
    # A ceiling on security groups, not a filter. Empty means public only.
    groups: tuple[str, ...] = ()
    product: tuple[str, ...] = ()
    component: tuple[Component, ...] = ()
    status: tuple[str, ...] = ()
    resolution: tuple[str, ...] = ()
    created_after: str | None = None
    keywords: tuple[str, ...] = ()
    whiteboard: tuple[str, ...] = ()
    blocks: tuple[int, ...] = ()

    def substituted(self, bug_id: int | None) -> "Anchor":
        if BUG_ID_PLACEHOLDER not in (*self.static_bugs, *self.related_to):
            return self
        if bug_id is None:
            raise ValueError(
                "scope template references $bug_id but the run's inputs have none"
            )
        return self.model_copy(
            update={
                rule: tuple(
                    bug_id if entry == BUG_ID_PLACEHOLDER else entry
                    for entry in getattr(self, rule)
                )
                for rule in ("static_bugs", "related_to")
            }
        )


class Grant(BaseModel):
    """One tier of access over one set of bugs."""

    model_config = _STRICT

    tier: Tier
    anchor: Anchor = Anchor()
    fields: tuple[str, ...] = ()
    endpoints: tuple[Endpoint, ...] = Field(min_length=1)

    @property
    def is_private(self) -> bool:
        return bool(self.anchor.groups)

    @model_validator(mode="after")
    def _metadata_grants_only_read_bugs(self) -> "Grant":
        """Mirror the invariant the proxy enforces, so we cannot mint against it."""
        if self.tier == "metadata" and set(self.endpoints) - METADATA_ENDPOINTS:
            raise ValueError(
                "a metadata grant may only name the endpoint(s) "
                f"{', '.join(sorted(METADATA_ENDPOINTS))}"
            )
        return self

    @model_validator(mode="after")
    def _private_grants_have_a_structural_rule(self) -> "Grant":
        """Mirror the invariant the proxy enforces, so we cannot mint against it."""
        if self.is_private and not any(
            getattr(self.anchor, rule) for rule in STRUCTURAL_RULES
        ):
            raise ValueError(
                "a grant with security groups needs at least one structural rule "
                f"({', '.join(sorted(STRUCTURAL_RULES))}); the other rules may "
                "only narrow one"
            )
        return self


class BugzillaScope(BaseModel):
    """What one agent's runs may read, before per-run substitution.

    On the registry entry rather than in the inputs, which is what keeps the
    scope server-determined. Because the registry builds these at import,
    a malformed one stops the service starting instead of surfacing as a
    rejected token inside a run.
    """

    model_config = _STRICT

    grants: tuple[Grant, ...] = Field(min_length=1)
    attachments: bool = False
    # Lets a scope with a private grant search the text of comments and attachments.
    # A match can come from a private one, even on a public bug, so it is granted
    # on its own. Searching by a bug's own fields does not need it.
    private_comment_search: bool = False
    filter_content: FilterMode = "off"
    confidential: bool = False
    promotions_max: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _private_scopes_are_confidential(self) -> "BugzillaScope":
        """Mirror the invariant the proxy enforces, so we cannot mint against it."""
        if any(grant.is_private for grant in self.grants) and not self.confidential:
            raise ValueError(
                "a grant with security groups requires confidential=True, so the "
                "containment rules apply to the run"
            )
        return self

    def resolve(self, inputs: dict[str, Any]) -> dict[str, Any]:
        """Render the `bugzilla` claim for one run."""
        bug_id = inputs.get("bug_id")
        return {
            "read_only": True,
            "confidential": self.confidential,
            "attachments": self.attachments,
            "private_comment_search": self.private_comment_search,
            "filter_content": self.filter_content,
            "promotions_max": self.promotions_max,
            # `exclude_defaults` keeps the claim small, which matters because
            # the token travels in a header. The proxy treats an absent rule
            # and an empty one identically.
            "grants": [
                grant.model_copy(
                    update={"anchor": grant.anchor.substituted(bug_id)}
                ).model_dump(mode="json", exclude_defaults=True)
                for grant in self.grants
            ],
        }


@lru_cache(maxsize=1)
def _iam_client():
    """The IAM Credentials client, built once and reused.

    A function rather than a module-level import, so the dependency is only
    touched on the signing path and tests can stub it.
    """
    from google.cloud import iam_credentials_v1

    return iam_credentials_v1.IAMCredentialsClient()


def _sign(claims: dict[str, Any]) -> str:
    """Have IAM sign these claims as this service's own identity.

    Needs `iam.serviceAccounts.signJwt` on the account being signed as, granted
    by `roles/iam.serviceAccountTokenCreator`, which this service already holds
    on itself for the GCS signed-policy path.
    """
    response = _iam_client().sign_jwt(
        request={
            "name": f"projects/-/serviceAccounts/{claims['iss']}",
            "payload": json.dumps(claims, separators=(",", ":")),
        }
    )
    return response.signed_jwt


def token_lifetime(timeout_seconds: int) -> int:
    """How long a token must live to cover a run of ``timeout_seconds``.

    Raises when IAM could not sign one that long, in terms of the timeout,
    since IAM's own rejection would not mention it. Checked when the agent
    registry is built, so an agent that could never get a token stops the
    service starting instead of failing every run.
    """
    lifetime = timeout_seconds + settings.bugzilla_proxy_token_grace_seconds
    if lifetime > MAX_TOKEN_LIFETIME_SECONDS:
        raise ValueError(
            f"a run that may last {timeout_seconds}s needs a Bugzilla token for "
            f"{lifetime}s (its execution timeout plus bugzilla_proxy_token_grace_seconds), "
            f"but IAM will not sign one past {MAX_TOKEN_LIFETIME_SECONDS}s; "
            "shorten the agent's execution_timeout_seconds or drop its "
            "bugzilla_scope"
        )
    return lifetime


def mint(
    *,
    run_id: str,
    agent: str,
    scope: BugzillaScope,
    inputs: dict[str, Any],
    account_id: int | None,
    timeout_seconds: int,
) -> str:
    """Build and sign this run's token.

    ``timeout_seconds`` is the run's own execution timeout, which agents may
    set individually, so the token lasts as long as this run can.
    """
    lifetime = token_lifetime(timeout_seconds)

    now = datetime.now(timezone.utc)
    # Must outlive the job: a run that loses Bugzilla access partway through
    # fails for a reason that looks nothing like the cause.
    expires = now + timedelta(seconds=lifetime)

    claims = {
        # The proxy checks this, and it names whose certificates verify it.
        "iss": gcs.signing_account(),
        "aud": TOKEN_AUDIENCE,
        "sub": f"run:{run_id}",
        "jti": uuid4().hex,
        "iat": int(now.timestamp()),
        "exp": int(expires.timestamp()),
        "agent": agent,
        "account_id": account_id,
        # Never name this claim `scope`: Google's OAuth exchange requires one, and
        # its absence helps keep this token from being a Google credential.
        "bugzilla": scope.resolve(inputs),
    }

    return _sign(claims)


def broker_env_for(
    *,
    run_id: str,
    agent: str,
    scope: BugzillaScope | None,
    inputs: dict[str, Any],
    account_id: int | None,
    timeout_seconds: int,
) -> dict[str, str]:
    """The broker container's per-run environment, or empty.

    The only thing the API sets on `broker`; `jobs.trigger_execution` refuses
    anything outside its allowlist.

    Without a proxy URL the broker keeps its own credential, which is the
    rollback path for public scopes. A confidential scope refuses instead:
    falling back would run it without the proxy, and so without the scope
    and containment it was declared with.
    """
    if scope is None:
        return {}
    if not settings.bugzilla_proxy_url:
        if scope.confidential:
            raise RuntimeError(
                f"agent {agent!r} has a confidential Bugzilla scope, but "
                "bugzilla_proxy_url is not set, so its runs cannot start"
            )
        return {}
    token = mint(
        run_id=run_id,
        agent=agent,
        scope=scope,
        inputs=inputs,
        account_id=account_id,
        timeout_seconds=timeout_seconds,
    )
    return {
        "BUGZILLA_PROXY_URL": settings.bugzilla_proxy_url,
        "BUGZILLA_PROXY_TOKEN": token,
    }


# Convenience for registry entries: the shape phase 0 issues, where the proxy's
# upstream credential can see no more than the agents' own key could.
PUBLIC_READ_SCOPE = BugzillaScope(
    grants=(Grant(tier="full", endpoints=("bug", "bug/*/comment", "bug/*/history")),)
)

PUBLIC_READ_WITH_ATTACHMENTS = BugzillaScope(
    grants=(
        Grant(
            tier="full",
            endpoints=(
                "bug",
                "bug/*/comment",
                "bug/*/history",
                "bug/*/attachment",
                "bug/attachment/*",
            ),
        ),
    ),
    attachments=True,
)

__all__ = [
    "Anchor",
    "BugzillaScope",
    "Grant",
    "PUBLIC_READ_SCOPE",
    "PUBLIC_READ_WITH_ATTACHMENTS",
    "broker_env_for",
    "mint",
    "token_lifetime",
]
