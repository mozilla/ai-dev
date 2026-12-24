"""Token verification and the claim shapes it refuses."""

import ast
import io
import pathlib
import threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import jwt
import pytest
from bugzilla_proxy import tokens
from bugzilla_proxy.config import Settings
from bugzilla_proxy.scope import (
    GRANT_KEYS,
    STRUCTURAL_RULES,
    TIERS,
    Anchor,
    Component,
)
from bugzilla_proxy.tokens import (
    CERTS_URL_TEMPLATE,
    IMPLEMENTED_FILTER_MODES,
    KNOWN_ENDPOINTS,
    METADATA_ENDPOINTS,
    SCOPE_KEYS,
    TOKEN_AUDIENCE,
    KeySourceUnavailable,
    TokenError,
    TokenVerifier,
    parse_scope,
)


def claims(scope: dict, **overrides) -> dict:
    base = {
        "sub": "run:abc",
        "jti": "t1",
        "agent": "frontend-triage",
        "requested_by": "someone@mozilla.com",
        "bugzilla": scope,
    }
    base.update(overrides)
    return base


PUBLIC_GRANT = {"tier": "full", "anchor": {}, "endpoints": ["bug"]}


class TestParseScope:
    def test_a_public_scope_parses(self):
        scope = parse_scope(claims({"grants": [PUBLIC_GRANT]}))
        assert scope.run_id == "abc"
        assert scope.agent == "frontend-triage"
        assert not scope.is_private
        assert not scope.confidential

    def test_sub_must_name_a_run(self):
        with pytest.raises(TokenError, match="run:"):
            parse_scope(claims({"grants": [PUBLIC_GRANT]}, sub="someone"))

    def test_jti_is_required(self):
        with pytest.raises(TokenError, match="jti"):
            parse_scope(claims({"grants": [PUBLIC_GRANT]}, jti=""))

    def test_grants_must_be_present(self):
        with pytest.raises(TokenError, match="grants"):
            parse_scope(claims({"grants": []}))

    def test_writes_are_refused(self):
        with pytest.raises(TokenError, match="reads only"):
            parse_scope(claims({"read_only": False, "grants": [PUBLIC_GRANT]}))

    @pytest.mark.parametrize(
        "name", ["read_only", "confidential", "attachments", "private_comment_search"]
    )
    @pytest.mark.parametrize("value", ["false", "true", 0, None])
    def test_a_flag_must_be_a_boolean(self, name, value):
        """The string "false" is truthy, so it would turn attachments on."""
        with pytest.raises(TokenError, match=f"'{name}' must be true or false"):
            parse_scope(claims({name: value, "grants": [PUBLIC_GRANT]}))

    def test_an_unimplemented_filter_mode_is_refused_rather_than_ignored(self):
        """Serving unfiltered content because we cannot filter is the bad outcome."""
        with pytest.raises(TokenError, match="not implemented"):
            parse_scope(claims({"filter_content": "llm", "grants": [PUBLIC_GRANT]}))

    def test_unknown_endpoint_patterns_are_refused(self):
        grant = {"tier": "full", "anchor": {}, "endpoints": ["*"]}
        with pytest.raises(TokenError, match="unknown endpoint"):
            parse_scope(claims({"grants": [grant]}))

    def test_a_grant_needs_at_least_one_endpoint(self):
        grant = {"tier": "full", "anchor": {}, "endpoints": []}
        with pytest.raises(TokenError, match="at least one endpoint"):
            parse_scope(claims({"grants": [grant]}))

    @pytest.mark.parametrize("endpoint", sorted(KNOWN_ENDPOINTS - {"bug"}))
    def test_a_metadata_grant_reads_nothing_but_bugs(self, endpoint):
        """The other endpoints would serve content the tier is meant to hide."""
        grant = {"tier": "metadata", "anchor": {}, "endpoints": ["bug", endpoint]}
        with pytest.raises(TokenError, match="metadata grant"):
            parse_scope(claims({"grants": [grant]}))

    def test_an_unknown_tier_is_refused(self):
        grant = {"tier": "everything", "anchor": {}, "endpoints": ["bug"]}
        with pytest.raises(TokenError, match="unknown tier"):
            parse_scope(claims({"grants": [grant]}))


class TestUnknownKeys:
    """A misspelt restriction is refused: ignored, it would widen access."""

    @pytest.mark.parametrize(
        ("scope", "typo", "valid"),
        [
            (
                {"grants": [{**PUBLIC_GRANT, "anchor": {"keyword": ["x"]}}]},
                "keyword",
                "keywords",
            ),
            ({"grants": [{**PUBLIC_GRANT, "field": ["id"]}]}, "field", "fields"),
            (
                {"grants": [PUBLIC_GRANT], "attachment": True},
                "attachment",
                "attachments",
            ),
        ],
        ids=["anchor", "grant", "scope"],
    )
    def test_it_names_the_typo_and_the_valid_keys(self, scope, typo, valid):
        with pytest.raises(TokenError) as refusal:
            parse_scope(claims(scope))
        found, _, allowed = str(refusal.value).partition(";")
        assert found.endswith(f": {typo}")
        assert valid in allowed


class TestPrivateGrantGuards:
    def private_grant(self, anchor: dict) -> dict:
        return {"tier": "full", "anchor": anchor, "endpoints": ["bug"]}

    def test_a_private_grant_needs_a_structural_rule(self):
        grant = self.private_grant(
            {"groups": ["core-security"], "whiteboard": ["[sec-triage]"]}
        )
        with pytest.raises(TokenError, match="structural rule"):
            parse_scope(claims({"confidential": True, "grants": [grant]}))

    def test_a_narrowing_rule_alone_is_not_enough(self):
        grant = self.private_grant(
            {"groups": ["core-security"], "keywords": ["sec-high"]}
        )
        with pytest.raises(TokenError, match="structural rule"):
            parse_scope(claims({"confidential": True, "grants": [grant]}))

    def test_a_structural_rule_satisfies_the_guard(self):
        grant = self.private_grant(
            {
                "groups": ["core-security"],
                "product": ["Core"],
                "keywords": ["sec-high"],
            }
        )
        scope = parse_scope(claims({"confidential": True, "grants": [grant]}))
        assert scope.is_private

    @pytest.mark.parametrize(
        ("written", "component"),
        [
            ("Core::DOM", Component("Core", "DOM")),
            ("Core::DOM: Core & HTML", Component("Core", "DOM: Core & HTML")),
            ("Graveyard::Gaia::System", Component("Graveyard", "Gaia::System")),
        ],
    )
    def test_a_component_is_read_with_its_product(self, written, component):
        anchor = {"component": [written]}
        scope = parse_scope(claims({"grants": [{**PUBLIC_GRANT, "anchor": anchor}]}))
        assert scope.grants[0].anchor.component == {component}

    @pytest.mark.parametrize("component", ["DOM", "Core:DOM", "::DOM", "Core::", "::"])
    def test_a_component_without_both_parts_is_refused(self, component):
        anchor = {"component": [component]}
        with pytest.raises(TokenError, match="malformed"):
            parse_scope(claims({"grants": [{**PUBLIC_GRANT, "anchor": anchor}]}))

    def test_static_bugs_counts_as_structural(self):
        grant = self.private_grant(
            {"groups": ["core-security"], "static_bugs": [1899123]}
        )
        scope = parse_scope(claims({"confidential": True, "grants": [grant]}))
        assert scope.is_private

    def test_a_private_grant_requires_a_confidential_run(self):
        grant = self.private_grant(
            {"groups": ["core-security"], "static_bugs": [1899123]}
        )
        with pytest.raises(TokenError, match="confidential"):
            parse_scope(claims({"confidential": False, "grants": [grant]}))


class TestVerifier:
    def test_a_well_formed_token_verifies(self, settings, mint, public_scope):
        scope = TokenVerifier(settings).verify(mint(public_scope))
        assert scope.agent == "frontend-triage"
        assert scope.requested_by == "someone@mozilla.com"

    def test_no_token_is_refused(self, settings):
        with pytest.raises(TokenError, match="no token"):
            TokenVerifier(settings).verify("")

    def test_a_token_signed_by_someone_else_is_refused(
        self, settings, public_scope, keypair
    ):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = other.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode()
        forged = jwt.encode(
            {
                "iss": settings.token_issuer,
                "aud": TOKEN_AUDIENCE,
                "sub": "run:abc",
                "jti": "t1",
                "iat": 1_700_000_000,
                "exp": 4_000_000_000,
                "bugzilla": public_scope,
            },
            pem,
            algorithm="RS256",
            headers={"kid": "abc123"},
        )
        with pytest.raises(TokenError, match="signature does not verify"):
            TokenVerifier(settings).verify(forged)

    def test_an_expired_token_is_refused(self, settings, mint, public_scope):
        expired = mint(public_scope, exp=1_700_000_001, iat=1_700_000_000)
        with pytest.raises(TokenError, match="expired"):
            TokenVerifier(settings).verify(expired)

    def test_a_token_for_another_audience_is_refused(
        self, settings, mint, public_scope
    ):
        wrong = mint(public_scope, aud="some-other-service")
        with pytest.raises(TokenError, match="different service"):
            TokenVerifier(settings).verify(wrong)

    def test_a_missing_claim_is_named(self, settings, mint, public_scope):
        token = mint(public_scope, sub=None)
        with pytest.raises(TokenError, match="'sub'"):
            TokenVerifier(settings).verify(token)

    def test_an_issuer_must_be_configured(self, settings):
        settings.token_issuer = None
        with pytest.raises(ValueError, match="token_issuer"):
            TokenVerifier(settings)


class TestServiceAccountVerification:
    """The deployed path, where no key material is configured on either side.

    Covers what replaces it: fetching the right account's certs, picking the
    key by id, and binding the issuer.
    """

    def test_a_token_signed_by_the_issuer_verifies(
        self, settings, mint, public_scope, served_certs
    ):
        scope = TokenVerifier(settings).verify(mint(public_scope))
        assert scope.agent == "frontend-triage"

    def test_the_keys_are_fetched_from_the_issuers_own_url(
        self, settings, mint, public_scope, served_certs
    ):
        """An issuer-specific URL is itself the binding to that issuer."""
        TokenVerifier(settings).verify(mint(public_scope))
        assert served_certs["calls"] == [
            "https://www.googleapis.com/service_accounts/v1/jwk/"
            "hackbot-api@example-project.iam.gserviceaccount.com"
        ]

    def test_keys_are_cached_across_requests(
        self, settings, mint, public_scope, served_certs
    ):
        verifier = TokenVerifier(settings)
        verifier.verify(mint(public_scope))
        verifier.verify(mint(public_scope))
        assert len(served_certs["calls"]) == 1

    def test_a_token_from_another_issuer_is_refused(
        self, settings, mint, public_scope, served_certs
    ):
        wrong = mint(public_scope, iss="someone-else@evil.iam.gserviceaccount.com")
        with pytest.raises(TokenError, match="does not trust"):
            TokenVerifier(settings).verify(wrong)

    def test_a_token_with_no_key_id_is_refused(
        self, settings, mint, public_scope, served_certs
    ):
        with pytest.raises(TokenError, match="not signed by a key we trust"):
            TokenVerifier(settings).verify(mint(public_scope, kid=None))

    def test_an_unknown_key_id_triggers_one_refetch(
        self, settings, mint, public_scope, served_certs, keypair, make_jwk
    ):
        """Google rotates keys, so a miss is worth one refetch before failing."""
        verifier = TokenVerifier(settings)
        verifier.verify(mint(public_scope))
        _private, public_pem = keypair
        served_certs["keys"] = [make_jwk(public_pem, "rotated")]

        scope = verifier.verify(mint(public_scope, kid="rotated"))
        assert scope.agent == "frontend-triage"
        assert len(served_certs["calls"]) == 2

    def test_a_request_during_the_refetch_waits_for_it(
        self,
        settings,
        mint,
        public_scope,
        served_certs,
        keypair,
        make_jwk,
        monkeypatch,
    ):
        """Refused instead, a valid token would fail just after a rotation."""
        verifier = TokenVerifier(settings)
        verifier.verify(mint(public_scope))
        _private, public_pem = keypair
        served_certs["keys"] = [make_jwk(public_pem, "rotated")]
        token = mint(public_scope, kid="rotated")

        started, finish = threading.Event(), threading.Event()
        fetch = jwt.PyJWKClient.fetch_data

        def slow_fetch(client):
            started.set()
            assert finish.wait(5)
            return fetch(client)

        monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", slow_fetch)
        with ThreadPoolExecutor() as pool:
            first = pool.submit(verifier.verify, token)
            assert started.wait(5)
            second = pool.submit(verifier.verify, token)
            # Long enough for the second to have been refused, were it not waiting.
            with pytest.raises(TimeoutError):
                second.result(timeout=0.2)
            finish.set()
            assert first.result(5) == second.result(5)
        assert len(served_certs["calls"]) == 2

    def test_a_key_id_that_is_still_unknown_after_refetch_is_refused(
        self, settings, mint, public_scope, served_certs
    ):
        with pytest.raises(TokenError, match="not signed by a key we trust"):
            TokenVerifier(settings).verify(mint(public_scope, kid="nope"))

    def test_a_fetch_failure_fails_closed(
        self, settings, mint, public_scope, served_certs
    ):
        """Unable to reach the issuer's keys means unable to trust anything.

        Reported as an outage rather than a bad token, so the caller retries.
        """
        served_certs["fail"] = True
        with pytest.raises(KeySourceUnavailable):
            TokenVerifier(settings).verify(mint(public_scope))

    @pytest.mark.parametrize(
        "answer",
        [ConnectionResetError("reset"), b"<html>", b"[]", b'{"keys": []}'],
        ids=["reset", "not-json", "not-an-object", "no-keys"],
    )
    def test_any_failure_to_get_usable_keys_is_an_outage(
        self, mint, public_scope, monkeypatch, answer
    ):
        """Runs PyJWT's own fetch, since it does not wrap all of these.

        So without the `settings` fixture, which replaces that fetch.
        """

        class Opener:
            def open(self, request, timeout):
                if isinstance(answer, Exception):
                    raise answer
                return io.BytesIO(answer)

        monkeypatch.setattr(urllib.request, "build_opener", lambda *_: Opener())
        settings = Settings(token_issuer="hackbot-api@example-project.iam")
        with pytest.raises(KeySourceUnavailable):
            TokenVerifier(settings).verify(mint(public_scope))

    def test_an_unknown_key_id_after_a_failed_refetch_is_an_outage(
        self, settings, mint, public_scope, served_certs
    ):
        """It may be a new key, so the caller retries. Known keys still work."""
        verifier = TokenVerifier(settings)
        verifier.verify(mint(public_scope))
        served_certs["fail"] = True
        for _ in range(2):
            with pytest.raises(KeySourceUnavailable):
                verifier.verify(mint(public_scope, kid="rotated"))
        assert len(served_certs["calls"]) == 2
        verifier.verify(mint(public_scope))

    def test_unknown_key_ids_cannot_force_a_refetch_per_request(
        self, settings, mint, public_scope, served_certs
    ):
        """Otherwise each made-up `kid` would cost a request to Google."""
        verifier = TokenVerifier(settings)
        verifier.verify(mint(public_scope))
        for kid in ("bogus-1", "bogus-2", "bogus-3"):
            with pytest.raises(TokenError, match="not signed by a key we trust"):
                verifier.verify(mint(public_scope, kid=kid))
        # The initial fetch, then one forced refetch for the first unknown id.
        assert len(served_certs["calls"]) == 2

    def test_a_forced_refetch_is_allowed_again_after_the_interval(
        self, settings, mint, public_scope, served_certs, monkeypatch
    ):
        clock = [1000.0]
        monkeypatch.setattr(tokens.time, "monotonic", lambda: clock[0])
        verifier = TokenVerifier(settings)
        with pytest.raises(TokenError):
            verifier.verify(mint(public_scope, kid="bogus-1"))
        calls = len(served_certs["calls"])
        clock[0] += tokens.MIN_FORCED_REFETCH_SECONDS + 1
        with pytest.raises(TokenError):
            verifier.verify(mint(public_scope, kid="bogus-2"))
        assert len(served_certs["calls"]) == calls + 1

    def test_garbage_is_refused_without_fetching_keys(self, settings, served_certs):
        with pytest.raises(TokenError, match="malformed"):
            TokenVerifier(settings).verify("not-a-token")
        assert served_certs["calls"] == []


class TestCrossServiceContract:
    """What hackbot-api mirrors has to match what this service accepts.

    The two packages cannot import each other, so drift would pass every unit
    test on both sides and then reject tokens in production.
    """

    def _hackbot_api_module(self) -> ast.Module:
        source = (
            pathlib.Path(__file__).resolve().parents[2]
            / "hackbot-api"
            / "app"
            / "bugzilla_proxy_token.py"
        )
        return ast.parse(source.read_text())

    def _hackbot_api_constant(self, name: str) -> Any:
        """Read a constant, a `Literal[...]` or a `frozenset({...})` by name."""
        # Not skipped when missing: a rename there would turn these checks off.
        for node in self._hackbot_api_module().body:
            if not isinstance(node, ast.Assign):
                continue
            if name not in [t.id for t in node.targets if isinstance(t, ast.Name)]:
                continue
            value = node.value
            if isinstance(value, ast.Subscript):
                value = value.slice
            elif isinstance(value, ast.Call):
                value = value.args[0]
            return ast.literal_eval(value)
        raise AssertionError(f"hackbot-api no longer defines {name}")

    def test_the_audience_matches_what_hackbot_api_mints(self):
        assert self._hackbot_api_constant("TOKEN_AUDIENCE") == TOKEN_AUDIENCE

    @pytest.mark.parametrize(
        ("name", "accepted"),
        [
            ("Endpoint", KNOWN_ENDPOINTS),
            ("Tier", TIERS),
            ("FilterMode", IMPLEMENTED_FILTER_MODES),
            ("STRUCTURAL_RULES", STRUCTURAL_RULES),
            ("METADATA_ENDPOINTS", METADATA_ENDPOINTS),
        ],
    )
    def test_the_scope_vocabulary_matches(self, name, accepted):
        mirrored = self._hackbot_api_constant(name)
        # `Literal` with one value holds a bare string.
        values = {mirrored} if isinstance(mirrored, str) else set(mirrored)
        assert values == set(accepted)

    @pytest.mark.parametrize(
        ("model", "accepted"),
        [
            ("BugzillaScope", SCOPE_KEYS - {"read_only"}),
            ("Grant", GRANT_KEYS),
            ("Anchor", {*Anchor.__dataclass_fields__, "groups"}),
        ],
    )
    def test_the_scope_keys_match(self, model, accepted):
        """A key only hackbot-api knows would get every one of its tokens refused."""
        [definition] = [
            node
            for node in self._hackbot_api_module().body
            if isinstance(node, ast.ClassDef) and node.name == model
        ]
        fields = {
            node.target.id
            for node in definition.body
            if isinstance(node, ast.AnnAssign)
        }
        assert fields == accepted

    def test_the_audience_is_not_a_google_endpoint(self):
        """Google would accept such a token as a credential for the signer."""
        host = TOKEN_AUDIENCE.split("://")[-1].split("/")[0].lower()
        assert host != "googleapis.com"
        assert not host.endswith(".googleapis.com")

    def test_the_certs_url_is_googles_over_https(self):
        """The URL is pinned, not merely defaulted.

        Any other host, or plain HTTP, hands the choice of trusted keys to
        whoever answers the request.
        """
        assert CERTS_URL_TEMPLATE.startswith("https://www.googleapis.com/")
        assert "{service_account}" in CERTS_URL_TEMPLATE

    def test_the_certs_url_is_scoped_to_one_account(self):
        """A shared endpoint would let any Google account's key verify."""
        rendered = CERTS_URL_TEMPLATE.format(service_account="someone@example.com")
        assert rendered.endswith("/someone@example.com")
