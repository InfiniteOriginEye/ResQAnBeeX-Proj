"""Create S6 resource, hazard, dispatch decision, outbox, and DLQ tables.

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
        "resource_inventory",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("base_id", sa.String(length=64), nullable=False),
        sa.Column("base_name", sa.String(length=128), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("resource_type", sa.String(length=32), nullable=False),
        sa.Column("resource_subtype", sa.String(length=64), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("availability", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_resource_inventory_base_id", "resource_inventory", ["base_id"])
    op.create_index("ix_resource_inventory_availability", "resource_inventory", ["availability"])

    op.create_table(
        "active_hazards",
        sa.Column("id", sa.String(length=64), primary_key=True, nullable=False),
        sa.Column("hazard_type", sa.String(length=32), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("radius_km", sa.Float(), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expected_end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "dispatch_decisions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("incident_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("triage_result_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("reasons", sa.JSON(), nullable=False),
        sa.Column("recommended_assets", sa.JSON(), nullable=False),
        sa.Column("nearest_base", sa.String(length=64), nullable=True),
        sa.Column("distance_km", sa.Float(), nullable=True),
        sa.Column("hazards_considered", sa.JSON(), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("incident_id", name="uq_dispatch_decisions_incident_id"),
        sa.UniqueConstraint("triage_result_id", name="uq_dispatch_decisions_triage_result_id"),
    )
    op.create_index(
        "ix_dispatch_decisions_decision_decided",
        "dispatch_decisions",
        ["decision", "decided_at"],
    )

    op.create_table(
        "integration_outbox",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("dispatch_decision_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("incident_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("topic", sa.String(length=64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_integration_outbox_pending",
        "integration_outbox",
        ["published_at", "created_at"],
    )
    op.create_index(
        "ix_integration_outbox_decision_id",
        "integration_outbox",
        ["dispatch_decision_id"],
    )
    op.create_index("ix_integration_outbox_incident_id", "integration_outbox", ["incident_id"])

    op.create_table(
        "integration_dlq",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("dispatch_decision_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("incident_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("topic", sa.String(length=64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_integration_dlq_failed_at", "integration_dlq", ["failed_at"])


def downgrade() -> None:
    op.drop_index("ix_integration_dlq_failed_at", table_name="integration_dlq")
    op.drop_table("integration_dlq")
    op.drop_index("ix_integration_outbox_incident_id", table_name="integration_outbox")
    op.drop_index("ix_integration_outbox_decision_id", table_name="integration_outbox")
    op.drop_index("ix_integration_outbox_pending", table_name="integration_outbox")
    op.drop_table("integration_outbox")
    op.drop_index("ix_dispatch_decisions_decision_decided", table_name="dispatch_decisions")
    op.drop_table("dispatch_decisions")
    op.drop_table("active_hazards")
    op.drop_index("ix_resource_inventory_availability", table_name="resource_inventory")
    op.drop_index("ix_resource_inventory_base_id", table_name="resource_inventory")
    op.drop_table("resource_inventory")
