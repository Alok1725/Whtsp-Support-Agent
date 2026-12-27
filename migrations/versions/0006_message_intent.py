"""Store what kind of message each one was.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Older messages were never classified, so theirs stays empty.
    op.add_column("inbound_messages", sa.Column("intent", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("inbound_messages", "intent")
