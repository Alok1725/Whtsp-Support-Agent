"""Remember which messages were refused because of a limit.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("inbound_messages", sa.Column("limited", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("known_limit"), "inbound_messages", "limited IN ('minute', 'user_day', 'bot_day')"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("known_limit"), "inbound_messages", type_="check")
    op.drop_column("inbound_messages", "limited")
