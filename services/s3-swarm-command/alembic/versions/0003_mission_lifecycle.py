"""Add completed_at, aborted_at, completion_reason, abort_reason columns to missions.

Revision ID: 0003_mission_lifecycle
Revises: 0002_outbox_partition_key
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003_mission_lifecycle"
down_revision: str | None = "0002_outbox_partition_key"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("missions", sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("missions", sa.Column("aborted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("missions", sa.Column("completion_reason", sa.String(length=200), nullable=True))
    op.add_column("missions", sa.Column("abort_reason", sa.String(length=200), nullable=True))


def downgrade() -> None:
    op.drop_column("missions", "abort_reason")
    op.drop_column("missions", "completion_reason")
    op.drop_column("missions", "aborted_at")
    op.drop_column("missions", "completed_at")
