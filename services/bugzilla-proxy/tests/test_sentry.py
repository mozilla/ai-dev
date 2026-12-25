"""Reports to Sentry must not carry what the proxy handles."""

import json
import os
import subprocess
import sys

# In a fresh interpreter, as `main` sets Sentry up when imported. Fails one
# request on an unexpected error and prints what would have been sent.
_PROBE = """
import json, logging, sentry_sdk
from fastapi.testclient import TestClient
from bugzilla_proxy.main import app
from bugzilla_proxy.scope import Anchor, Grant, Scope

class Verifier:
    def verify(self, token):
        grant = Grant(tier="full", anchor=Anchor(), endpoints=("bug",))
        return Scope(run_id="r", agent="a", jti="j", grants=(grant,))

async def get(path, params):
    summary = "SECRET-bug"
    logging.getLogger("httpx").info("GET /bug?quicksearch=SECRET-log")
    raise RuntimeError("unexpected")

sent = []
sentry_sdk.get_client().transport.capture_envelope = sent.append
app.state.verifier = Verifier()
app.state.backends["unprivileged"].upstream.get = get
client = TestClient(app, raise_server_exceptions=False)
client.get("/rest/bug?quicksearch=SECRET-text",
           headers={"X-Bugzilla-API-Key": "SECRET-token"})
print(json.dumps([e.get_event() for e in sent if e.get_event()], default=str))
"""


def test_a_report_says_where_it_failed_and_nothing_it_was_handling():
    env = {
        **os.environ,
        "TOKEN_ISSUER": "hackbot-api@p.iam.gserviceaccount.com",
        "BUGZILLA_UNPRIVILEGED_API_KEY": "SECRET-key",
        "SENTRY_DSN": "https://key@sentry.invalid/1",
        "ENVIRONMENT": "staging",
    }
    result = subprocess.run(
        [sys.executable, "-c", _PROBE],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    [event] = json.loads(result.stdout)
    assert event["environment"] == "staging"
    [error] = event["exception"]["values"]
    assert (error["type"], error["value"]) == ("RuntimeError", "unexpected")
    assert error["stacktrace"]["frames"]
    assert "SECRET" not in result.stdout
