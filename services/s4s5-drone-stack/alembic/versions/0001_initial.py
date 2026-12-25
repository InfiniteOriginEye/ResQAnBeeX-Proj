"""Initial S4/S5 tables: drones, telemetry_events, dispatch_orders, mission_progress, consumer_dlq.

Revision ID: 0001
Revises:
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "drones",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("model", sa.String(length=64), nullable=False),
        sa.Column("base_id", sa.String(length=64), nullable=False),
        sa.Column("capabilities", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="idle"),
        sa.Column("registered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("idx_drones_base_status", "drones", ["base_id", "status"])

    op.create_table(
        "telemetry_events",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("drone_id", sa.String(length=64), nullable=False),
        sa.Column("mission_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("altitude_m", sa.Float(), nullable=False),
        sa.Column("battery_pct", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("sensor_data", sa.JSON(), nullable=False),
    )
    op.create_index("idx_telemetry_drone_ts", "telemetry_events", ["drone_id", "timestamp"])
    op.create_index("idx_telemetry_mission_ts", "telemetry_events", ["mission_id", "timestamp"])

    op.create_table(
        "dispatch_orders",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("mission_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("drone_ids", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recalled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recalled_reason", sa.Text(), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("mission_id", name="uq_dispatch_orders_mission_id"),
    )
    op.create_index("idx_dispatch_orders_status", "dispatch_orders", ["status"])

    op.create_table(
        "mission_progress",
        sa.Column("mission_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("dispatch_order_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("drones_expected", sa.Integer(), nullable=False),
        sa.Column("drones_arrived", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("drones_lost", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("pct_complete", sa.Float(), nullable=False, server_default="0"),
        sa.Column("current_eta_seconds", sa.Integer(), nullable=True),
        sa.Column("drone_states", sa.JSON(), nullable=False),
        sa.Column("last_published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "consumer_dlq",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("source_bus", sa.String(length=20), nullable=False),
        sa.Column("source_topic", sa.String(length=64), nullable=False),
        sa.Column("raw_message", sa.Text(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("idx_consumer_dlq_failed_at", "consumer_dlq", ["failed_at"])


def downgrade() -> None:
    op.drop_index("idx_consumer_dlq_failed_at", table_name="consumer_dlq")
    op.drop_table("consumer_dlq")
    op.drop_table("mission_progress")
    op.drop_index("idx_dispatch_orders_status", table_name="dispatch_orders")
    op.drop_table("dispatch_orders")
    op.drop_index("idx_telemetry_mission_ts", table_name="telemetry_events")
    op.drop_index("idx_telemetry_drone_ts", table_name="telemetry_events")
    op.drop_table("telemetry_events")
    op.drop_index("idx_drones_base_status", table_name="drones")
    op.drop_table("drones")
