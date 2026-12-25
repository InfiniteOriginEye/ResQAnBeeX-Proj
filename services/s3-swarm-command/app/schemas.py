"""Pydantic v2 schemas for S3 Swarm Command."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class RecommendedAssetsIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    drones: int = Field(ge=0, default=0)
    personnel: int = Field(ge=0, default=0)
    equipment: list[str] = Field(default_factory=list)
    resource_ids: list[str] = Field(default_factory=list)


class DispatchReadyIn(BaseModel):
    """Flat S6 DispatchReadyEvent consumed from `dispatch.ready`."""

    model_config = ConfigDict(extra="ignore")

    id: uuid.UUID
    incident_id: uuid.UUID
    triage_result_id: uuid.UUID
    decision: Literal["ready"] = "ready"
    recommended_assets: RecommendedAssetsIn = Field(default_factory=RecommendedAssetsIn)
    nearest_base: str
    distance_km: float = Field(ge=0.0)


class IncidentIn(BaseModel):
    """Subset of S1's flat IncidentOut fetched via GET /api/v1/incidents/{id}."""

    model_config = ConfigDict(extra="ignore")

    id: uuid.UUID
    latitude: float = Field(ge=-90.0, le=90.0)
    longitude: float = Field(ge=-180.0, le=180.0)
    incident_type: str
    severity: str
    title: str = ""


class MissionAssignedEvent(BaseModel):
    """Flat event published to `mission.assigned`."""

    id: uuid.UUID
    dispatch_decision_id: uuid.UUID
    incident_id: uuid.UUID
    triage_result_id: uuid.UUID
    status: Literal["assigned"] = "assigned"
    nearest_base: str
    waypoints: list[dict[str, Any]]
    assignments: list[dict[str, Any]]
    estimated_arrival_seconds: int
    assigned_at: datetime


class MissionRejectedEvent(BaseModel):
    """Flat event published to `mission.rejected`."""

    id: uuid.UUID
    dispatch_decision_id: uuid.UUID
    incident_id: uuid.UUID
    triage_result_id: uuid.UUID
    status: Literal["rejected"] = "rejected"
    outcome_reason: str
    detail: str
    rejected_at: datetime


class FleetStateEvent(BaseModel):
    """Flat full-snapshot fleet reservation state event published to `fleet.state`."""

    event_id: uuid.UUID
    base_id: str
    reserved_by_subtype: dict[str, int]
    reason: Literal["mission_assigned", "mission_completed", "mission_aborted"] = "mission_assigned"
    mission_id: uuid.UUID
    assigned_at: datetime
    occurred_at: datetime


class CompleteMissionRequest(BaseModel):
    completion_reason: str = Field(default="unspecified", min_length=1, max_length=200)


class AbortMissionRequest(BaseModel):
    abort_reason: str = Field(default="unspecified", min_length=1, max_length=200)


class StartInProgressRequest(BaseModel):
    """Optional request body for POST /in-progress (note reserved for future audit log)."""

    note: str | None = Field(default=None, max_length=200)


class TouchMissionRequest(BaseModel):
    """Optional request body for POST /touch (note reserved for future audit log)."""

    note: str | None = Field(default=None, max_length=200)


class ExtendMissionRequest(BaseModel):
    """Request body for POST /api/v1/missions/{id}/extend."""

    extra_minutes: int = Field(ge=1)
    reason: str | None = Field(default=None, max_length=200)


class SweepResponse(BaseModel):
    """Response body for POST /api/v1/admin/sweep."""

    aborted_count: int
    details: list[dict[str, Any]]
    swept_at: str


class MissionCompletedEvent(BaseModel):
    """Flat event published to `mission.completed`."""

    id: uuid.UUID
    dispatch_decision_id: uuid.UUID
    incident_id: uuid.UUID
    triage_result_id: uuid.UUID
    status: Literal["completed"] = "completed"
    completed_at: datetime
    completion_reason: str
    nearest_base: str | None = None
    released_units: list[dict[str, Any]]
    estimated_arrival_seconds: int | None = None


class MissionStartedEvent(BaseModel):
    """Flat event published to `mission.started` when entering in_progress."""

    id: uuid.UUID
    dispatch_decision_id: uuid.UUID
    incident_id: uuid.UUID
    triage_result_id: uuid.UUID
    status: Literal["in_progress"] = "in_progress"
    in_progress_at: datetime
    nearest_base: str | None = None
    waypoints: list[dict[str, Any]]
    assignments: list[dict[str, Any]]
    estimated_arrival_seconds: int | None = None


class MissionAbortedEvent(BaseModel):
    """Flat event published to `mission.aborted`."""

    id: uuid.UUID
    dispatch_decision_id: uuid.UUID
    incident_id: uuid.UUID
    triage_result_id: uuid.UUID
    status: Literal["aborted"] = "aborted"
    aborted_at: datetime
    abort_reason: str
    nearest_base: str | None = None
    released_units: list[dict[str, Any]]


class MissionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    dispatch_decision_id: uuid.UUID
    incident_id: uuid.UUID
    triage_result_id: uuid.UUID
    status: Literal["assigned", "in_progress", "completed", "aborted", "rejected"]
    outcome_reason: str | None = None
    nearest_base: str | None = None
    waypoints: list[dict[str, Any]] | None = None
    assignments: list[dict[str, Any]] | None = None
    estimated_arrival_seconds: int | None = None
    assigned_at: datetime | None = None
    in_progress_at: datetime | None = None
    last_touched_at: datetime | None = None
    timeout_override_at: datetime | None = None
    effective_timeout_at: datetime | None = None
    rejected_at: datetime | None = None
    completed_at: datetime | None = None
    aborted_at: datetime | None = None
    completion_reason: str | None = None
    abort_reason: str | None = None
    created_at: datetime


class MissionListResponse(BaseModel):
    items: list[MissionOut]
    total: int
    limit: int
    offset: int


class FleetStateSnapshot(BaseModel):
    """Per-base reservation snapshot exposed by GET /api/v1/fleet-state."""

    base_id: str
    reserved_by_subtype: dict[str, int]


class FleetStateListResponse(BaseModel):
    """Flat full-fleet reservation snapshot returned by GET /api/v1/fleet-state."""

    snapshot_at: datetime
    bases: list[FleetStateSnapshot]


class MissionEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    mission_id: uuid.UUID
    event_type: str
    actor: str
    event_data: dict[str, Any]
    created_at: datetime


class MissionEventsSummary(BaseModel):
    event_count: int
    first_event_at: datetime | None = None
    last_event_at: datetime | None = None
    actors_seen: list[str]


class MissionEventsListResponse(BaseModel):
    mission_id: uuid.UUID
    total: int
    limit: int
    offset: int
    summary: MissionEventsSummary
    items: list[MissionEventOut]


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


class BaseConfigOut(BaseModel):
    base_id: str
    base_name: str
    latitude: float
    longitude: float
    fleet: dict[str, dict[str, int]]


class BasesConfigOut(BaseModel):
    bases: list[BaseConfigOut]
    source: str = "bases.yaml"
    config_version: str = "1.0"


def build_assigned_event(mission: Any) -> dict[str, Any]:
    return MissionAssignedEvent(
        id=mission.id,
        dispatch_decision_id=mission.dispatch_decision_id,
        incident_id=mission.incident_id,
        triage_result_id=mission.triage_result_id,
        nearest_base=mission.nearest_base,
        waypoints=mission.waypoints or [],
        assignments=mission.assignments or [],
        estimated_arrival_seconds=mission.estimated_arrival_seconds or 0,
        assigned_at=mission.assigned_at,
    ).model_dump(mode="json")


def build_rejected_event(mission: Any, detail: str) -> dict[str, Any]:
    return MissionRejectedEvent(
        id=mission.id,
        dispatch_decision_id=mission.dispatch_decision_id,
        incident_id=mission.incident_id,
        triage_result_id=mission.triage_result_id,
        outcome_reason=mission.outcome_reason or "insufficient_fleet_capacity",
        detail=detail,
        rejected_at=mission.rejected_at,
    ).model_dump(mode="json")


def build_completed_event(mission: Any, released_units: list[dict[str, Any]]) -> dict[str, Any]:
    return MissionCompletedEvent(
        id=mission.id,
        dispatch_decision_id=mission.dispatch_decision_id,
        incident_id=mission.incident_id,
        triage_result_id=mission.triage_result_id,
        completed_at=mission.completed_at,
        completion_reason=mission.completion_reason or "unspecified",
        nearest_base=mission.nearest_base,
        released_units=released_units,
        estimated_arrival_seconds=mission.estimated_arrival_seconds,
    ).model_dump(mode="json")


def build_started_event(mission: Any) -> dict[str, Any]:
    return MissionStartedEvent(
        id=mission.id,
        dispatch_decision_id=mission.dispatch_decision_id,
        incident_id=mission.incident_id,
        triage_result_id=mission.triage_result_id,
        in_progress_at=mission.in_progress_at,
        nearest_base=mission.nearest_base,
        waypoints=mission.waypoints or [],
        assignments=mission.assignments or [],
        estimated_arrival_seconds=mission.estimated_arrival_seconds,
    ).model_dump(mode="json")


def build_aborted_event(mission: Any, released_units: list[dict[str, Any]]) -> dict[str, Any]:
    return MissionAbortedEvent(
        id=mission.id,
        dispatch_decision_id=mission.dispatch_decision_id,
        incident_id=mission.incident_id,
        triage_result_id=mission.triage_result_id,
        aborted_at=mission.aborted_at,
        abort_reason=mission.abort_reason or "unspecified",
        nearest_base=mission.nearest_base,
        released_units=released_units,
    ).model_dump(mode="json")
