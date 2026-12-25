"""Pydantic v2 schemas for S9 AI/ML Triage."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class IncidentIn(BaseModel):
    """Subset of S1's flat IncidentOut accepted from Kafka/NATS (extra='ignore')."""

    model_config = ConfigDict(extra="ignore")

    id: uuid.UUID
    source: str = Field(default="unknown")
    channel: str = Field(default="manual")
    incident_type: str
    severity: Literal["low", "medium", "high", "critical"] = "low"
    description: str = Field(default="")
    latitude: float | None = Field(default=None)
    longitude: float | None = Field(default=None)
    occurred_at: datetime | None = Field(default=None)
    is_recent: bool = False
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class ResourceRequirements(BaseModel):
    drones: int = Field(ge=0)
    personnel: int = Field(ge=0)
    equipment: list[str] = Field(default_factory=list)


class TriageResultOut(BaseModel):
    """Flat triage result exposed via REST AND published directly to `triage.completed`."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incident_id: uuid.UUID
    triage_level: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
    response_tier: Literal["local", "district", "state", "national"]
    priority_score: int = Field(ge=0, le=100)
    estimated_response_minutes: int = Field(ge=1)
    resource_requirements: ResourceRequirements
    suggested_assets: list[str]
    triage_method: Literal["rules", "ml", "hybrid"]
    rule_matched: str
    ml_confidence: float | None = None
    triaged_at: datetime


class TriageListResponse(BaseModel):
    items: list[TriageResultOut]
    total: int
    limit: int
    offset: int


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
