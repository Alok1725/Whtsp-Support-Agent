"""Create the inbound_messages table (the WhatsApp inbox).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "inbound_messages",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("whatsapp_message_id", sa.Text(), nullable=False),
        sa.Column("sender_user_id", sa.Text(), nullable=True),
        sa.Column("sender_phone", sa.Text(), nullable=True),
        sa.Column("message_type", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("status", sa.Text(), server_default="received", nullable=False),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reply_text", sa.Text(), nullable=True),
        sa.Column("reply_message_id", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_inbound_messages"),
        sa.UniqueConstraint("whatsapp_message_id", name="uq_inbound_messages_whatsapp_message_id"),
        sa.CheckConstraint(
            "sender_user_id IS NOT NULL OR sender_phone IS NOT NULL",
            name=op.f("ck_inbound_messages_has_sender"),
        ),
        sa.CheckConstraint(
            "status IN ('received', 'processing', 'answered', 'ignored', 'failed')",
            name=op.f("ck_inbound_messages_known_status"),
        ),
    )


def downgrade() -> None:
    op.drop_table("inbound_messages")
