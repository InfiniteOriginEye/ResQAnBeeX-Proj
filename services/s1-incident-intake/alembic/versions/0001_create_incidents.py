"""Create incidents table with idempotent (source, source_event_id) unique constraint.

Revision ID: 0001_create_incidents
Revises:
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0001_create_incidents"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "incidents",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("source_event_id", sa.String(length=128), nullable=False),
        sa.Column("channel", sa.String(length=64), nullable=False),
        sa.Column("incident_type", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("original_severity", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=256), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("geohash", sa.String(length=12), nullable=False),
        sa.Column("is_recent", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source", "source_event_id", name="uq_incidents_source_event_id"),
    )
    op.create_index("ix_incidents_severity_occurred", "incidents", ["severity", "occurred_at"])
    op.create_index("ix_incidents_type_source", "incidents", ["incident_type", "source"])
    op.create_index("ix_incidents_geohash", "incidents", ["geohash"])


def downgrade() -> None:
    op.drop_index("ix_incidents_geohash", table_name="incidents")
    op.drop_index("ix_incidents_type_source", table_name="incidents")
    op.drop_index("ix_incidents_severity_occurred", table_name="incidents")
    op.drop_table("incidents")
