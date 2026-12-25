"""Pydantic v2 schemas for S8 Notification Service."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import KNOWN_EVENT_TYPES


class SubscriptionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    url: str = Field(min_length=8, max_length=500)
    secret: str | None = Field(default=None, min_length=1, max_length=200)
    event_types: list[str] = Field(default_factory=list)
    enabled: bool = True

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        raw = value.strip()
        if not (raw.startswith("http://") or raw.startswith("https://")):
            raise ValueError("url must start with http:// or https://")
        return raw

    @field_validator("event_types")
    @classmethod
    def validate_event_types(cls, values: list[str]) -> list[str]:
        invalid = [v for v in values if v not in KNOWN_EVENT_TYPES]
        if invalid:
            raise ValueError(f"Unknown event_types: {invalid}. Allowed: {list(KNOWN_EVENT_TYPES)}")
        return list(dict.fromkeys(values))


class SubscriptionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    url: str | None = Field(default=None, min_length=8, max_length=500)
    event_types: list[str] | None = None
    enabled: bool | None = None

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        raw = value.strip()
        if not (raw.startswith("http://") or raw.startswith("https://")):
            raise ValueError("url must start with http:// or https://")
        return raw

    @field_validator("event_types")
    @classmethod
    def validate_event_types(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        invalid = [v for v in values if v not in KNOWN_EVENT_TYPES]
        if invalid:
            raise ValueError(f"Unknown event_types: {invalid}. Allowed: {list(KNOWN_EVENT_TYPES)}")
        return list(dict.fromkeys(values))


class SubscriptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    url: str
    secret: str
    event_types: list[str]
    enabled: bool
    created_at: datetime
    updated_at: datetime
    last_delivery_at: datetime | None = None
    last_delivery_status: str | None = None


class SubscriptionListResponse(BaseModel):
    items: list[SubscriptionOut]
    total: int


class SubscriptionDeleteResponse(BaseModel):
    deleted: bool
    id: uuid.UUID


class DeliveryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    subscription_id: uuid.UUID
    event_id: uuid.UUID
    event_type: str
    payload: dict[str, Any]
    url: str
    status: str
    attempts: int
    last_attempt_at: datetime | None = None
    last_response_status: int | None = None
    last_response_body: str | None = None
    last_error: str | None = None
    next_retry_at: datetime | None = None
    delivered_at: datetime | None = None
    created_at: datetime


class DeliverySummary(BaseModel):
    pending: int
    delivered: int
    failed: int
    dlq: int


class DeliveryListResponse(BaseModel):
    items: list[DeliveryOut]
    total: int
    limit: int
    offset: int
    summary: DeliverySummary


class DeliveryRetryResponse(BaseModel):
    delivery_id: uuid.UUID
    queued_for_retry: bool
    next_attempt_at: datetime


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
