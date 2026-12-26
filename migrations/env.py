"""How Alembic connects and what it compares against."""

import asyncio
import logging

from alembic import context
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.database.models import Base

# Does nothing if logging is already configured (as under pytest).
logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")


def run(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


async def main() -> None:
    # Tests pass their own URL; the command line uses the app's settings.
    url = context.config.attributes.get("url") or Settings().database_url
    if url is None:
        raise SystemExit("POSTGRES_PASSWORD is not set. Add it to .env (see .env.example).")
    engine = create_async_engine(url, poolclass=NullPool)
    async with engine.connect() as connection:
        await connection.run_sync(run)
    await engine.dispose()


asyncio.run(main())
