"""Detect changed documents, and record how each answer was made.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # An empty hash matches nothing, so older documents are ingested again.
    op.add_column("documents", sa.Column("content_hash", sa.Text(), server_default="", nullable=False))
    op.alter_column("documents", "content_hash", server_default=None)
    op.create_table(
        "answers",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("inbound_message_id", sa.BigInteger(), nullable=False),
        sa.Column("found", sa.Boolean(), nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("passages", postgresql.JSONB(), nullable=False),
        sa.Column("chat_model", sa.Text(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("thought_tokens", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_answers"),
        sa.ForeignKeyConstraint(
            ["inbound_message_id"],
            ["inbound_messages.id"],
            name="fk_answers_inbound_message_id_inbound_messages",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_answers_inbound_message_id", "answers", ["inbound_message_id"])


def downgrade() -> None:
    op.drop_table("answers")
    op.drop_column("documents", "content_hash")
