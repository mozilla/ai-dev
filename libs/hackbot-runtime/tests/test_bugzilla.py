"""Reading Bugzilla through the proxy, and never any other way."""

import httpx
import pytest
from hackbot_runtime import google_identity
from hackbot_runtime.bugzilla import bugzilla_client
from pydantic import ValidationError

PROXY = "https://proxy.example.run.app/rest"


@pytest.fixture
def env(monkeypatch):
    for name in ("API_KEY", "PROXY_URL", "PROXY_TOKEN"):
        monkeypatch.delenv(f"BUGZILLA_{name}", raising=False)
    monkeypatch.setenv("BUGZILLA_API_URL", "https://bugzilla.example.com/rest")

    def set_env(**values: str) -> None:
        for name, value in values.items():
            monkeypatch.setenv(f"BUGZILLA_{name}", value)

    return set_env


@pytest.fixture
def google(monkeypatch):
    """Fakes the Google identity, recording who it was asked for."""
    audiences: list[str] = []

    def fetch(audience: str) -> str:
        audiences.append(audience)
        return "id-token"

    monkeypatch.setattr(google_identity, "fetch_gcp_identity_token", fetch)
    monkeypatch.setattr(
        google_identity.google.auth.jwt, "decode", lambda *_a, **_k: {"exp": 4e9}
    )
    return audiences


async def _sent(client) -> httpx.Request:
    """The request ``client`` makes, without a network."""
    requests: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"version": "1"})

    client._http._transport = httpx.MockTransport(answer)
    async with client:
        await client.request("GET", "version")
    return requests[0]


async def test_reads_through_a_deployed_proxy_with_both_identities(env, google):
    env(API_KEY="key", PROXY_URL=PROXY, PROXY_TOKEN="scoped")
    client = bugzilla_client()
    assert client.bug_url(1) == "https://bugzilla.example.com/show_bug.cgi?id=1"

    request = await _sent(client)

    assert str(request.url) == f"{PROXY}/version"
    assert request.headers["X-Bugzilla-API-Key"] == "scoped"
    assert request.headers["Authorization"] == "Bearer id-token"
    # Cloud Run expects the service's own URL, without a path.
    assert google == ["https://proxy.example.run.app"]


async def test_a_local_proxy_gets_no_google_identity(env, google):
    env(PROXY_URL="http://bugzilla-proxy:8080/rest", PROXY_TOKEN="local")
    request = await _sent(bugzilla_client())
    assert request.url.host == "bugzilla-proxy"
    assert "Authorization" not in request.headers
    assert google == []


@pytest.mark.parametrize("missing", ["PROXY_URL", "PROXY_TOKEN"])
def test_there_is_no_falling_back_to_an_api_key(env, missing):
    env(API_KEY="key", PROXY_URL=PROXY, PROXY_TOKEN="scoped")
    env(**{missing: ""})
    with pytest.raises(ValidationError, match=missing.lower()):
        bugzilla_client()
