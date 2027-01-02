from unittest.mock import AsyncMock, Mock

import pytest
from app.database import connection


@pytest.mark.parametrize("instance", [None, ""])
async def test_missing_database_target(monkeypatch, instance):
    monkeypatch.setattr(connection.settings, "db_host", None)
    monkeypatch.setattr(connection.settings, "cloud_sql_instance", instance)

    with pytest.raises(RuntimeError, match="db_host or cloud_sql_instance"):
        await connection.init_db()


@pytest.mark.parametrize("user, password", [(None, "secret"), ("user", None)])
async def test_missing_cloud_sql_credentials(monkeypatch, user, password):
    monkeypatch.setattr(connection.settings, "db_host", None)
    monkeypatch.setattr(connection.settings, "cloud_sql_instance", "project:region:db")
    monkeypatch.setattr(connection.settings, "db_user", user)
    monkeypatch.setattr(connection.settings, "db_pass", password)

    with pytest.raises(RuntimeError, match="db_user and db_pass"):
        await connection.init_db()


@pytest.fixture
def engine_factory(monkeypatch):
    factory = Mock()
    monkeypatch.setattr(connection, "create_async_engine", factory)
    monkeypatch.setattr(connection, "async_sessionmaker", Mock())
    for name in ("engine", "connector", "async_session_maker"):
        monkeypatch.setattr(connection, name, None)
    monkeypatch.setattr(connection.settings, "db_user", "user")
    monkeypatch.setattr(connection.settings, "db_pass", "secret")
    monkeypatch.setattr(connection.settings, "db_name", "test_db")
    monkeypatch.setattr(connection.settings, "cloud_sql_instance", "project:region:db")
    return factory


async def test_db_host_takes_precedence_over_cloud_sql(monkeypatch, engine_factory):
    monkeypatch.setattr(connection.settings, "db_host", "postgres")
    connector = Mock()
    monkeypatch.setattr(connection, "Connector", connector)

    await connection.init_db()

    connector.assert_not_called()
    assert engine_factory.call_args.kwargs["async_creator"] is None
    url = engine_factory.call_args.args[0]
    assert url.drivername == "postgresql+asyncpg"
    assert url.host == "postgres"
    assert url.database == "test_db"
    assert url.username == "user"
    assert url.password == "secret"


@pytest.mark.parametrize("host", [None, ""])
async def test_cloud_sql_without_db_host(monkeypatch, engine_factory, host):
    monkeypatch.setattr(connection.settings, "db_host", host)
    monkeypatch.setattr(connection.settings, "cloud_sql_ip_type", "PRIVATE")
    connector = Mock(connect_async=AsyncMock())
    monkeypatch.setattr(connection, "Connector", Mock(return_value=connector))

    await connection.init_db()
    connect = engine_factory.call_args.kwargs["async_creator"]
    await connect()

    connector.connect_async.assert_awaited_once_with(
        "project:region:db",
        "asyncpg",
        user="user",
        password="secret",
        db="test_db",
        ip_type="PRIVATE",
    )
