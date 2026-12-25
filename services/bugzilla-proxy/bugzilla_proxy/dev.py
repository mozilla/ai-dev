"""Local entry point: scopes your own Bugzilla key for an agent you run yourself.

Run by `services/bugzilla-proxy/compose.yml`, never deployed. There is no token,
since there is no hackbot-api to sign one: every request gets one fixed scope,
read from the environment at startup.

- By default, every public bug, and nothing private.
- `BUGZILLA_GROUPS=core-security` also opens the private bug in `BUG_ID`, if it is
  in no security group other than those listed.
- `BUGZILLA_SCOPE` is a whole scope instead, as JSON in the token's format.

Your key takes the place of the privileged one, so it is used only when the scope
opens private bugs. Everything else is read without a key, as anyone could.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

import uvicorn
from fastapi import FastAPI
from pydantic_settings import BaseSettings, SettingsConfigDict

from bugzilla_proxy.app import create_app
from bugzilla_proxy.config import Settings
from bugzilla_proxy.scope import Scope
from bugzilla_proxy.tokens import KNOWN_ENDPOINTS, parse_scope
from bugzilla_proxy.upstream import Upstream

log = logging.getLogger(__name__)


class DevSettings(BaseSettings):
    # The same variable an agent's broker reads when it does not use the proxy.
    bugzilla_api_key: str
    bug_id: int | None = None
    bugzilla_groups: str | None = None
    bugzilla_scope: str | None = None

    # Compose passes an unset variable on as an empty one.
    model_config = SettingsConfigDict(env_ignore_empty=True, extra="ignore")


def _claim(dev: DevSettings) -> dict[str, Any]:
    if dev.bugzilla_scope:
        if dev.bugzilla_groups:
            raise ValueError("set BUGZILLA_SCOPE or BUGZILLA_GROUPS, not both")
        # Nothing contains a confidential run locally, so there is no flag to
        # check: whoever writes a private scope here is running it themselves.
        return {**json.loads(dev.bugzilla_scope), "confidential": True}

    everything = {"tier": "full", "endpoints": sorted(KNOWN_ENDPOINTS)}
    grants = [everything]
    if dev.bugzilla_groups:
        if not dev.bug_id:
            raise ValueError("BUGZILLA_GROUPS opens the bug in BUG_ID, which is unset")
        groups = [g.strip() for g in dev.bugzilla_groups.split(",") if g.strip()]
        anchor = {"static_bugs": [dev.bug_id], "groups": groups}
        grants = [{**everything, "anchor": anchor}, everything]
    return {"grants": grants, "attachments": True, "confidential": True}


class FixedScope:
    """Gives every request the same scope, whatever it presents as a token."""

    def __init__(self, scope: Scope) -> None:
        self._scope = scope

    def verify(self, token: str) -> Scope:
        return self._scope


def create_dev_app(dev: DevSettings, settings: Settings) -> FastAPI:
    if os.environ.get("K_SERVICE"):
        raise RuntimeError("bugzilla_proxy.dev checks no tokens, so it is not deployed")
    claim = _claim(dev)
    scope = parse_scope(
        {"sub": "run:local", "jti": "local", "agent": "local", "bugzilla": claim}
    )
    log.info("Serving every request with this scope: %s", json.dumps(claim["grants"]))
    if scope.is_private:
        log.warning("This scope opens private bugs to the agent and its model provider")
    return create_app(
        settings,
        privileged_upstream=Upstream(settings, dev.bugzilla_api_key),
        unprivileged_upstream=Upstream(settings, None),
        verifier=FixedScope(scope),
    )


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    # httpx logs each request's URL, which only repeats the audit lines.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = Settings()
    app = create_dev_app(DevSettings(), settings)
    uvicorn.run(app, host="0.0.0.0", port=settings.port, log_config=None)


if __name__ == "__main__":
    main()
