import asyncio
import logging
from collections.abc import AsyncGenerator

from google.cloud.sql.connector import Connector
from sqlalchemy import URL
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings

logger = logging.getLogger(__name__)

connector: Connector | None = None
engine = None
async_session_maker: async_sessionmaker[AsyncSession] | None = None


async def init_db():
    """Initialize database connection. Call this on app startup."""
    global connector, engine, async_session_maker

    if settings.db_host:
        url = URL.create(
            "postgresql+asyncpg",
            username=settings.db_user,
            password=settings.db_pass,
            host=settings.db_host,
            database=settings.db_name,
        )
        get_connection = None
    else:
        instance = settings.cloud_sql_instance
        if not instance:
            raise RuntimeError("db_host or cloud_sql_instance must be configured")
        # Unlike SQLAlchemy, the connector forwards None to asyncpg, which
        # would pick up credentials from the environment or a password file.
        if settings.db_user is None or settings.db_pass is None:
            raise RuntimeError("db_user and db_pass must be configured for Cloud SQL")
        url = "postgresql+asyncpg://"
        loop = asyncio.get_running_loop()
        connector = Connector(loop=loop)

        async def get_connection():
            return await connector.connect_async(
                instance,
                "asyncpg",
                user=settings.db_user,
                password=settings.db_pass,
                db=settings.db_name,
                ip_type=settings.cloud_sql_ip_type,
            )

    engine = create_async_engine(
        url,
        async_creator=get_connection,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        pool_timeout=30,
        pool_recycle=1800,
    )

    async_session_maker = async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    return engine


async def close_db():
    """Close database connection. Call this on app shutdown."""
    global connector, engine
    if engine:
        await engine.dispose()
    if connector:
        await connector.close_async()


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    assert async_session_maker is not None, "init_db() must run first"
    async with async_session_maker() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
