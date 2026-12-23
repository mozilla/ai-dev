"""The Bugzilla client for a run whose reads are limited by `bugzilla-proxy`.

The proxy serves Bugzilla's own API and takes the run's scoped token where an API
key would go, so this is the ordinary client pointed at it. hackbot-api sends the
proxy's URL and the token to each such run.
"""

import httpx
from bugzilla_client import BugzillaClient, BugzillaSettings
from pydantic_settings import BaseSettings, SettingsConfigDict

from hackbot_runtime.google_identity import GoogleIdAuth


class _ProxyEnv(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="BUGZILLA_", env_ignore_empty=True, extra="ignore"
    )

    # Bugzilla's own API, only to know where links should point.
    api_url: str
    proxy_url: str
    proxy_token: str


def bugzilla_client() -> BugzillaClient:
    """The client for this run, configured from the environment.

    Never falls back to an API key, which would ignore the run's scope.
    """
    env = _ProxyEnv()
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
