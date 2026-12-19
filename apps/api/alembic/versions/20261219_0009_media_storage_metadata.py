"""Stage 2: Persist media storage backend metadata (local vs private S3 SSE-KMS) on visual_reports.

Revision ID: 20261219_0009
Revises: 20261219_0008
Create Date: 2026-12-19 20:15:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261219_0009"
down_revision: str | Sequence[str] | None = "20261219_0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "visual_reports",
        sa.Column(
            "image_storage_backend",
            sa.String(length=16),
            nullable=False,
            server_default="local",
        ),
    )
    op.add_column(
        "visual_reports",
        sa.Column("image_storage_bucket", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "visual_reports",
        sa.Column("image_kms_key_id", sa.String(length=256), nullable=True),
    )
    op.create_check_constraint(
        "ck_visual_reports_storage_backend",
        "visual_reports",
        "image_storage_backend IN ('local', 's3')",
    )
    op.create_index(
        "ix_visual_reports_storage_backend",
        "visual_reports",
        ["image_storage_backend"],
    )


def downgrade() -> None:
    op.drop_index("ix_visual_reports_storage_backend", table_name="visual_reports")
    op.drop_constraint(
        "ck_visual_reports_storage_backend", "visual_reports", type_="check"
    )
    op.drop_column("visual_reports", "image_kms_key_id")
    op.drop_column("visual_reports", "image_storage_bucket")
    op.drop_column("visual_reports", "image_storage_backend")
