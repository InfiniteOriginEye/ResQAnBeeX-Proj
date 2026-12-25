"""Add reserved_quantity to resource_inventory and create fleet_state_processed.

Revision ID: 0002_fleet_sync
Revises: 0001_initial
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002_fleet_sync"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "resource_inventory",
        sa.Column("reserved_quantity", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index(
        "ix_resource_inventory_lookup",
        "resource_inventory",
        ["base_id", "resource_type", "resource_subtype"],
    )

    op.create_table(
        "fleet_state_processed",
        sa.Column("event_id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("base_id", sa.String(length=64), nullable=False),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_fleet_state_processed_base_id", "fleet_state_processed", ["base_id"])
    op.create_index(
        "ix_fleet_state_processed_assigned_at", "fleet_state_processed", ["assigned_at"]
    )
    op.create_index("ix_fleet_state_processed_is_current", "fleet_state_processed", ["is_current"])
    op.create_index(
        "uq_current_fleet_state",
        "fleet_state_processed",
        ["base_id"],
        unique=True,
        postgresql_where=sa.text("is_current = true"),
        sqlite_where=sa.text("is_current = 1"),
    )


def downgrade() -> None:
    op.drop_index("uq_current_fleet_state", table_name="fleet_state_processed")
    op.drop_index("ix_fleet_state_processed_is_current", table_name="fleet_state_processed")
    op.drop_index("ix_fleet_state_processed_assigned_at", table_name="fleet_state_processed")
    op.drop_index("ix_fleet_state_processed_base_id", table_name="fleet_state_processed")
    op.drop_table("fleet_state_processed")
    op.drop_index("ix_resource_inventory_lookup", table_name="resource_inventory")
    op.drop_column("resource_inventory", "reserved_quantity")
