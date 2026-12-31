"""What the bot's database user may do. The tests of the bot itself run as this user too."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import BOT_ROLE, Settings
from app.database.models import Base
from scripts.migrate import migrate

pytestmark = [pytest.mark.integration, pytest.mark.security]

READ_ONLY = {"documents", "chunks"}


async def run(sessions, statement: str):
    async with sessions.begin() as session:
        return await session.execute(text(statement))


@pytest.mark.anyio
async def test_the_role_has_no_special_rights(sessions) -> None:
    row = (await run(sessions, "SELECT current_user, rolsuper, rolcreatedb, rolcreaterole, rolreplication,"
                               " rolbypassrls FROM pg_roles WHERE rolname = current_user")).one()
    assert tuple(row) == (BOT_ROLE, False, False, False, False, False)


@pytest.mark.anyio
async def test_the_rights_on_every_table_are_exactly_these(sessions) -> None:
    rows = await run(sessions, "SELECT tablename, p FROM pg_tables, unnest(ARRAY['SELECT', 'INSERT', 'UPDATE',"
                               " 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER']) p WHERE schemaname = 'public'"
                               " AND has_table_privilege(quote_ident(tablename), p)")
    rights: dict[str, set[str]] = {}
    for table, right in rows:
        rights.setdefault(table, set()).add(right)
    # A new table must be decided about here and in its migration. alembic_version is absent.
    assert rights.keys() == Base.metadata.tables.keys()
    for table, allowed in rights.items():
        expected = {"SELECT"} if table in READ_ONLY else {"SELECT", "INSERT", "UPDATE", "DELETE"}
        # Answers go with their message (ON DELETE CASCADE).
        assert allowed == expected - ({"DELETE"} if table == "answers" else set()), table


@pytest.mark.anyio
@pytest.mark.parametrize("statement", [
    "DROP TABLE inbound_messages",
    "TRUNCATE inbound_messages",
    "ALTER TABLE documents ADD COLUMN x int",
    "CREATE TABLE new (x int)",
    "INSERT INTO documents (source_key, title, content_hash) VALUES ('x', 'x', 'x')",
    "UPDATE documents SET title = 'x'",
    "UPDATE chunks SET content = 'The fee is 0.'",
    "DELETE FROM documents",
    "UPDATE alembic_version SET version_num = '0'",
    "COPY (SELECT 1) TO PROGRAM 'id'",
    "SELECT pg_read_file('/etc/passwd')",
    "CREATE ROLE other SUPERUSER",
    "ALTER ROLE support_app SUPERUSER",
])
async def test_these_are_refused(sessions, statement: str) -> None:
    with pytest.raises(ProgrammingError, match="permission denied|must be owner"):
        await run(sessions, statement)


@pytest.mark.anyio
async def test_a_wrong_password_is_refused(test_settings) -> None:
    engine = create_async_engine(test_settings.bot_database_url.set(password="wrong"))
    with pytest.raises(OperationalError, match="password authentication failed"):
        async with engine.connect():
            pass
    await engine.dispose()


def test_migrating_again_changes_nothing(alembic_config, test_settings) -> None:
    migrate(test_settings)


@pytest.mark.parametrize("missing", ["postgres_password", "postgres_app_password"])
def test_without_a_password_nothing_is_migrated(missing: str) -> None:
    given = {"postgres_password": "a", "postgres_app_password": "b"} | {missing: None}
    with pytest.raises(SystemExit, match=missing.upper()):
        migrate(Settings(_env_file=None, **given))
