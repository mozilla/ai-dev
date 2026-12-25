"""The local entry point: what it opens, and that it stays local."""

import json

import pytest
from bugzilla_proxy.config import Settings
from bugzilla_proxy.dev import DevSettings, create_dev_app
from bugzilla_proxy.scope import Scope
from bugzilla_proxy.tokens import TokenError


@pytest.fixture
def scope_for(monkeypatch):
    """The scope the local proxy serves for these variables."""
    for name in ("BUG_ID", "BUGZILLA_GROUPS", "BUGZILLA_SCOPE", "K_SERVICE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BUGZILLA_API_KEY", "k" * 40)

    def build(**env: str) -> Scope:
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        app = create_dev_app(DevSettings(), Settings())
        return app.state.verifier.verify("anything")

    return build


def bug(bug_id: int, *groups: str) -> dict:
    return {"id": bug_id, "groups": list(groups), "product": "Core"}


def test_only_public_bugs_by_default(scope_for):
    """Whatever the developer's own key can see."""
    scope = scope_for(BUG_ID="1", BUGZILLA_GROUPS="", BUGZILLA_SCOPE="")
    assert scope.grant_for(bug(2))
    assert not scope.grant_for(bug(1, "core-security"))
    assert scope.attachments


def test_groups_open_only_the_runs_own_bug(scope_for):
    scope = scope_for(BUG_ID="1", BUGZILLA_GROUPS="core-security, dom-core-security")
    assert scope.grant_for(bug(1, "core-security"))
    assert not scope.grant_for(bug(1, "core-security", "partner-nda"))
    assert not scope.grant_for(bug(2, "core-security"))
    assert scope.grant_for(bug(2))


def test_a_whole_scope_replaces_the_default(scope_for):
    anchor = {"groups": ["core-security"], "component": ["Core::DOM"]}
    grant = {"tier": "full", "anchor": anchor, "endpoints": ["bug"]}
    scope = scope_for(BUGZILLA_SCOPE=json.dumps({"grants": [grant]}))
    assert scope.grant_for({**bug(5, "core-security"), "component": "DOM"})
    assert not scope.grant_for({**bug(5), "component": "Layout"})


@pytest.mark.parametrize(
    ("env", "error"),
    [
        ({"BUGZILLA_GROUPS": "core-security"}, "BUG_ID"),
        ({"BUGZILLA_GROUPS": "x", "BUGZILLA_SCOPE": "{}"}, "not both"),
        ({"BUGZILLA_SCOPE": "{}"}, "grants"),
        ({"BUGZILLA_SCOPE": "nonsense"}, "Expecting value"),
    ],
)
def test_a_scope_that_makes_no_sense_stops_the_start(scope_for, env, error):
    with pytest.raises((ValueError, TokenError), match=error):
        scope_for(**env)


def test_the_developers_key_reads_only_for_private_scopes(monkeypatch):
    monkeypatch.setenv("BUGZILLA_API_KEY", "k" * 40)
    backends = create_dev_app(DevSettings(), Settings()).state.backends
    header = "X-Bugzilla-API-Key"
    assert backends["privileged"].upstream._client.headers[header] == "k" * 40
    assert header not in backends["unprivileged"].upstream._client.headers


def test_it_refuses_to_run_on_cloud_run(scope_for):
    with pytest.raises(RuntimeError, match="not deployed"):
        scope_for(K_SERVICE="bugzilla-proxy")
