"""This workload's Google identity, for services that ask who is calling."""

import asyncio
import time
from collections.abc import AsyncGenerator

import google.auth.jwt
import google.auth.transport.requests
import google.oauth2.id_token
import httpx
from google.auth.exceptions import GoogleAuthError

from hackbot_runtime.providers import ProviderError

# How long before a Google ID token expires to replace it.
_EXPIRY_MARGIN_SECONDS = 300


def fetch_gcp_identity_token(audience: str) -> str:
    """Fetch a Google-signed OIDC identity token for ``audience``.

    Delegates to ``google.oauth2.id_token``, which sources the token from the
    GCE/Cloud Run/GKE metadata server (or a ``GOOGLE_APPLICATION_CREDENTIALS``
    service-account file for local testing). On the metadata path it requests
    ``format=full``, so the token carries the ``email`` claim federation rules
    match on — without it the Anthropic exchange fails with ``invalid_grant``.
    """
    request = google.auth.transport.requests.Request()
    try:
        token = google.oauth2.id_token.fetch_id_token(request, audience)
    except GoogleAuthError as exc:
        # Surface provider-credential failures as a single ProviderError type so
        # callers (and the refresh loop) handle them uniformly.
        raise ProviderError(
            f"Failed to fetch a Google identity token for audience {audience}: {exc}"
        ) from exc
    if not token:
        raise ProviderError(
            "Google returned an empty identity token; the workload has no usable "
            "service account."
        )
    return token


class GoogleIdAuth(httpx.Auth):
    """Identifies this workload to a Cloud Run service that requires it.

    ``audience`` is the service's own URL, without a path. Every container of a
    job has this same identity, so it says which job is calling, not which part.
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
                self._expires_at = google.auth.jwt.decode(self._token, verify=False)[
                    "exp"
                ]
        request.headers["Authorization"] = f"Bearer {self._token}"
        yield request
