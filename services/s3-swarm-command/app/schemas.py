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
