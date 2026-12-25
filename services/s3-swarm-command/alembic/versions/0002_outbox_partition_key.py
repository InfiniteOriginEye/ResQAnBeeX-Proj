"""Add explicit partition_key column to swarm_outbox and swarm_dlq.

Revision ID: 0002_outbox_partition_key
Revises: 0001_initial
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002_outbox_partition_key"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("swarm_outbox", sa.Column("partition_key", sa.String(length=128), nullable=True))
    op.add_column("swarm_dlq", sa.Column("partition_key", sa.String(length=128), nullable=True))


def downgrade() -> None:
    op.drop_column("swarm_dlq", "partition_key")
    op.drop_column("swarm_outbox", "partition_key")
