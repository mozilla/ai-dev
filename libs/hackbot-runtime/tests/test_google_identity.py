"""Keeping a valid Google ID token on requests to a service that requires one."""

import time

import httpx
import pytest
from google.auth import crypt, jwt
from google.auth.exceptions import GoogleAuthError
from hackbot_runtime import google_identity
from hackbot_runtime.google_identity import GoogleIdAuth
from hackbot_runtime.providers import ProviderError


class _Signer(crypt.Signer):
    key_id = "test"

    def sign(self, message):
        return b"signature"


@pytest.fixture
def google(monkeypatch):
    """Fakes the metadata server; ``lifetime`` is how long its tokens last."""
    state = {"audiences": [], "lifetime": 3600}

    def fetch(audience: str) -> str:
        state["audiences"].append(audience)
        claims = {
            "exp": int(time.time()) + state["lifetime"],
            "n": len(state["audiences"]),
        }
        return jwt.encode(_Signer(), claims).decode()

    monkeypatch.setattr(google_identity, "fetch_gcp_identity_token", fetch)
    return state


@pytest.mark.parametrize(("lifetime", "fetched"), [(3600, 1), (60, 2)])
async def test_an_identity_is_replaced_only_when_about_to_expire(
    google, lifetime, fetched
):
    google["lifetime"] = lifetime
    auth = GoogleIdAuth("https://proxy.example.run.app")
    transport = httpx.MockTransport(lambda request: httpx.Response(200))
    async with httpx.AsyncClient(auth=auth, transport=transport) as http:
        await http.get("https://proxy.example.run.app/1")
        await http.get("https://proxy.example.run.app/2")
    assert len(google["audiences"]) == fetched


def test_fetch_uses_google_auth_with_audience(monkeypatch):
    captured = {}

    def _fake_fetch(request, audience):
        captured["request"] = request
        captured["audience"] = audience
        return "signed.jwt.value"

    monkeypatch.setattr(
        google_identity.google.oauth2.id_token, "fetch_id_token", _fake_fetch
    )

    token = google_identity.fetch_gcp_identity_token("https://aud.example")

    assert token == "signed.jwt.value"
    assert captured["audience"] == "https://aud.example"
    assert captured["request"] is not None


def test_fetch_wraps_google_auth_error(monkeypatch):
    def _raise(*_a, **_k):
        raise GoogleAuthError("metadata server unreachable")

    monkeypatch.setattr(
        google_identity.google.oauth2.id_token, "fetch_id_token", _raise
    )
    with pytest.raises(ProviderError, match="Failed to fetch a Google identity token"):
        google_identity.fetch_gcp_identity_token("https://aud.example")


def test_fetch_rejects_empty(monkeypatch):
    monkeypatch.setattr(
        google_identity.google.oauth2.id_token, "fetch_id_token", lambda *a, **k: ""
    )
    with pytest.raises(ProviderError, match="empty identity token"):
        google_identity.fetch_gcp_identity_token("https://aud.example")
