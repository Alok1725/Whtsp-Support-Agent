"""Record whether each answer was supported by its sources.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Empty for older answers: they were never checked.
    op.add_column("answers", sa.Column("result", sa.Text(), nullable=True))
    op.add_column("answers", sa.Column("problem", sa.Text(), nullable=True))
    op.add_column("answers", sa.Column("evidence", postgresql.JSONB(), nullable=True))
    op.add_column("answers", sa.Column("attempts", sa.Integer(), server_default="1", nullable=False))
    op.alter_column("answers", "attempts", server_default=None)


def downgrade() -> None:
    for column in ("attempts", "evidence", "problem", "result"):
        op.drop_column("answers", column)
