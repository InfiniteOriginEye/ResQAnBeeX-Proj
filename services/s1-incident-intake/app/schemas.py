"""Pydantic v2 request/response schemas and validation for S1 Incident Intake."""

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SeverityEnum(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ChannelEnum(StrEnum):
    ERSS_112 = "112"
    WOMEN_181 = "181"
    SDMA_1070 = "1070"
    WOMEN_HELPLINE_1091 = "1091"
    RAILMADAD = "railmadad"
    SACHET = "sachet"
    IOT = "iot"
    SOCIAL_MEDIA = "social_media"
    MANUAL = "manual"


class IncidentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source: str = Field(min_length=1, max_length=64, examples=["erss_112"])
    source_event_id: str = Field(min_length=1, max_length=128, examples=["ERSS-2026-0001"])
    channel: ChannelEnum = Field(default=ChannelEnum.MANUAL)
    incident_type: str = Field(min_length=1, max_length=64, examples=["flood"])
    severity: SeverityEnum = Field(default=SeverityEnum.LOW)
    title: str = Field(min_length=1, max_length=256, examples=["River bank breach near Meppadi"])
    description: str = Field(default="", max_length=4000)
    latitude: float = Field(ge=-90.0, le=90.0)
    longitude: float = Field(ge=-180.0, le=180.0)
    occurred_at: datetime
    metadata_json: dict[str, Any] = Field(default_factory=dict)

    @field_validator("incident_type")
    @classmethod
    def normalize_incident_type(cls, value: str) -> str:
        return value.strip().lower().replace(" ", "_")

    @field_validator("occurred_at")
    @classmethod
    def validate_occurred_at_not_future(cls, value: datetime) -> datetime:
        normalized = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        now = datetime.now(UTC)
        if normalized > now:
            raise ValueError("occurred_at cannot be in the future")
        return normalized


class IncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source: str
    source_event_id: str
    channel: str
    incident_type: str
    severity: SeverityEnum
    original_severity: SeverityEnum
    title: str
    description: str
    latitude: float
    longitude: float
    geohash: str
    is_recent: bool
    metadata_json: dict[str, Any]
    occurred_at: datetime
    ingested_at: datetime


class IncidentListResponse(BaseModel):
    items: list[IncidentOut]
    total: int
    limit: int
    offset: int


class HealthResponse(BaseModel):
    status: str
    service: str
    database: str
    event_bus_mode: str


class DlqEntryOut(BaseModel):
    id: uuid.UUID
    dlq_type: str = "outbox"
    failed_at: datetime
    created_at: datetime
    attempts: int
    last_error: str | None = None
    incident_id: uuid.UUID | None = None
    mission_id: uuid.UUID | None = None
    dispatch_decision_id: uuid.UUID | None = None
    triage_result_id: uuid.UUID | None = None
    topic: str | None = None
    source_topic: str | None = None
    source_bus: str | None = None
    payload_preview: str | None = None
    payload_full_size_bytes: int | None = None
    raw_message_preview: str | None = None
    error: str | None = None


class DlqListSummary(BaseModel):
    outbox_count: int
    consumer_count: int = 0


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


class BulkReplayRequest(BaseModel):
    dlq_type: str | None = None
    since: datetime | None = None
    until: datetime | None = None
    error_contains: str | None = None
    max_entries: int = Field(default=50, ge=1)


class BulkReplayError(BaseModel):
    entry_id: uuid.UUID
    error: str


class BulkReplayResponse(BaseModel):
    matched: int
    replayed: int
    skipped: int
    errors: list[BulkReplayError] = Field(default_factory=list)
    bulk_replayed_at: datetime


class WhoAmIResponse(BaseModel):
    """Caller role and effective 13-module permission map from auth_guard."""

    role: str
    is_dev: bool
    modules: dict[str, str]
    accessible_modules: list[str]
    writable_modules: list[str]
