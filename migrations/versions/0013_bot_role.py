"""Give the bot a database user of its own, with only the rights it needs.

A new table needs its own GRANT in the migration that creates it.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-31
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Users belong to the whole server, not to one database, so it may exist already.
    op.execute("""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'support_app') THEN
                CREATE ROLE support_app;
            END IF;
        END $$
    """)
    # Without a password nobody can log in over the network. scripts.migrate sets it.
    op.execute(
        "ALTER ROLE support_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"
    )
    op.execute("GRANT USAGE ON SCHEMA public TO support_app")
    op.execute("GRANT SELECT ON documents, chunks TO support_app")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE"
        " ON inbound_messages, message_deliveries, escalations TO support_app"
    )
    # Deleted only together with their message (ON DELETE CASCADE), which needs no right.
    op.execute("GRANT SELECT, INSERT, UPDATE ON answers TO support_app")


def downgrade() -> None:
    # The user stays: another database on the same server may use it.
    op.execute("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM support_app")
    op.execute("REVOKE ALL ON SCHEMA public FROM support_app")
