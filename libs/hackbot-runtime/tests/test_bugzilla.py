"""Which Bugzilla a run reads from, and how it identifies itself there."""

import time

import httpx
import pytest
from google.auth import crypt, jwt
from hackbot_runtime import bugzilla
from hackbot_runtime.bugzilla import GoogleIdAuth, bugzilla_client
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

    monkeypatch.setattr(bugzilla, "fetch_gcp_identity_token", fetch)
    return state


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


async def test_reads_bugzilla_directly_with_an_api_key(env, google):
    env(API_KEY="key", PROXY_URL="", PROXY_TOKEN="")
    request = await _sent(bugzilla_client())
    assert str(request.url) == "https://bugzilla.example.com/rest/version"
    assert request.headers["X-Bugzilla-API-Key"] == "key"
    assert "Authorization" not in request.headers


async def test_reads_through_a_deployed_proxy_with_both_identities(env, google):
    env(API_KEY="key", PROXY_URL=PROXY, PROXY_TOKEN="scoped")
    client = bugzilla_client()
    assert client.bug_url(1) == "https://bugzilla.example.com/show_bug.cgi?id=1"

    request = await _sent(client)

    assert str(request.url) == f"{PROXY}/version"
    assert request.headers["X-Bugzilla-API-Key"] == "scoped"
    assert request.headers["Authorization"].startswith("Bearer ")
    # Cloud Run expects the service's own URL, without a path.
    assert google["audiences"] == ["https://proxy.example.run.app"]


async def test_a_local_proxy_gets_no_google_identity(env, google):
    env(PROXY_URL="http://bugzilla-proxy:8080/rest", PROXY_TOKEN="local")
    request = await _sent(bugzilla_client())
    assert request.url.host == "bugzilla-proxy"
    assert "Authorization" not in request.headers
    assert google["audiences"] == []


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"API_KEY": "key", "PROXY_URL": PROXY},
        {"API_KEY": "key", "PROXY_TOKEN": "scoped"},
    ],
    ids=["nothing", "url-only", "token-only"],
)
def test_incomplete_settings_are_refused(env, values):
    env(**values)
    with pytest.raises(ValidationError, match="BUGZILLA_"):
        bugzilla_client()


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
