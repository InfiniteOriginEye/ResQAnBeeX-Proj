"""Add source column to fleet_state_processed to distinguish event vs bootstrap.

Revision ID: 0003_fleet_state_source
Revises: 0002_fleet_sync
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003_fleet_state_source"
down_revision: str | None = "0002_fleet_sync"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "fleet_state_processed",
        sa.Column("source", sa.String(length=20), nullable=False, server_default="event"),
    )


def downgrade() -> None:
    op.drop_column("fleet_state_processed", "source")
