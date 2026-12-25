"""Initial S2 schema: review_requests, review_actions, review_outbox, review_dlq, consumer_dlq.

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
        "review_requests",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("incident_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("triage_result_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("incident_title", sa.String(256), nullable=False, server_default=""),
        sa.Column("incident_description", sa.Text(), nullable=False, server_default=""),
        sa.Column("incident_type", sa.String(64), nullable=False, server_default=""),
        sa.Column("severity", sa.String(16), nullable=False, server_default="low"),
        sa.Column("city", sa.String(64), nullable=False, server_default=""),
        sa.Column("triage_level", sa.String(16), nullable=False, server_default="LOW"),
        sa.Column("response_tier", sa.String(32), nullable=False, server_default="district"),
        sa.Column("priority_score", sa.Integer(), nullable=False, server_default="50"),
        sa.Column("triage_method", sa.String(16), nullable=False, server_default="rules"),
        sa.Column("ml_confidence", sa.Float(), nullable=True),
        sa.Column("triage_snapshot", sa.JSON(), nullable=False),
        sa.Column("approved_by_role", sa.String(32), nullable=True),
        sa.Column("approval_method", sa.String(16), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("escalation_target", sa.String(32), nullable=True),
        sa.Column("escalation_reason", sa.Text(), nullable=True),
        sa.Column("sla_deadline_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("triaged_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("triage_result_id", name="uq_review_requests_triage_result_id"),
    )
    op.create_index("ix_review_requests_incident_id", "review_requests", ["incident_id"])
    op.create_index("ix_review_requests_status_deadline", "review_requests", ["status", "sla_deadline_at"])

    op.create_table(
        "review_actions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "review_request_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("review_requests.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("incident_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("actor_role", sa.String(32), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_review_actions_incident_created", "review_actions", ["incident_id", "created_at"])

    op.create_table(
        "review_outbox",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("review_request_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("incident_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("topic", sa.String(64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("review_request_id", "topic", name="uq_review_outbox_request_topic"),
    )
    op.create_index("ix_review_outbox_pending", "review_outbox", ["published_at", "created_at"])

    op.create_table(
        "review_dlq",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("review_request_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("incident_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("topic", sa.String(64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_review_dlq_failed_at", "review_dlq", ["failed_at"])

    op.create_table(
        "consumer_dlq",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("source_bus", sa.String(16), nullable=False),
        sa.Column("source_topic", sa.String(64), nullable=False),
        sa.Column("raw_message", sa.Text(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_consumer_dlq_failed_at", "consumer_dlq", ["failed_at"])


def downgrade() -> None:
    op.drop_table("consumer_dlq")
    op.drop_table("review_dlq")
    op.drop_table("review_outbox")
    op.drop_table("review_actions")
    op.drop_table("review_requests")
