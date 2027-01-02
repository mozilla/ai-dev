import pytest
from app.config import Settings, WebhookSettings


def test_webhook_bot_phid_defaults_to_none():
    webhook = WebhookSettings(secret="test-secret", authorized_group="test-group")
    assert webhook.bot_phid is None


@pytest.mark.parametrize(
    "field",
    [
        "gcp_project",
        "results_bucket",
        "cloud_sql_instance",
        "db_host",
        "db_user",
        "db_pass",
        "agent_job_suffix",
        "registry_bucket",
        "external_api_key",
        "push_auth_audience",
        "push_auth_service_account",
    ],
)
def test_unset_optional_setting_defaults_to_none(monkeypatch, field):
    monkeypatch.delenv(field.upper(), raising=False)
    assert getattr(Settings(_env_file=None), field) is None
