"""Tests for the apply-side Matrix handler.

Mocks the HTTP call so these exercise the handler's own logic -- the join, the
send, error handling -- without touching a network.
"""

import pytest
from app.action_handlers import ApplyContext, matrix_handler

ROOM_ID = "!abc:mozilla.org"


def _ctx():
    async def download(_key):
        raise AssertionError("Matrix messages do not use artifacts")

    return ApplyContext(
        run_id="run-1",
        agent="test-agent",
        download_artifact=download,
        hackbot_client=object(),
        action_id=7,
    )


class _FakeResponse:
    def __init__(self, status_code, body):
        self.status_code = status_code
        self.ok = status_code < 400
        self._body = body
        self.text = str(body)

    def json(self):
        return self._body


@pytest.fixture
def calls(monkeypatch):
    """Every request the handler makes, answered as a homeserver would."""
    monkeypatch.setenv("MATRIX_HOMESERVER_URL", "https://matrix.example/")
    monkeypatch.setenv("MATRIX_ACCESS_TOKEN", "syt_test")
    made = []

    def request(method, url, **kwargs):
        made.append((method, url, kwargs))
        if "/join/" in url:
            return _FakeResponse(200, {"room_id": ROOM_ID})
        return _FakeResponse(200, {"event_id": "$event"})

    monkeypatch.setattr(matrix_handler.requests, "request", request)
    return made


async def test_joins_the_room_then_posts_the_message(calls):
    result = await matrix_handler.PostMessageHandler().apply(
        {"room": "#sheriffs:mozilla.org", "text": "**bug 1** regressed"}, _ctx()
    )

    assert result.status == "applied"
    assert result.result == {"room_id": ROOM_ID, "event_id": "$event"}

    (join_method, join_url, join_kwargs), (send_method, send_url, send_kwargs) = calls
    assert join_method == "POST"
    assert join_url == (
        "https://matrix.example/_matrix/client/v3/join/%23sheriffs%3Amozilla.org"
    )
    assert join_kwargs["headers"] == {"Authorization": "Bearer syt_test"}

    assert send_method == "PUT"
    # The transaction ID is fixed per action, so a retry cannot double-post.
    assert send_url == (
        "https://matrix.example/_matrix/client/v3/rooms/%21abc%3Amozilla.org"
        "/send/m.room.message/hackbot-run-1-7"
    )
    body = send_kwargs["json"]
    assert body["msgtype"] == "m.text"
    assert body["body"] == "**bug 1** regressed"
    assert "<strong>bug 1</strong>" in body["formatted_body"]


async def test_a_matrix_error_is_not_a_delivered_message(calls, monkeypatch):
    monkeypatch.setattr(
        matrix_handler.requests,
        "request",
        lambda *a, **k: _FakeResponse(403, {"errcode": "M_FORBIDDEN"}),
    )
    result = await matrix_handler.PostMessageHandler().apply(
        {"room": "#private:mozilla.org", "text": "hi"}, _ctx()
    )
    assert result.status == "failed"
    assert "M_FORBIDDEN" in result.error


async def test_missing_configuration_fails_the_action(monkeypatch):
    monkeypatch.delenv("MATRIX_HOMESERVER_URL", raising=False)
    monkeypatch.delenv("MATRIX_ACCESS_TOKEN", raising=False)
    result = await matrix_handler.PostMessageHandler().apply(
        {"room": "#c:mozilla.org", "text": "hi"}, _ctx()
    )
    assert result.status == "failed"
    assert "MATRIX_ACCESS_TOKEN" in result.error
