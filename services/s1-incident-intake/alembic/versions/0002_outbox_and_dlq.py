"""Create incident_outbox and incident_dlq tables for transactional outbox publishing.

Revision ID: 0002_outbox_and_dlq
Revises: 0001_create_incidents
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002_outbox_and_dlq"
down_revision: str | None = "0001_create_incidents"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "incident_outbox",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "incident_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("incidents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_incident_outbox_pending", "incident_outbox", ["published_at", "created_at"])
    op.create_index("ix_incident_outbox_incident_id", "incident_outbox", ["incident_id"])

    op.create_table(
        "incident_dlq",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "incident_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("incidents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_incident_dlq_failed_at", "incident_dlq", ["failed_at"])


def downgrade() -> None:
    op.drop_index("ix_incident_dlq_failed_at", table_name="incident_dlq")
    op.drop_table("incident_dlq")
    op.drop_index("ix_incident_outbox_incident_id", table_name="incident_outbox")
    op.drop_index("ix_incident_outbox_pending", table_name="incident_outbox")
    op.drop_table("incident_outbox")
