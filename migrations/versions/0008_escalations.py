"""Cases for the staff, and which messages were answered with an offer of a human.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "escalations",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("inbound_message_id", sa.BigInteger(), nullable=False),
        sa.Column("channel", sa.Text(), nullable=False),
        sa.Column("sender", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="open", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reply_text", sa.Text(), nullable=True),
        sa.Column("reply_message_id", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('open', 'sending', 'resolved')", name=op.f("ck_escalations_known_status")
        ),
        sa.CheckConstraint(
            "reason IN ('user_request', 'unconfirmed')", name=op.f("ck_escalations_known_reason")
        ),
        sa.ForeignKeyConstraint(
            ["inbound_message_id"],
            ["inbound_messages.id"],
            name=op.f("fk_escalations_inbound_message_id_inbound_messages"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_escalations")),
        sa.UniqueConstraint("inbound_message_id", name=op.f("uq_escalations_inbound_message_id")),
    )
    op.create_index(
        "uq_escalations_unfinished",
        "escalations",
        ["channel", "sender"],
        unique=True,
        postgresql_where=sa.text("status <> 'resolved'"),
    )
    op.add_column(
        "inbound_messages",
        sa.Column("human_offered", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("inbound_messages", "human_offered")
    op.drop_table("escalations")
