"""The Bugzilla client a broker reads with.

Whether that is Bugzilla itself or `bugzilla-proxy` is decided here, from the
environment, so brokers and :mod:`bugzilla_client` need not know about the proxy.
hackbot-api sends a run ``BUGZILLA_PROXY_URL`` and ``BUGZILLA_PROXY_TOKEN``
together when the proxy should limit what it reads. Without them the client uses
``BUGZILLA_API_KEY``. The proxy serves Bugzilla's own API and takes the token
where a key would go, so either way it is the same client.
"""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator
from typing import Self

import httpx
from bugzilla_client import BugzillaClient, BugzillaSettings
from google.auth import jwt
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from hackbot_runtime.wif import fetch_gcp_identity_token

log = logging.getLogger("hackbot_runtime.bugzilla")

# How long before a Google ID token expires to replace it.
_EXPIRY_MARGIN_SECONDS = 300


class _BugzillaEnv(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="BUGZILLA_", env_ignore_empty=True, extra="ignore"
    )

    api_url: str
    api_key: str | None = None
    proxy_url: str | None = None
    proxy_token: str | None = None

    @model_validator(mode="after")
    def _has_a_credential(self) -> Self:
        # Using the API key when only one is set would ignore the run's scope.
        if bool(self.proxy_url) != bool(self.proxy_token):
            raise ValueError(
                "set BUGZILLA_PROXY_URL and BUGZILLA_PROXY_TOKEN together, or neither"
            )
        if not self.api_key and not self.proxy_token:
            raise ValueError("BUGZILLA_API_KEY is required without a proxy")
        return self


class GoogleIdAuth(httpx.Auth):
    """Identifies this workload to a Cloud Run service that requires it.

    Only lets the request in. What the run may read is up to the proxy token,
    since every container of the job can get this same identity.
    """

    def __init__(self, audience: str) -> None:
        self._audience = audience
        self._token = ""
        self._expires_at = 0.0
        self._lock = asyncio.Lock()

    async def async_auth_flow(
        self, request: httpx.Request
    ) -> AsyncGenerator[httpx.Request, httpx.Response]:
        async with self._lock:
            if time.time() > self._expires_at - _EXPIRY_MARGIN_SECONDS:
                self._token = await asyncio.to_thread(
                    fetch_gcp_identity_token, self._audience
                )
                self._expires_at = jwt.decode(self._token, verify=False)["exp"]
        request.headers["Authorization"] = f"Bearer {self._token}"
        yield request


def bugzilla_client() -> BugzillaClient:
    """The client for this run, configured from the environment."""
    env = _BugzillaEnv()
    if not env.proxy_url:
        log.info("Reading Bugzilla directly")
        return BugzillaClient(
            BugzillaSettings(api_url=env.api_url, api_key=env.api_key)
        )

    log.info("Reading Bugzilla through %s", env.proxy_url)
    url = httpx.URL(env.proxy_url)
    return BugzillaClient(
        BugzillaSettings(
            api_url=env.proxy_url,
            api_key=env.proxy_token,
            site_url=env.api_url.rstrip("/").removesuffix("/rest"),
        ),
        # Deployed, Cloud Run checks who is calling. A local proxy is plain HTTP.
        auth=GoogleIdAuth(f"https://{url.host}") if url.scheme == "https" else None,
    )
