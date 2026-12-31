"""A throwaway test database in the Docker PostgreSQL, built by the migrations.

Skips when the database isn't running. A wrong password is a failure, not a skip.
"""

import asyncio
from collections.abc import AsyncIterator

import asyncpg
import pytest
from alembic.config import Config
from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from scripts.migrate import migrate


@pytest.fixture(scope="session")
def test_settings() -> Settings:
    settings = Settings()
    if settings.postgres_password is None or settings.postgres_app_password is None:
        pytest.skip("POSTGRES_PASSWORD or POSTGRES_APP_PASSWORD is not set")
    # Always a separate database: the tests drop and recreate it. Never the
    # developer's real senders: a test must not message anyone
    # or use up the Gemini quota.
    return settings.model_copy(
        update={
            "postgres_db": f"{settings.postgres_db}_test",
            "whatsapp_sender": "mock",
            "whatsapp_access_token": None,
            "telegram_bot_token": None,
            "gemini_api_key": None,
            "admin_api_key": None,
        }
    )


async def recreate_database(url: URL) -> None:
    connection = await asyncpg.connect(
        host=url.host, port=url.port, user=url.username, password=url.password,
        database="postgres", timeout=3,
    )
    try:
        await connection.execute(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)')
        await connection.execute(f'CREATE DATABASE "{url.database}"')
    finally:
        await connection.close()


@pytest.fixture(scope="session")
def alembic_config(test_settings: Settings) -> Config:
    """Point Alembic at the test database and migrate it to the latest version."""
    try:
        asyncio.run(recreate_database(test_settings.database_url))
    except (OSError, TimeoutError) as error:
        pytest.skip(f"PostgreSQL is not reachable ({type(error).__name__}): docker compose up -d --wait db")
    migrate(test_settings)
    config = Config("alembic.ini")
    config.attributes["url"] = test_settings.database_url
    return config


@pytest.fixture
async def owner_sessions(alembic_config) -> AsyncIterator[async_sessionmaker]:
    """Emptied tables and all rights, as for the commands that load documents."""
    engine = create_async_engine(alembic_config.attributes["url"])
    async with engine.begin() as connection:
        await connection.execute(text(
            "TRUNCATE inbound_messages, message_deliveries, answers, escalations, documents, chunks"
        ))
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def sessions(owner_sessions, test_settings: Settings) -> AsyncIterator[async_sessionmaker]:
    """The same tables with the rights of the bot, so that every test of the bot checks them."""
    engine = create_async_engine(test_settings.bot_database_url)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def session(alembic_config: Config) -> AsyncIterator[AsyncSession]:
    """A session whose changes are all rolled back after the test."""
    engine = create_async_engine(alembic_config.attributes["url"], poolclass=NullPool)
    async with engine.connect() as connection:
        transaction = await connection.begin()
        async with AsyncSession(connection, join_transaction_mode="create_savepoint") as db:
            yield db
        await transaction.rollback()
    await engine.dispose()
