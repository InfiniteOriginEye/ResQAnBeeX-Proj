"""Create missions, drone_reservations (with partial unique index), swarm_outbox, swarm_dlq.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-25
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
        "missions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("dispatch_decision_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("incident_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("triage_result_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("outcome_reason", sa.String(length=64), nullable=True),
        sa.Column("nearest_base", sa.String(length=64), nullable=True),
        sa.Column("waypoints", sa.JSON(), nullable=True),
        sa.Column("assignments", sa.JSON(), nullable=True),
        sa.Column("estimated_arrival_seconds", sa.Integer(), nullable=True),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("dispatch_decision_id", name="uq_missions_dispatch_decision_id"),
    )
    op.create_index("ix_missions_incident_id", "missions", ["incident_id"])
    op.create_index("ix_missions_triage_result_id", "missions", ["triage_result_id"])
    op.create_index("ix_missions_status_created", "missions", ["status", "created_at"])

    op.create_table(
        "drone_reservations",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("mission_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("base_id", sa.String(length=64), nullable=False),
        sa.Column("unit_type", sa.String(length=32), nullable=False),
        sa.Column("unit_subtype", sa.String(length=64), nullable=False),
        sa.Column("unit_index", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("reserved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_drone_reservations_mission_id", "drone_reservations", ["mission_id"])
    op.create_index(
        "uq_reserved_unit",
        "drone_reservations",
        ["base_id", "unit_type", "unit_subtype", "unit_index"],
        unique=True,
        postgresql_where=sa.text("status = 'reserved'"),
        sqlite_where=sa.text("status = 'reserved'"),
    )

    op.create_table(
        "swarm_outbox",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("mission_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("incident_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("topic", sa.String(length=64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_swarm_outbox_pending", "swarm_outbox", ["published_at", "created_at"])
    op.create_index("ix_swarm_outbox_mission_id", "swarm_outbox", ["mission_id"])
    op.create_index("ix_swarm_outbox_incident_id", "swarm_outbox", ["incident_id"])

    op.create_table(
        "swarm_dlq",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("mission_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("incident_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("topic", sa.String(length=64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_swarm_dlq_failed_at", "swarm_dlq", ["failed_at"])


def downgrade() -> None:
    op.drop_index("ix_swarm_dlq_failed_at", table_name="swarm_dlq")
    op.drop_table("swarm_dlq")
    op.drop_index("ix_swarm_outbox_incident_id", table_name="swarm_outbox")
    op.drop_index("ix_swarm_outbox_mission_id", table_name="swarm_outbox")
    op.drop_index("ix_swarm_outbox_pending", table_name="swarm_outbox")
    op.drop_table("swarm_outbox")
    op.drop_index("uq_reserved_unit", table_name="drone_reservations")
    op.drop_index("ix_drone_reservations_mission_id", table_name="drone_reservations")
    op.drop_table("drone_reservations")
    op.drop_index("ix_missions_status_created", table_name="missions")
    op.drop_index("ix_missions_triage_result_id", table_name="missions")
    op.drop_index("ix_missions_incident_id", table_name="missions")
    op.drop_table("missions")
