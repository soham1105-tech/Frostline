"""Add community_messages table for officer <-> citizen area communication.

Revision ID: 20261220_0010
Revises: 20261219_0009
Create Date: 2026-12-20 21:10:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20261220_0010"
down_revision: str | Sequence[str] | None = "20261219_0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "community_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "district_code",
            sa.String(length=32),
            sa.ForeignKey("districts.code", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "settlement_code",
            sa.String(length=40),
            sa.ForeignKey("settlements.code", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "sender_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sender_name", sa.String(length=160), nullable=False),
        sa.Column("sender_role", sa.String(length=32), nullable=False),
        sa.Column(
            "recipient_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("message_text", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_community_messages_district_code", "community_messages", ["district_code"])
    op.create_index(
        "ix_community_messages_settlement_code", "community_messages", ["settlement_code"]
    )
    op.create_index(
        "ix_community_messages_sender_user_id", "community_messages", ["sender_user_id"]
    )
    op.create_index(
        "ix_community_messages_recipient_user_id", "community_messages", ["recipient_user_id"]
    )
    op.create_index("ix_community_messages_created_at", "community_messages", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_community_messages_created_at", table_name="community_messages")
    op.drop_index("ix_community_messages_recipient_user_id", table_name="community_messages")
    op.drop_index("ix_community_messages_sender_user_id", table_name="community_messages")
    op.drop_index("ix_community_messages_settlement_code", table_name="community_messages")
    op.drop_index("ix_community_messages_district_code", table_name="community_messages")
    op.drop_table("community_messages")
