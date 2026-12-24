import pytest
from conftest import APP_CLIENT_ID, STATIC_TOKEN
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from github_proxy.config import Settings
from pydantic import ValidationError


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in (
        "PORT",
        "GITHUB_PROXY_TOKEN_SOURCE",
        "GITHUB_PROXY_STATIC_TOKEN",
        "GITHUB_PROXY_APP_CLIENT_ID",
        "GITHUB_PROXY_APP_PRIVATE_KEY",
        "GITHUB_PROXY_REPOS",
    ):
        monkeypatch.delenv(name, raising=False)


def test_defaults_from_env(monkeypatch):
    monkeypatch.setenv("GITHUB_PROXY_STATIC_TOKEN", STATIC_TOKEN)
    settings = Settings()
    assert settings.port == 8080
    assert settings.token_source == "static"
    assert settings.repos == ["mozilla-mobile/firefox-ios"]


def test_port_and_repos_from_env(monkeypatch):
    monkeypatch.setenv("GITHUB_PROXY_STATIC_TOKEN", STATIC_TOKEN)
    monkeypatch.setenv("PORT", "9000")
    monkeypatch.setenv(
        "GITHUB_PROXY_REPOS", "mozilla-mobile/firefox-ios, mozilla-mobile/fenix,"
    )
    settings = Settings()
    assert settings.port == 9000
    assert settings.repos == ["mozilla-mobile/firefox-ios", "mozilla-mobile/fenix"]
    assert settings.repo_owner == "mozilla-mobile"
    assert settings.repo_names == ["firefox-ios", "fenix"]


def test_app_settings_from_env(monkeypatch, private_key_pem):
    monkeypatch.setenv("GITHUB_PROXY_TOKEN_SOURCE", "app")
    monkeypatch.setenv("GITHUB_PROXY_APP_CLIENT_ID", APP_CLIENT_ID)
    monkeypatch.setenv("GITHUB_PROXY_APP_PRIVATE_KEY", private_key_pem)
    settings = Settings()
    assert settings.app_client_id == APP_CLIENT_ID


def test_static_needs_a_token():
    with pytest.raises(ValidationError, match="GITHUB_PROXY_STATIC_TOKEN"):
        Settings()


def test_app_needs_its_settings():
    with pytest.raises(ValidationError, match="GITHUB_PROXY_APP_CLIENT_ID"):
        Settings(token_source="app")


@pytest.mark.parametrize("client_id", ["", "  ", "1234", " 1234 "])
def test_app_rejects_blank_or_numeric_client_id(
    monkeypatch, private_key_pem, client_id
):
    monkeypatch.setenv("GITHUB_PROXY_APP_CLIENT_ID", client_id)
    with pytest.raises(ValidationError, match="app_client_id"):
        Settings(token_source="app", app_private_key=private_key_pem)


def test_app_key_must_be_pem():
    with pytest.raises(ValidationError, match="isn't a PEM key") as e:
        Settings(
            token_source="app",
            app_client_id=APP_CLIENT_ID,
            app_private_key="not-a-key-placeholder",
        )
    assert "not-a-key-placeholder" not in str(e.value)


@pytest.mark.parametrize(
    "key",
    [ec.generate_private_key(ec.SECP256R1()), ed25519.Ed25519PrivateKey.generate()],
    ids=["EC", "Ed25519"],
)
def test_app_key_must_be_rsa(key):
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    with pytest.raises(
        ValidationError, match="GITHUB_PROXY_APP_PRIVATE_KEY must be an RSA private key"
    ) as error:
        Settings(
            token_source="app",
            app_client_id=APP_CLIENT_ID,
            app_private_key=pem,
        )
    assert "BEGIN PRIVATE KEY" not in str(error.value)
    assert pem.splitlines()[1] not in str(error.value)


@pytest.mark.parametrize(
    "repos",
    ["", "firefox-ios", "a/b/c", "/x", "mozilla-mobile/firefox-ios,mozilla/fenix"],
)
def test_bad_repos(repos):
    with pytest.raises(ValidationError):
        Settings(static_token=STATIC_TOKEN, repos=repos)


def test_upstreams_default_to_github(monkeypatch):
    monkeypatch.setenv("GITHUB_PROXY_STATIC_TOKEN", STATIC_TOKEN)
    settings = Settings()
    assert str(settings.api_url) == "https://api.github.com/"
    assert str(settings.raw_url) == "https://raw.githubusercontent.com/"


def test_upstreams_from_env(monkeypatch):
    monkeypatch.setenv("GITHUB_PROXY_STATIC_TOKEN", STATIC_TOKEN)
    monkeypatch.setenv("GITHUB_PROXY_API_URL", "http://stub:9000/")
    monkeypatch.setenv("GITHUB_PROXY_RAW_URL", "http://stub:9000/raw")
    settings = Settings()
    assert str(settings.api_url) == "http://stub:9000/"
    assert str(settings.raw_url) == "http://stub:9000/raw"


@pytest.mark.parametrize("url", ["stub:9000", "ftp://stub", "http://"])
def test_bad_upstreams(url):
    with pytest.raises(ValidationError):
        Settings(static_token=STATIC_TOKEN, api_url=url)


def test_default_permissions(monkeypatch):
    monkeypatch.setenv("GITHUB_PROXY_STATIC_TOKEN", STATIC_TOKEN)
    assert Settings().app_permissions == {
        "contents": "read",
        "issues": "read",
        "metadata": "read",
        "pull_requests": "read",
    }


def test_permissions_from_env(monkeypatch):
    monkeypatch.setenv("GITHUB_PROXY_STATIC_TOKEN", STATIC_TOKEN)
    monkeypatch.setenv(
        "GITHUB_PROXY_APP_PERMISSIONS", "contents:read, pull_requests:read,"
    )
    assert Settings().app_permissions == {"contents": "read", "pull_requests": "read"}


@pytest.mark.parametrize(
    "permissions",
    [
        "contents:write",
        "contents:read,issues:admin",
        "contents",
        "",
        "Contents:read",
        "contents:read,issues:",
    ],
)
def test_bad_permissions(monkeypatch, permissions):
    monkeypatch.setenv("GITHUB_PROXY_APP_PERMISSIONS", permissions)
    with pytest.raises(ValidationError):
        Settings(static_token=STATIC_TOKEN)
