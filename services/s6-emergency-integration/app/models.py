"""SQLAlchemy 2.0 ORM models for S6 Emergency Data Integration."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


def deterministic_resource_id(base_id: str, resource_type: str, resource_subtype: str) -> uuid.UUID:
    """Deterministic UUIDv5 so re-seeding resources.yaml is idempotent."""
    key = f"{base_id}:{resource_type}:{resource_subtype}"
    return uuid.uuid5(uuid.NAMESPACE_URL, f"resqanbeex:s6:resource:{key}")


class Resource(Base):
    __tablename__ = "resource_inventory"
    __table_args__ = (
        Index("ix_resource_inventory_base_id", "base_id"),
        Index("ix_resource_inventory_availability", "availability"),
        Index("ix_resource_inventory_lookup", "base_id", "resource_type", "resource_subtype"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    base_id: Mapped[str] = mapped_column(String(64), nullable=False)
    base_name: Mapped[str] = mapped_column(String(128), nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    resource_type: Mapped[str] = mapped_column(String(32), nullable=False)
    resource_subtype: Mapped[str] = mapped_column(String(64), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    reserved_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    availability: Mapped[str] = mapped_column(String(32), nullable=False, default="available")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class Hazard(Base):
    __tablename__ = "active_hazards"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    hazard_type: Mapped[str] = mapped_column(String(32), nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    radius_km: Mapped[float] = mapped_column(Float, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expected_end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class DispatchDecision(Base):
    __tablename__ = "dispatch_decisions"
    __table_args__ = (
        UniqueConstraint("incident_id", name="uq_dispatch_decisions_incident_id"),
        UniqueConstraint("triage_result_id", name="uq_dispatch_decisions_triage_result_id"),
        Index("ix_dispatch_decisions_decision_decided", "decision", "decided_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    incident_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    triage_result_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    reasons: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    recommended_assets: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    nearest_base: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    distance_km: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    hazards_considered: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class IntegrationOutbox(Base):
    """Transactional outbox holding FLAT DispatchReadyEvent / DispatchBlockedEvent JSON."""

    __tablename__ = "integration_outbox"
    __table_args__ = (
        Index("ix_integration_outbox_pending", "published_at", "created_at"),
        Index("ix_integration_outbox_decision_id", "dispatch_decision_id"),
        Index("ix_integration_outbox_incident_id", "incident_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    dispatch_decision_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    incident_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    topic: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class IntegrationDlq(Base):
    """Dead-letter queue for outbox rows that exceeded max publish attempts."""

    __tablename__ = "integration_dlq"
    __table_args__ = (Index("ix_integration_dlq_failed_at", "failed_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    dispatch_decision_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    incident_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    topic: Mapped[str] = mapped_column(String(64), nullable=False)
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


class FleetStateProcessed(Base):
    """Audit and idempotency log of applied fleet.state snapshots (one current row per base)."""

    __tablename__ = "fleet_state_processed"
    __table_args__ = (
        Index("ix_fleet_state_processed_base_id", "base_id"),
        Index("ix_fleet_state_processed_assigned_at", "assigned_at"),
        Index("ix_fleet_state_processed_is_current", "is_current"),
        Index(
            "uq_current_fleet_state",
            "base_id",
            unique=True,
            postgresql_where=text("is_current = true"),
            sqlite_where=text("is_current = 1"),
        ),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    base_id: Mapped[str] = mapped_column(String(64), nullable=False)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    source: Mapped[str] = mapped_column(
        String(20), nullable=False, default="event", server_default="event"
    )
    applied_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
