"""Add nullable ml_confidence column to triage_results.

Revision ID: 0002_ml_confidence
Revises: 0001_triage_results
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002_ml_confidence"
down_revision: str | None = "0001_triage_results"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("triage_results", sa.Column("ml_confidence", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("triage_results", "ml_confidence")
