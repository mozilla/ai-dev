from unittest.mock import patch

import pytest
from app import client


@pytest.fixture
def post(monkeypatch):
    monkeypatch.setattr(client.settings, "dry_run", False)
    monkeypatch.setattr(client.settings, "hackbot_api_url", "https://api.example")
    monkeypatch.setattr(client.settings, "hackbot_api_key", "test-key")
    with patch.object(client.httpx, "post") as send:
        yield send


def test_dry_run_without_api_credentials(monkeypatch, post):
    monkeypatch.setattr(client.settings, "dry_run", True)
    monkeypatch.setattr(client.settings, "hackbot_api_url", None)
    monkeypatch.setattr(client.settings, "hackbot_api_key", None)

    assert client.trigger_run({}) is None
    post.assert_not_called()


@pytest.mark.parametrize("missing", ["hackbot_api_url", "hackbot_api_key"])
def test_missing_api_setting(monkeypatch, post, missing):
    monkeypatch.setattr(client.settings, missing, None)

    with pytest.raises(RuntimeError, match="HACKBOT_API"):
        client.trigger_run({})
    post.assert_not_called()


def test_trigger_run_uses_configured_api(post):
    post.return_value.json.return_value = {"run_id": "run-1"}

    assert client.trigger_run({}, agent_name="build-repair") == "run-1"
    assert post.call_args.args[0] == "https://api.example/agents/build-repair/runs"
    assert post.call_args.kwargs["headers"] == {"X-API-Key": "test-key"}
