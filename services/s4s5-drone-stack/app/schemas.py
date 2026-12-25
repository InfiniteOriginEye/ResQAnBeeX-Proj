"""Pydantic v2 schemas for S4/S5 Telemetry, Command, DLQ admin, and bus events."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

DroneStatus = Literal["idle", "busy", "offline"]
TelemetryStatus = Literal["launched", "flying", "arrived", "returning", "idle"]
DispatchOrderStatus = Literal["dispatched", "in_flight", "arrived", "completed", "recalled"]


class DroneRegisterRequest(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    model: str = Field(min_length=1, max_length=64)
    base_id: str = Field(min_length=1, max_length=64)
    capabilities: dict[str, Any] = Field(default_factory=dict)


class DroneOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    model: str
    base_id: str
    capabilities: dict[str, Any]
    status: str
    registered_at: datetime
    last_seen_at: datetime | None = None


class DroneListResponse(BaseModel):
    items: list[DroneOut]
    total: int


class TelemetryIn(BaseModel):
    drone_id: str = Field(min_length=1, max_length=64)
    mission_id: uuid.UUID | None = None
    timestamp: datetime
    latitude: float = Field(ge=-90.0, le=90.0)
    longitude: float = Field(ge=-180.0, le=180.0)
    altitude_m: float = Field(ge=-500.0, le=50000.0)
    battery_pct: float = Field(ge=0.0, le=100.0)
    status: TelemetryStatus
    sensor_data: dict[str, Any] = Field(default_factory=dict)

    @field_validator("timestamp")
    @classmethod
    def timestamp_not_in_future(cls, value: datetime) -> datetime:
        utc_val = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        # Allow a tiny 5s clock skew tolerance
        if utc_val > datetime.now(UTC) + timedelta(seconds=5):
            raise ValueError("timestamp cannot be in the future")
        return utc_val


class TelemetryIngestResponse(BaseModel):
    event_id: uuid.UUID
    received_at: datetime
    published_to_bus: bool
    warning: str | None = None


class TelemetryEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    drone_id: str
    mission_id: uuid.UUID | None = None
    timestamp: datetime
    received_at: datetime
    latitude: float
    longitude: float
    altitude_m: float
    battery_pct: float
    status: str
    sensor_data: dict[str, Any]


class TelemetryListResponse(BaseModel):
    items: list[TelemetryEventOut]
    total: int
    limit: int
    offset: int


class ManualDispatchRequest(BaseModel):
    mission_id: uuid.UUID
    drone_ids: list[str] = Field(default_factory=list)


class DispatchOrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    mission_id: uuid.UUID
    drone_ids: list[str]
    status: str
    created_at: datetime
    dispatched_at: datetime
    recalled_at: datetime | None = None
    recalled_reason: str | None = None
    completed_at: datetime | None = None


class DispatchOrderListResponse(BaseModel):
    items: list[DispatchOrderOut]
    total: int


class RecallRequest(BaseModel):
    mission_id: uuid.UUID
    reason: str = Field(default="operator_recall", min_length=1, max_length=200)


class RecallResponse(BaseModel):
    recalled: bool
    drone_count: int


class DroneProgressState(BaseModel):
    drone_id: str
    status: str
    battery_pct: float | None = None
    last_telemetry_at: datetime | None = None


class MissionProgressOut(BaseModel):
    mission_id: uuid.UUID
    dispatch_order_id: uuid.UUID
    drones_expected: int
    drones_arrived: int
    drones_lost: int
    pct_complete: float
    current_eta_seconds: int | None = None
    last_updated_at: datetime
    drone_states: list[DroneProgressState]


class DlqEntryOut(BaseModel):
    id: uuid.UUID
    dlq_type: str = "consumer"
    failed_at: datetime
    created_at: datetime
    attempts: int
    last_error: str | None = None
    source_topic: str | None = None
    source_bus: str | None = None
    raw_message_preview: str | None = None


class DlqListSummary(BaseModel):
    outbox_count: int = 0
    consumer_count: int


class DlqListResponse(BaseModel):
    items: list[DlqEntryOut]
    total: int
    limit: int
    offset: int
    summary: DlqListSummary


class ReplayResponse(BaseModel):
    entry_id: uuid.UUID
    replayed: bool
    outcome: str
    details: dict[str, Any] = Field(default_factory=dict)
    replayed_at: datetime


class DlqDeleteResponse(BaseModel):
    deleted: bool
    entry_id: uuid.UUID
