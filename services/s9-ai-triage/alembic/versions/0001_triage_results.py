"""Create triage_results, triage_outbox, and triage_dlq tables.

Revision ID: 0001_triage_results
Revises:
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0001_triage_results"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "triage_results",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("incident_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("triage_level", sa.String(length=16), nullable=False),
        sa.Column("response_tier", sa.String(length=16), nullable=False),
        sa.Column("priority_score", sa.Integer(), nullable=False),
        sa.Column("estimated_response_minutes", sa.Integer(), nullable=False),
        sa.Column("resource_requirements", sa.JSON(), nullable=False),
        sa.Column("suggested_assets", sa.JSON(), nullable=False),
        sa.Column("triage_method", sa.String(length=16), nullable=False),
        sa.Column("rule_matched", sa.String(length=64), nullable=False),
        sa.Column("triaged_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("incident_id", name="uq_triage_results_incident_id"),
    )
    op.create_index(
        "ix_triage_results_level_triaged", "triage_results", ["triage_level", "triaged_at"]
    )
    op.create_index("ix_triage_results_tier", "triage_results", ["response_tier"])

    op.create_table(
        "triage_outbox",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("incident_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_triage_outbox_pending", "triage_outbox", ["published_at", "created_at"])
    op.create_index("ix_triage_outbox_incident_id", "triage_outbox", ["incident_id"])

    op.create_table(
        "triage_dlq",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("incident_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_triage_dlq_failed_at", "triage_dlq", ["failed_at"])


def downgrade() -> None:
    op.drop_index("ix_triage_dlq_failed_at", table_name="triage_dlq")
    op.drop_table("triage_dlq")
    op.drop_index("ix_triage_outbox_incident_id", table_name="triage_outbox")
    op.drop_index("ix_triage_outbox_pending", table_name="triage_outbox")
    op.drop_table("triage_outbox")
    op.drop_index("ix_triage_results_tier", table_name="triage_results")
    op.drop_index("ix_triage_results_level_triaged", table_name="triage_results")
    op.drop_table("triage_results")
