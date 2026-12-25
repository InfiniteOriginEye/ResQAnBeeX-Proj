"""Initial S10 schema: raw_events, rollups, sla_snapshots, and consumer_dlq.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-25 00:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "raw_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("event_type", sa.String(50), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.UniqueConstraint("event_type", "event_id", name="uq_raw_events_type_id"),
    )
    op.create_index("idx_raw_events_type_occurred", "raw_events", ["event_type", "occurred_at"])

    op.create_table(
        "incident_rollups_hourly",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("hour_bucket", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("incident_count", sa.Integer(), nullable=False),
        sa.UniqueConstraint("hour_bucket", "source", "severity", name="uq_incident_rollups_hourly"),
    )

    op.create_table(
        "mission_rollups_daily",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("day_bucket", sa.Date(), nullable=False),
        sa.Column("base_id", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("mission_count", sa.Integer(), nullable=False),
        sa.UniqueConstraint("day_bucket", "base_id", "status", name="uq_mission_rollups_daily"),
    )

    op.create_table(
        "triage_rollups_daily",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("day_bucket", sa.Date(), nullable=False),
        sa.Column("triage_method", sa.String(20), nullable=False),
        sa.Column("triage_level", sa.String(16), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.UniqueConstraint(
            "day_bucket", "triage_method", "triage_level", name="uq_triage_rollups_daily"
        ),
    )

    op.create_table(
        "sla_snapshots",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("metric_name", sa.String(50), nullable=False),
        sa.Column("metric_value", sa.Float(), nullable=False),
        sa.Column("sample_size", sa.Integer(), nullable=False),
    )
    op.create_index(
        "idx_sla_snapshots_metric_computed", "sla_snapshots", ["metric_name", "computed_at"]
    )

    op.create_table(
        "consumer_dlq",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("source_bus", sa.String(20), nullable=False),
        sa.Column("source_topic", sa.String(64), nullable=False),
        sa.Column("raw_message", sa.Text(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("idx_consumer_dlq_failed_at", "consumer_dlq", ["failed_at"])


def downgrade() -> None:
    op.drop_table("consumer_dlq")
    op.drop_table("sla_snapshots")
    op.drop_table("triage_rollups_daily")
    op.drop_table("mission_rollups_daily")
    op.drop_table("incident_rollups_hourly")
    op.drop_table("raw_events")
