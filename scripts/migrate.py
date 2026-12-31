"""Bring the tables up to date and set the password of the bot's database user.

    python -m scripts.migrate

Safe to repeat: `docker compose up` runs it before every start of the bot. So to change
the bot's password, change POSTGRES_APP_PASSWORD in .env and start again.
"""

import asyncio

import asyncpg
from alembic import command
from alembic.config import Config
from sqlalchemy import URL

from app.core.config import BOT_ROLE, Settings


def migrate(settings: Settings) -> None:
    for name in ("postgres_password", "postgres_app_password"):
        if getattr(settings, name) is None:
            raise SystemExit(f"{name.upper()} is not set. Add it to .env (see .env.example).")
    config = Config("alembic.ini")
    config.attributes["url"] = settings.database_url
    command.upgrade(config, "head")  # Migration 0013 creates the user, without a password.
    password = settings.postgres_app_password.get_secret_value()
    asyncio.run(_set_password(settings.database_url, password))


async def _set_password(owner: URL, password: str) -> None:
    # asyncpg directly: SQLAlchemy would repeat the statement, with the password, in an error.
    connection = await asyncpg.connect(
        host=owner.host, port=owner.port, user=owner.username, password=owner.password,
        database=owner.database, timeout=10,
    )
    try:
        # ALTER ROLE takes no parameters, so PostgreSQL itself does the quoting.
        statement = await connection.fetchval(
            "SELECT format('ALTER ROLE %I PASSWORD %L', $1::text, $2::text)", BOT_ROLE, password
        )
        await connection.execute(statement)
    finally:
        await connection.close()


if __name__ == "__main__":
    migrate(Settings())
