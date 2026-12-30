"""The connection pool."""

from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

CONNECT_TIMEOUT_SECONDS = 5
QUERY_TIMEOUT_SECONDS = 10


def create_database_engine(url: URL) -> AsyncEngine:
    """Build the engine. No connection is opened until one is first needed."""
    return create_async_engine(
        url,
        pool_size=5,  # Connections kept open for reuse.
        max_overflow=5,  # Extra ones allowed during a burst.
        pool_timeout=CONNECT_TIMEOUT_SECONDS,  # Wait for a free connection.
        pool_pre_ping=True,  # Replace a connection the database has dropped.
        hide_parameters=True,  # Errors must not repeat what users wrote.
        connect_args={
            "timeout": CONNECT_TIMEOUT_SECONDS,
            "command_timeout": QUERY_TIMEOUT_SECONDS,
        },
    )


async def check_database(engine: AsyncEngine) -> None:
    """Raise if the database cannot run a trivial query."""
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))
