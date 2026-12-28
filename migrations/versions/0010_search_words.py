"""Full-text search: the words of each chunk, kept up to date by PostgreSQL.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import TSVECTOR

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Also fills the column for the existing chunks. No new embeddings are needed.
    op.add_column(
        "chunks",
        sa.Column(
            "search_words",
            TSVECTOR(),
            sa.Computed(
                "to_tsvector('english'::regconfig, regexp_replace(content, "
                r"'\m([A-Za-z]{1,3})-([0-9]{1,3})\M', '\1\2', 'g'))",
                persisted=True,
            ),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_chunks_search_words", "chunks", ["search_words"], postgresql_using="gin"
    )


def downgrade() -> None:
    op.drop_index("ix_chunks_search_words", table_name="chunks")
    op.drop_column("chunks", "search_words")
