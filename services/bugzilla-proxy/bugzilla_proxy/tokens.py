"""Verifying the per-run capability token and turning it into a Scope.

hackbot-api signs each token with its own service account's Google-managed key.
We verify against the JWKS Google publishes for that account, so no key
material is generated, exchanged or rotated on either side.

Everything a request may do comes from the token, so this module fails closed:
an unknown endpoint pattern, an unimplemented content filter or a private grant
without a structural anchor is an error, not a warning.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Mapping
from typing import Any, Protocol

import jwt

from bugzilla_proxy.config import Settings
from bugzilla_proxy.scope import (
    STRUCTURAL_RULES,
    TIER_METADATA,
    TIERS,
    Grant,
    Scope,
    reject_unknown_keys,
)

log = logging.getLogger(__name__)

# A grant may name a subset of these but may not invent a pattern, so a typo
# cannot quietly widen access and a bare wildcard cannot be smuggled in.
KNOWN_ENDPOINTS = frozenset(
    {
        "bug",
        "bug/*/comment",
        "bug/*/history",
        "bug/*/attachment",
        "bug/attachment/*",
    }
)

# All a metadata grant may name: the others serve comments, attachments and past
# field values, which that tier exists to keep out.
METADATA_ENDPOINTS = frozenset({"bug"})

# `remove` and `llm` land with private access. Until then a token asking for
# one is rejected rather than served unfiltered.
IMPLEMENTED_FILTER_MODES = frozenset({"off"})

# What the `bugzilla` claim may hold, besides its grants' own keys.
SCOPE_KEYS = frozenset(
    {
        "read_only",
        "confidential",
        "attachments",
        "private_comment_search",
        "filter_content",
        "promotions_max",
        "grants",
    }
)

# Must match `bugzilla_proxy_token.TOKEN_AUDIENCE` in hackbot-api, which mints against the
# same literal. A constant rather than a setting on both sides: see
# docs/hackbot/platform/bugzilla-proxy-design.md, "Why this is not a Google credential".
TOKEN_AUDIENCE = "hackbot-bugzilla-proxy"

# Google's JWKS for one service account, and the root of trust for every token.
# A constant for a sharper reason than the audience: point it elsewhere and
# whoever answers decides which signatures we accept, which is an
# authentication bypass rather than a degradation.
CERTS_URL_TEMPLATE = (
    "https://www.googleapis.com/service_accounts/v1/jwk/{service_account}"
)


# The least time between refetches forced by an unknown key id. Without it,
# every token carrying a made-up `kid` costs a request to Google. Google
# publishes a key before signing with it, so the refetch an unknown id does
# trigger also picks up any genuinely new key.
MIN_FORCED_REFETCH_SECONDS = 30.0


class TokenError(Exception):
    """A token that cannot be trusted, or asks for something unsupported.

    The message is returned to the caller, so it may describe the token but
    never anything learned from Bugzilla.
    """


class KeySourceUnavailable(TokenError):
    """The issuer's signing keys could not be fetched.

    Still a refusal, since nothing can be trusted without them, but an outage
    rather than a bad token, so the caller is told to retry.
    """

    def __init__(self) -> None:
        super().__init__("the issuer's signing keys are unavailable, retry shortly")


def _require_mapping(value: Any, what: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise TokenError(f"{what} must be an object")
    return value


def _flag(claim: Mapping[str, Any], name: str, *, default: bool) -> bool:
    value = claim.get(name, default)
    if not isinstance(value, bool):
        # The string "false" is truthy, so reading it as a flag would turn it on.
        raise TokenError(f"{name!r} must be true or false, not {value!r}")
    return value


def _validate_grant(grant: Grant, *, confidential: bool) -> None:
    if grant.tier not in TIERS:
        raise TokenError(f"unknown tier {grant.tier!r}")
    if not grant.endpoints:
        raise TokenError("a grant must name at least one endpoint")
    unknown = set(grant.endpoints) - KNOWN_ENDPOINTS
    if unknown:
        raise TokenError(f"unknown endpoint pattern(s): {sorted(unknown)}")
    if grant.tier == TIER_METADATA and set(grant.endpoints) - METADATA_ENDPOINTS:
        raise TokenError(
            "a metadata grant may only name the endpoint(s) "
            f"{', '.join(sorted(METADATA_ENDPOINTS))}"
        )
    if not grant.is_private:
        return
    if not grant.anchor.has_structural_rule():
        raise TokenError(
            "a grant with security groups needs at least one structural rule "
            f"({', '.join(sorted(STRUCTURAL_RULES))}); the other rules may only "
            "narrow one"
        )
    if not confidential:
        raise TokenError(
            "a grant with security groups requires the run to be marked "
            "confidential, so the containment rules apply downstream"
        )


def parse_scope(claims: Mapping[str, Any]) -> Scope:
    """Turn verified JWT claims into a :class:`Scope`, or reject them."""
    claim = _require_mapping(claims.get("bugzilla"), "the 'bugzilla' claim")
    try:
        reject_unknown_keys(claim, SCOPE_KEYS, "the scope")
    except ValueError as exc:
        raise TokenError(str(exc)) from exc

    subject = str(claims.get("sub") or "")
    if not subject.startswith("run:"):
        raise TokenError("'sub' must be of the form 'run:<run_id>'")
    run_id = subject.removeprefix("run:")
    if not run_id:
        raise TokenError("'sub' carries no run id")

    jti = str(claims.get("jti") or "")
    if not jti:
        raise TokenError("'jti' is required, it keys the decision cache")

    if not _flag(claim, "read_only", default=True):
        raise TokenError("this proxy serves reads only; 'read_only' must be true")

    filter_content = str(claim.get("filter_content", "off"))
    if filter_content not in IMPLEMENTED_FILTER_MODES:
        raise TokenError(
            f"content filtering mode {filter_content!r} is not implemented yet"
        )

    confidential = _flag(claim, "confidential", default=False)

    raw_grants = claim.get("grants") or []
    if not isinstance(raw_grants, list) or not raw_grants:
        raise TokenError("'grants' must be a non-empty list")

    grants = []
    for raw in raw_grants:
        raw_grant = _require_mapping(raw, "each grant")
        try:
            grant = Grant.from_claim(raw_grant)
        except (TypeError, ValueError) as exc:
            raise TokenError(f"a grant is malformed: {exc}") from exc
        _validate_grant(grant, confidential=confidential)
        grants.append(grant)

    scope = Scope(
        run_id=run_id,
        agent=str(claims.get("agent") or ""),
        jti=jti,
        account_id=claims.get("account_id") or None,
        read_only=True,
        confidential=confidential,
        attachments=_flag(claim, "attachments", default=False),
        private_comment_search=_flag(claim, "private_comment_search", default=False),
        filter_content=filter_content,
        promotions_max=int(claim.get("promotions_max", 0) or 0),
        grants=tuple(grants),
    )

    # Already covered per-grant above; restated so the invariant is findable.
    if scope.is_private and not scope.confidential:
        raise TokenError("a private scope requires a confidential run")

    return scope


class Verifier(Protocol):
    """Turns what a caller presented into its scope, or raises TokenError."""

    def verify(self, token: str) -> Scope: ...


class TokenVerifier:
    """Verifies a token's signature and claims, then parses it into a Scope.

    Keys come from :class:`jwt.PyJWKClient` pointed at the issuer's
    JWKS, which handles the fetch, the TTL cache, and refetching once when a
    token arrives with a key id we have not seen (Google rotates on its own
    schedule). Because the URL is issuer-specific, using it *is* the issuer
    binding: another account's token has no candidate key at all.
    """

    def __init__(self, settings: Settings) -> None:
        if not settings.token_issuer:
            raise ValueError(
                "configure token_issuer, the email of the service account that "
                "signs tokens"
            )
        self._issuer = settings.token_issuer
        self._refetch_lock = threading.Lock()
        self._last_forced_refetch = float("-inf")
        self._refetch_failed = False
        self._jwks = jwt.PyJWKClient(
            CERTS_URL_TEMPLATE.format(service_account=self._issuer),
            lifespan=settings.jwt_public_key_ttl_seconds,
        )

    def _cached_key(self, kid: str, *, refresh: bool) -> Any | None:
        try:
            keys = self._jwks.get_signing_keys(refresh=refresh)
        except (jwt.PyJWTError, OSError, ValueError) as exc:
            # Unreachable, or an answer without usable keys: PyJWT wraps some
            # of these and lets the rest through as they are.
            log.warning("Could not get the issuer's signing keys: %s", exc)
            raise KeySourceUnavailable from exc
        for key in keys:
            if key.key_id == kid:
                return key.key
        return None

    def _refetched_key(self, kid: str) -> Any | None:
        """Look up a key id we do not have, refetching the keys if it is time to.

        The lock is held while fetching, so a request that arrives meanwhile
        waits and then finds the new key, rather than being refused because
        the fetch was not its own. Only requests with an unknown key id wait.
        """
        with self._refetch_lock:
            key = self._cached_key(kid, refresh=False)
            if key is not None:
                return key
            now = time.monotonic()
            if now - self._last_forced_refetch < MIN_FORCED_REFETCH_SECONDS:
                if self._refetch_failed:
                    # The key may be new, and we could not look.
                    raise KeySourceUnavailable
                return None
            self._last_forced_refetch = now
            self._refetch_failed = True
            key = self._cached_key(kid, refresh=True)
            self._refetch_failed = False
            return key

    def _key_for(self, token: str) -> Any:
        try:
            kid = jwt.get_unverified_header(token).get("kid")
        except jwt.PyJWTError as exc:
            log.warning("Rejected token: %s", exc)
            raise TokenError("token is malformed, not a signed JWT") from exc
        if not kid:
            raise TokenError("token is not signed by a key we trust")
        key = self._cached_key(kid, refresh=False)
        if key is None:
            key = self._refetched_key(kid)
        if key is None:
            log.warning("No signing key with id %r", kid)
            raise TokenError("token is not signed by a key we trust")
        return key

    def verify(self, token: str) -> Scope:
        if not token:
            raise TokenError(
                "no token presented; send the run's token in the "
                "X-Bugzilla-API-Key header"
            )

        key = self._key_for(token)

        try:
            claims = jwt.decode(
                token,
                key=key,
                algorithms=["RS256"],
                audience=TOKEN_AUDIENCE,
                issuer=self._issuer,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            )
        except jwt.PyJWTError as exc:
            log.warning("Rejected token: %s", exc)
            raise TokenError(_reason(exc)) from exc
        return parse_scope(claims)


def _reason(exc: jwt.PyJWTError) -> str:
    """Why a token failed, in terms the caller can act on.

    Each reason is about the token alone. None helps forge one: the signature
    still has to verify against a key only hackbot-api's account holds.
    """
    if isinstance(exc, jwt.ExpiredSignatureError):
        return (
            "token has expired; tokens last for one run, so start a new run "
            "for a fresh one"
        )
    if isinstance(exc, (jwt.ImmatureSignatureError, jwt.InvalidIssuedAtError)):
        return "token is not valid yet; check the issuing host's clock"
    if isinstance(exc, jwt.InvalidAudienceError):
        return "token was minted for a different service"
    if isinstance(exc, jwt.InvalidIssuerError):
        return "token was issued by an account this proxy does not trust"
    if isinstance(exc, jwt.MissingRequiredClaimError):
        return f"token is missing the required '{exc.claim}' claim"
    if isinstance(exc, jwt.InvalidSignatureError):
        return "token signature does not verify"
    if isinstance(exc, jwt.DecodeError):
        return "token is malformed, not a signed JWT"
    return "token is not valid"
