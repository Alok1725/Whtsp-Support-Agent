"""Record why a reply failed, and what became of the replies Meta accepted.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("inbound_messages", sa.Column("failure_code", sa.Integer(), nullable=True))
    op.add_column("inbound_messages", sa.Column("failure_reason", sa.Text(), nullable=True))
    op.create_table(
        "message_deliveries",
        sa.Column("whatsapp_message_id", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("status_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("error_code", sa.Integer(), nullable=True),
        sa.Column("error_detail", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("whatsapp_message_id", name="pk_message_deliveries"),
        sa.CheckConstraint(
            "status IN ('sent', 'delivered', 'read', 'failed')",
            name=op.f("ck_message_deliveries_known_status"),
        ),
    )


def downgrade() -> None:
    op.drop_table("message_deliveries")
    op.drop_column("inbound_messages", "failure_reason")
    op.drop_column("inbound_messages", "failure_code")
