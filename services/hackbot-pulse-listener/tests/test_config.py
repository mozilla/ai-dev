from app.config import Settings


def test_unset_credentials_default_to_none(monkeypatch):
    monkeypatch.delenv("PULSE_USER", raising=False)
    monkeypatch.delenv("PULSE_PASSWORD", raising=False)
    monkeypatch.delenv("HACKBOT_API_URL", raising=False)
    monkeypatch.delenv("HACKBOT_API_KEY", raising=False)

    settings = Settings(_env_file=None)

    assert settings.pulse_user is None
    assert settings.pulse_password is None
    assert settings.hackbot_api_url is None
    assert settings.hackbot_api_key is None
