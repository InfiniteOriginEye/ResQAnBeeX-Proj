"""SQLAlchemy 2.0 ORM models for S3 Swarm Command."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Index, Integer, String, Text, UniqueConstraint, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Mission(Base):
    __tablename__ = "missions"
    __table_args__ = (
        UniqueConstraint("dispatch_decision_id", name="uq_missions_dispatch_decision_id"),
        Index("ix_missions_incident_id", "incident_id"),
        Index("ix_missions_triage_result_id", "triage_result_id"),
        Index("ix_missions_status_created", "status", "created_at"),
        Index(
            "idx_missions_in_progress_last_touched",
            "status",
            "last_touched_at",
            postgresql_where=text("status = 'in_progress'"),
            sqlite_where=text("status = 'in_progress'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    dispatch_decision_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    incident_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    triage_result_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    outcome_reason: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    nearest_base: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    waypoints: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSON, nullable=True, default=None
    )
    assignments: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSON, nullable=True, default=None
    )
    estimated_arrival_seconds: Mapped[int | None] = mapped_column(
        Integer, nullable=True, default=None
    )
    assigned_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    rejected_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    aborted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    completion_reason: Mapped[str | None] = mapped_column(String(200), nullable=True, default=None)
    abort_reason: Mapped[str | None] = mapped_column(String(200), nullable=True, default=None)
    in_progress_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    last_touched_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    timeout_override_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class DroneReservation(Base):
    """Reserved fleet unit row backed by a partial unique index for active reservations."""

    __tablename__ = "drone_reservations"
    __table_args__ = (
        Index("ix_drone_reservations_mission_id", "mission_id"),
        Index(
            "uq_reserved_unit",
            "base_id",
            "unit_type",
            "unit_subtype",
            "unit_index",
            unique=True,
            postgresql_where=text("status = 'reserved'"),
            sqlite_where=text("status = 'reserved'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    mission_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    base_id: Mapped[str] = mapped_column(String(64), nullable=False)
    unit_type: Mapped[str] = mapped_column(String(32), nullable=False)
    unit_subtype: Mapped[str] = mapped_column(String(64), nullable=False)
    unit_index: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="reserved")
    reserved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    released_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )


class SwarmOutbox(Base):
    """Transactional outbox holding flat mission and fleet.state event JSON."""

    __tablename__ = "swarm_outbox"
    __table_args__ = (
        Index("ix_swarm_outbox_pending", "published_at", "created_at"),
        Index("ix_swarm_outbox_mission_id", "mission_id"),
        Index("ix_swarm_outbox_incident_id", "incident_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    mission_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    incident_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    topic: Mapped[str] = mapped_column(String(64), nullable=False)
    partition_key: Mapped[str | None] = mapped_column(String(128), nullable=True, default=None)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class SwarmDlq(Base):
    """Dead-letter queue holding outbox rows that exceeded max publish attempts."""

    __tablename__ = "swarm_dlq"
    __table_args__ = (Index("ix_swarm_dlq_failed_at", "failed_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    mission_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    incident_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    topic: Mapped[str] = mapped_column(String(64), nullable=False)
    partition_key: Mapped[str | None] = mapped_column(String(128), nullable=True, default=None)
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


class MissionEvent(Base):
    """Append-only audit log of mission lifecycle transitions."""

    __tablename__ = "mission_events"
    __table_args__ = (
        Index("idx_mission_events_mission_created", "mission_id", "created_at"),
        Index("idx_mission_events_type", "event_type"),
        Index("idx_mission_events_actor", "actor"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    mission_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    actor: Mapped[str] = mapped_column(String(16), nullable=False)
    event_data: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
