"""Let the inbox hold messages from more than one chat channel.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "inbound_messages"


def upgrade() -> None:
    # Every existing message came from WhatsApp. New ones must name their channel.
    op.add_column(TABLE, sa.Column("channel", sa.Text(), server_default="whatsapp", nullable=False))
    op.alter_column(TABLE, "channel", server_default=None)
    op.create_check_constraint(
        op.f("ck_inbound_messages_known_channel"), TABLE, "channel IN ('whatsapp', 'telegram')"
    )
    op.drop_constraint("uq_inbound_messages_whatsapp_message_id", TABLE, type_="unique")
    op.alter_column(TABLE, "whatsapp_message_id", new_column_name="external_message_id")
    op.create_unique_constraint(
        "uq_inbound_messages_channel_external_message_id", TABLE, ["channel", "external_message_id"]
    )


def downgrade() -> None:
    # Keeps Telegram rows, although the old code would take them for WhatsApp's.
    op.drop_constraint("uq_inbound_messages_channel_external_message_id", TABLE, type_="unique")
    op.alter_column(TABLE, "external_message_id", new_column_name="whatsapp_message_id")
    op.create_unique_constraint(
        "uq_inbound_messages_whatsapp_message_id", TABLE, ["whatsapp_message_id"]
    )
    op.drop_constraint(op.f("ck_inbound_messages_known_channel"), TABLE, type_="check")
    op.drop_column(TABLE, "channel")
