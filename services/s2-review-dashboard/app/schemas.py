"""Pydantic v2 schemas for S2 Review Dashboard."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class TriageIn(BaseModel):
    """Flat S9 TriageResultOut consumed from `triage.completed`."""

    model_config = ConfigDict(extra="allow")

    id: uuid.UUID
    incident_id: uuid.UUID
    triage_level: str = "LOW"
    response_tier: str = "district"
    priority_score: int = Field(ge=0, le=100, default=50)
    estimated_response_minutes: int = Field(ge=1, default=30)
    resource_requirements: dict[str, Any] = Field(default_factory=dict)
    suggested_assets: list[str] = Field(default_factory=list)
    triage_method: str = "rules"
    rule_matched: str = ""
    ml_confidence: float | None = None
    triaged_at: datetime


class IncidentEnrichment(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: uuid.UUID
    title: str = ""
    description: str = ""
    incident_type: str = ""
    severity: str = "low"
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class ApproveRequest(BaseModel):
    notes: str | None = Field(default=None, max_length=2000)


class RejectRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=2000)


class EscalateRequest(BaseModel):
    target_role: str = Field(min_length=1, max_length=32)
    reason: str = Field(min_length=1, max_length=2000)


class ReviewRequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incident_id: uuid.UUID
    triage_result_id: uuid.UUID
    status: Literal["pending", "approved", "auto_approved", "rejected", "escalated"]
    incident_title: str
    incident_description: str
    incident_type: str
    severity: str
    city: str
    triage_level: str
    response_tier: str
    priority_score: int
    triage_method: str
    ml_confidence: float | None = None
    triage_snapshot: dict[str, Any]
    approved_by_role: str | None = None
    approval_method: str | None = None
    notes: str | None = None
    rejection_reason: str | None = None
    escalation_target: str | None = None
    escalation_reason: str | None = None
    sla_deadline_at: datetime
    triaged_at: datetime
    decided_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ReviewQueueSummary(BaseModel):
    pending: int = 0
    approved: int = 0
    auto_approved: int = 0
    rejected: int = 0
    escalated: int = 0


class ReviewQueueResponse(BaseModel):
    items: list[ReviewRequestOut]
    total: int
    limit: int
    offset: int
    summary: ReviewQueueSummary


class ReviewActionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    review_request_id: uuid.UUID
    incident_id: uuid.UUID
    action: str
    actor_role: str
    details: dict[str, Any]
    created_at: datetime


class ReviewHistoryResponse(BaseModel):
    incident_id: uuid.UUID
    items: list[ReviewActionOut]
    total: int


class ReviewMeResponse(BaseModel):
    role: str
    can_view_queue: bool
    can_approve: bool
    can_reject: bool
    can_escalate: bool
    can_escalate_to: list[str]
    can_view_audit: bool


class SlaStatsResponse(BaseModel):
    total_reviews: int
    pending: int
    approved_manual: int
    auto_approved_sla: int
    auto_approved_backfill: int
    rejected: int
    escalated: int
    sla_breach_rate: float
    avg_decision_seconds: float | None = None


class BackfillResponse(BaseModel):
    scanned: int
    inserted: int
    skipped: int


class DlqEntryOut(BaseModel):
    id: uuid.UUID
    dlq_type: str
    failed_at: datetime
    created_at: datetime
    attempts: int
    last_error: str | None = None
    incident_id: uuid.UUID | None = None
    topic: str | None = None
    source_topic: str | None = None
    source_bus: str | None = None
    payload_preview: str | None = None
    raw_message_preview: str | None = None


class DlqListSummary(BaseModel):
    outbox_count: int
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
    replayed_at: datetime


class DlqDeleteResponse(BaseModel):
    deleted: bool
    entry_id: uuid.UUID


def build_incident_approved_payload(
    *,
    review_id: uuid.UUID,
    incident_id: uuid.UUID,
    triage_result_id: uuid.UUID,
    approved_by_role: str,
    approval_method: Literal["manual", "sla", "backfill"],
    notes: str | None,
    approved_at: datetime,
    triage_snapshot: dict[str, Any],
) -> dict[str, Any]:
    """Locked flat `incidents.approved` event shape."""
    return {
        "id": str(review_id),
        "incident_id": str(incident_id),
        "triage_result_id": str(triage_result_id),
        "approved_by_role": approved_by_role,
        "approval_method": approval_method,
        "notes": notes,
        "approved_at": approved_at.isoformat(),
        "triage_snapshot": dict(triage_snapshot),
    }
