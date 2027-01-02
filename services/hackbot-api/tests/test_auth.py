import inspect

import pytest
from app import auth
from cachecontrol.adapter import CacheControlAdapter
from fastapi import HTTPException
from google.auth import exceptions as google_auth_exceptions
from google.oauth2 import id_token


@pytest.mark.parametrize("configured_key", [None, ""])
@pytest.mark.parametrize("provided_key", ["", "test-key"])
def test_unconfigured_api_key_is_rejected(monkeypatch, configured_key, provided_key):
    monkeypatch.setattr(auth.settings, "external_api_key", configured_key)

    with pytest.raises(HTTPException) as exc:
        auth.require_api_key(x_api_key=provided_key, authorization=None)

    assert exc.value.status_code == 401


@pytest.mark.parametrize(
    "audience, account",
    [
        (None, "pusher@example.iam.gserviceaccount.com"),
        ("", "pusher@example.iam.gserviceaccount.com"),
        ("https://push.example", None),
        ("https://push.example", ""),
    ],
)
def test_incomplete_push_auth_returns_500(monkeypatch, audience, account):
    monkeypatch.setattr(auth.settings, "push_auth_audience", audience)
    monkeypatch.setattr(auth.settings, "push_auth_service_account", account)

    with pytest.raises(HTTPException) as exc:
        auth.require_push_auth(authorization=None)

    assert exc.value.status_code == 500
    assert exc.value.detail == "Push auth not configured"


@pytest.mark.parametrize(
    "auth_function, kwargs",
    [
        (auth.require_api_key, {"x_api_key": None}),
        (auth.require_push_auth, {}),
    ],
    ids=["require_api_key", "require_push_auth"],
)
@pytest.mark.parametrize(
    "error",
    [
        ValueError(),
        google_auth_exceptions.GoogleAuthError(),
        google_auth_exceptions.TransportError(),
    ],
)
def test_google_token_errors_return_401(monkeypatch, auth_function, kwargs, error):
    def fail(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(auth.settings, "push_auth_audience", "https://push.example")
    monkeypatch.setattr(
        auth.settings,
        "push_auth_service_account",
        "pusher@example.iam.gserviceaccount.com",
    )

    monkeypatch.setattr(id_token, "verify_oauth2_token", fail)

    with pytest.raises(HTTPException) as exc:
        auth_function(authorization="Bearer bad", **kwargs)

    assert exc.value.status_code == 401


@pytest.mark.parametrize("dependency", [auth.require_api_key, auth.require_push_auth])
def test_google_auth_dependencies_are_synchronous(dependency):
    # They block on a network request to Google, so FastAPI must run them in
    # its threadpool rather than on the event loop.
    assert not inspect.iscoroutinefunction(dependency)


def test_google_token_verification_uses_cached_cert_session(monkeypatch):
    # Without a caching transport, google-auth fetches Google's certs over
    # HTTPS on every request.
    seen = []

    def verify(_token, request, **_kwargs):
        seen.append(request)
        return {"email": "listener@example.iam.gserviceaccount.com"}

    monkeypatch.setattr(id_token, "verify_oauth2_token", verify)
    monkeypatch.setattr(
        auth.settings,
        "allowed_service_accounts",
        ["listener@example.iam.gserviceaccount.com"],
    )
    monkeypatch.setattr(auth.settings, "push_auth_audience", "https://push.example")
    monkeypatch.setattr(
        auth.settings,
        "push_auth_service_account",
        "listener@example.iam.gserviceaccount.com",
    )

    auth.require_api_key(x_api_key=None, authorization="Bearer token")
    auth.require_push_auth(authorization="Bearer token")

    assert seen == [auth._google_certs_request, auth._google_certs_request]
    adapter = auth._google_certs_request.session.get_adapter(
        "https://www.googleapis.com/"
    )
    assert isinstance(adapter, CacheControlAdapter)
