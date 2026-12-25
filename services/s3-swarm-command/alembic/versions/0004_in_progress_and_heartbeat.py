"""Add in_progress_at and last_touched_at columns + partial index to missions.

Revision ID: 0004_in_progress_and_heartbeat
Revises: 0003_mission_lifecycle
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004_in_progress_and_heartbeat"
down_revision: str | None = "0003_mission_lifecycle"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "missions",
        sa.Column("in_progress_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "missions",
        sa.Column("last_touched_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "idx_missions_in_progress_last_touched",
        "missions",
        ["status", "last_touched_at"],
        postgresql_where=sa.text("status = 'in_progress'"),
        sqlite_where=sa.text("status = 'in_progress'"),
    )


def downgrade() -> None:
    op.drop_index("idx_missions_in_progress_last_touched", table_name="missions")
    op.drop_column("missions", "last_touched_at")
    op.drop_column("missions", "in_progress_at")
