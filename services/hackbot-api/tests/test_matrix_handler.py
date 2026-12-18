"""Tests for the apply-side Matrix handler.

Mocks the Matrix client so these exercise the handler's own logic -- the join,
the send, error handling -- without touching a network.
"""

from app.action_handlers import ApplyContext, matrix_handler
from nio import JoinError, JoinResponse, RoomSendResponse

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


class _FakeClient:
    def __init__(self, join_error=None):
        self.calls = []
        self.closed = False
        self._join_error = join_error

    async def join(self, room):
        self.calls.append(("join", room))
        if isinstance(self._join_error, Exception):
            raise self._join_error
        return self._join_error or JoinResponse(ROOM_ID)

    async def room_send(self, room_id, message_type, content, tx_id=None):
        self.calls.append(("room_send", room_id, message_type, content, tx_id))
        return RoomSendResponse("$event", room_id)

    async def close(self):
        self.closed = True


def _fake_client(monkeypatch, join_error=None):
    client = _FakeClient(join_error)
    monkeypatch.setattr(matrix_handler, "_client", lambda: client)
    return client


async def test_joins_the_room_then_posts_the_message(monkeypatch):
    client = _fake_client(monkeypatch)
    result = await matrix_handler.PostMessageHandler().apply(
        {"room": "#sheriffs:mozilla.org", "text": "**bug 1** regressed"}, _ctx()
    )

    assert result.status == "applied"
    assert result.result == {"room_id": ROOM_ID, "event_id": "$event"}

    join, (_, room_id, message_type, content, tx_id) = client.calls
    assert join == ("join", "#sheriffs:mozilla.org")
    assert room_id == ROOM_ID
    assert message_type == "m.room.message"
    assert content["msgtype"] == "m.text"
    assert content["body"] == "**bug 1** regressed"
    assert "<strong>bug 1</strong>" in content["formatted_body"]
    # The transaction ID is fixed per action, so a retry cannot double-post.
    assert tx_id == "hackbot-run-1-7"
    assert client.closed


async def test_a_matrix_error_is_not_a_delivered_message(monkeypatch):
    client = _fake_client(
        monkeypatch, JoinError("You are not invited to this room.", "M_FORBIDDEN")
    )
    result = await matrix_handler.PostMessageHandler().apply(
        {"room": "#private:mozilla.org", "text": "hi"}, _ctx()
    )
    assert result.status == "failed"
    assert "M_FORBIDDEN" in result.error
    assert client.calls == [("join", "#private:mozilla.org")]
    assert client.closed


async def test_a_timeout_still_names_the_failure(monkeypatch):
    client = _fake_client(monkeypatch, TimeoutError())
    result = await matrix_handler.PostMessageHandler().apply(
        {"room": "#slow:mozilla.org", "text": "hi"}, _ctx()
    )
    assert result.status == "failed"
    assert result.error == "TimeoutError()"
    assert client.closed


async def test_missing_configuration_fails_the_action(monkeypatch):
    monkeypatch.delenv("MATRIX_HOMESERVER_URL", raising=False)
    monkeypatch.delenv("MATRIX_ACCESS_TOKEN", raising=False)
    result = await matrix_handler.PostMessageHandler().apply(
        {"room": "#c:mozilla.org", "text": "hi"}, _ctx()
    )
    assert result.status == "failed"
    assert "MATRIX_ACCESS_TOKEN" in result.error


async def test_the_client_is_the_bot_account_and_does_not_retry_forever(monkeypatch):
    monkeypatch.setenv("MATRIX_HOMESERVER_URL", "https://matrix.example/")
    monkeypatch.setenv("MATRIX_ACCESS_TOKEN", "syt_test")
    client = matrix_handler._client()
    assert client.homeserver == "https://matrix.example"
    assert client.access_token == "syt_test"
    assert client.config.max_timeouts == 3
    assert client.config.max_limit_exceeded == 3
