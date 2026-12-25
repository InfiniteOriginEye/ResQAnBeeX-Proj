"""SQLAlchemy 2.0 ORM models for S10 raw events, rollups, SLA snapshots, and consumer DLQ."""

import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Date,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


class RawEvent(Base):
    __tablename__ = "raw_events"
    __table_args__ = (
        UniqueConstraint("event_type", "event_id", name="uq_raw_events_type_id"),
        Index("idx_raw_events_type_occurred", "event_type", "occurred_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    event_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


class IncidentRollupHourly(Base):
    __tablename__ = "incident_rollups_hourly"
    __table_args__ = (
        UniqueConstraint("hour_bucket", "source", "severity", name="uq_incident_rollups_hourly"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    hour_bucket: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    incident_count: Mapped[int] = mapped_column(Integer, nullable=False)


class MissionRollupDaily(Base):
    __tablename__ = "mission_rollups_daily"
    __table_args__ = (
        UniqueConstraint("day_bucket", "base_id", "status", name="uq_mission_rollups_daily"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    day_bucket: Mapped[date] = mapped_column(Date, nullable=False)
    base_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    mission_count: Mapped[int] = mapped_column(Integer, nullable=False)


class TriageRollupDaily(Base):
    __tablename__ = "triage_rollups_daily"
    __table_args__ = (
        UniqueConstraint(
            "day_bucket", "triage_method", "triage_level", name="uq_triage_rollups_daily"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    day_bucket: Mapped[date] = mapped_column(Date, nullable=False)
    triage_method: Mapped[str] = mapped_column(String(20), nullable=False)
    triage_level: Mapped[str] = mapped_column(String(16), nullable=False)
    count: Mapped[int] = mapped_column(Integer, nullable=False)


class SlaSnapshot(Base):
    __tablename__ = "sla_snapshots"
    __table_args__ = (Index("idx_sla_snapshots_metric_computed", "metric_name", "computed_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    metric_name: Mapped[str] = mapped_column(String(50), nullable=False)
    metric_value: Mapped[float] = mapped_column(Float, nullable=False)
    sample_size: Mapped[int] = mapped_column(Integer, nullable=False)


class ConsumerDlq(Base):
    """Malformed bus events captured for Phase 16-compatible admin inspection/deletion."""

    __tablename__ = "consumer_dlq"
    __table_args__ = (Index("idx_consumer_dlq_failed_at", "failed_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_bus: Mapped[str] = mapped_column(String(20), nullable=False)
    source_topic: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_message: Mapped[str] = mapped_column(Text, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    failed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
