"""Tests for Bugzilla webhook actor authorization."""

import httpx
import pytest
from app.bugzilla_authorization import BugzillaAuthorizer, BugzillaUser
from bugzilla_client import BugzillaClient, BugzillaSettings

AUTHORIZED_GROUP_NAME = "authorized-group"

BUGZILLA_API_KEY = "a" * 40


def _http_authorizer(
    monkeypatch, json_body: dict
) -> tuple[BugzillaAuthorizer, list[httpx.Request]]:
    """An authorizer whose client's HTTP layer replays ``json_body``, capturing requests."""
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=json_body)

    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: real_async_client(
            transport=httpx.MockTransport(handler), **kwargs
        ),
    )
    client = BugzillaClient(
        BugzillaSettings(
            api_key=BUGZILLA_API_KEY, api_url="https://bugzilla.example.com/rest"
        )
    )
    return BugzillaAuthorizer(client, AUTHORIZED_GROUP_NAME), requests


# BMO's answers for a login in the group and for an account outside it.
MEMBER = {
    "users": [
        {"id": 1, "name": "dev@mozilla.com", "nick": "dev", "real_name": "Dev [:dev]"}
    ],
    "faults": [],
}
NOT_A_MEMBER = {"users": [], "faults": []}


async def test_get_user_authorizes_group_member(monkeypatch):
    authorizer, requests = _http_authorizer(monkeypatch, MEMBER)

    assert await authorizer.get_user("dev@mozilla.com") == BugzillaUser(
        login="dev@mozilla.com", is_authorized=True, nick="dev"
    )

    request = requests[0]
    assert request.url.host == "bugzilla.example.com"
    assert request.url.path == "/rest/user"
    assert request.url.params["names"] == "dev@mozilla.com"
    assert request.url.params["groups"] == AUTHORIZED_GROUP_NAME
    assert request.url.params["permissive"] == "1"
    assert request.headers["X-Bugzilla-API-Key"] == BUGZILLA_API_KEY


async def test_get_user_rejects_non_member(monkeypatch):
    # An existing account outside the group is filtered out server-side
    # (live BMO shape: empty ``users``, empty ``faults``).
    authorizer, _ = _http_authorizer(monkeypatch, NOT_A_MEMBER)
    assert await authorizer.get_user("outsider@example.com") == BugzillaUser(
        login="outsider@example.com", is_authorized=False
    )


async def test_get_user_rejects_unknown_user(monkeypatch):
    # With permissive=1, BMO reports an unknown login as a 200 with the error
    # in ``faults`` and an empty ``users`` list (live BMO shape).
    authorizer, _ = _http_authorizer(
        monkeypatch,
        {
            "users": [],
            "faults": [
                {
                    "error": True,
                    "name": "ghost@example.com",
                    "message": "There is no user named 'ghost@example.com'.",
                }
            ],
        },
    )
    user = await authorizer.get_user("ghost@example.com")
    assert not user.is_authorized


@pytest.mark.parametrize("answer", [MEMBER, NOT_A_MEMBER])
async def test_get_user_looks_a_login_up_once_whatever_its_case(monkeypatch, answer):
    authorizer, requests = _http_authorizer(monkeypatch, answer)

    user = await authorizer.get_user("Dev@Mozilla.com")

    assert await authorizer.get_user("dev@mozilla.com") is user
    assert [r.url.params["names"] for r in requests] == ["dev@mozilla.com"]
