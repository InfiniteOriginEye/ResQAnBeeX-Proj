"""SQLAlchemy 2.0 ORM models for S9 Triage Results, Outbox, and DLQ."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Float, Index, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


class TriageResult(Base):
    """Persisted triage decision for an S1 incident (soft FK via incident_id)."""

    __tablename__ = "triage_results"
    __table_args__ = (
        UniqueConstraint("incident_id", name="uq_triage_results_incident_id"),
        Index("ix_triage_results_level_triaged", "triage_level", "triaged_at"),
        Index("ix_triage_results_tier", "response_tier"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    incident_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    triage_level: Mapped[str] = mapped_column(String(16), nullable=False)
    response_tier: Mapped[str] = mapped_column(String(16), nullable=False)
    priority_score: Mapped[int] = mapped_column(Integer, nullable=False)
    estimated_response_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    resource_requirements: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    suggested_assets: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    triage_method: Mapped[str] = mapped_column(String(16), nullable=False)
    rule_matched: Mapped[str] = mapped_column(String(64), nullable=False)
    ml_confidence: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    triaged_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class TriageOutbox(Base):
    """Transactional outbox row holding flat TriageResult JSON for `triage.completed`."""

    __tablename__ = "triage_outbox"
    __table_args__ = (
        Index("ix_triage_outbox_pending", "published_at", "created_at"),
        Index("ix_triage_outbox_incident_id", "incident_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    incident_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class TriageDlq(Base):
    """Dead-letter queue holding outbox rows that exceeded max publish attempts."""

    __tablename__ = "triage_dlq"
    __table_args__ = (Index("ix_triage_dlq_failed_at", "failed_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    incident_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    failed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
