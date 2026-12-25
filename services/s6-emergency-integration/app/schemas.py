"""Pydantic v2 schemas for S6 Emergency Data Integration."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ResourceRequirementsIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    drones: int = Field(ge=0, default=0)
    personnel: int = Field(ge=0, default=0)
    equipment: list[str] = Field(default_factory=list)


class TriageIn(BaseModel):
    """Subset of S9's flat TriageResult consumed from `triage.completed` (extra='ignore')."""

    model_config = ConfigDict(extra="ignore")

    id: uuid.UUID
    incident_id: uuid.UUID
    triage_level: str
    response_tier: str = "district"
    priority_score: int = Field(ge=0, le=100, default=50)
    resource_requirements: ResourceRequirementsIn = Field(default_factory=ResourceRequirementsIn)


class IncidentIn(BaseModel):
    """Subset of S1's flat IncidentOut fetched via GET /api/v1/incidents/{id}."""

    model_config = ConfigDict(extra="ignore")

    id: uuid.UUID
    incident_type: str
    severity: str
    latitude: float = Field(ge=-90.0, le=90.0)
    longitude: float = Field(ge=-180.0, le=180.0)


class DispatchReadyEvent(BaseModel):
    """Flat event published to `dispatch.ready`."""

    id: uuid.UUID
    incident_id: uuid.UUID
    triage_result_id: uuid.UUID
    decision: Literal["ready"] = "ready"
    recommended_assets: dict[str, Any]
    nearest_base: str
    distance_km: float
    hazards_considered: list[str]
    decided_at: datetime


class DispatchBlockedEvent(BaseModel):
    """Flat event published to `dispatch.blocked`."""

    id: uuid.UUID
    incident_id: uuid.UUID
    triage_result_id: uuid.UUID
    decision: Literal["blocked"] = "blocked"
    reasons: list[str]
    decided_at: datetime


class DispatchDecisionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incident_id: uuid.UUID
    triage_result_id: uuid.UUID
    decision: Literal["ready", "blocked"]
    reasons: list[str]
    recommended_assets: dict[str, Any]
    nearest_base: str | None = None
    distance_km: float | None = None
    hazards_considered: list[str]
    decided_at: datetime


class DispatchListResponse(BaseModel):
    items: list[DispatchDecisionOut]
    total: int
    limit: int
    offset: int


class FleetStateIn(BaseModel):
    """Flat full-snapshot fleet.state event published by S3 (or synthesized on bootstrap)."""

    model_config = ConfigDict(extra="ignore")

    event_id: uuid.UUID
    base_id: str = Field(min_length=1, max_length=64)
    reserved_by_subtype: dict[str, int]
    reason: str = "mission_assigned"
    mission_id: uuid.UUID | None = None
    assigned_at: datetime
    occurred_at: datetime


class S3FleetStateSnapshot(BaseModel):
    """Single base entry returned by S3 GET /api/v1/fleet-state."""

    model_config = ConfigDict(extra="ignore")

    base_id: str = Field(min_length=1, max_length=64)
    reserved_by_subtype: dict[str, int]


class S3FleetStateResponse(BaseModel):
    """Top-level response returned by S3 GET /api/v1/fleet-state."""

    model_config = ConfigDict(extra="ignore")

    snapshot_at: datetime
    bases: list[S3FleetStateSnapshot]


class BaseResourceCounts(BaseModel):
    quantity: int
    reserved_quantity: int


class BaseOut(BaseModel):
    id: str
    name: str
    latitude: float
    longitude: float
    resources: dict[str, dict[str, BaseResourceCounts]]
    total_units: int
    total_reserved: int


class BaseListResponse(BaseModel):
    items: list[BaseOut]
    total: int


class HazardOut(BaseModel):
    id: str
    type: str
    latitude: float
    longitude: float
    radius_km: float
    severity: str
    started_at: datetime
    expected_end_at: datetime | None = None
    description: str


class HazardListResponse(BaseModel):
    items: list[HazardOut]
    total: int


def build_event_payload(decision_data: dict[str, Any]) -> dict[str, Any]:
    """Build flat DispatchReadyEvent or DispatchBlockedEvent JSON (no outer wrapper)."""
    if decision_data["decision"] == "ready":
        return DispatchReadyEvent(
            id=decision_data["id"],
            incident_id=decision_data["incident_id"],
            triage_result_id=decision_data["triage_result_id"],
            recommended_assets=decision_data["recommended_assets"],
            nearest_base=decision_data["nearest_base"],
            distance_km=decision_data["distance_km"],
            hazards_considered=decision_data["hazards_considered"],
            decided_at=decision_data["decided_at"],
        ).model_dump(mode="json")
    return DispatchBlockedEvent(
        id=decision_data["id"],
        incident_id=decision_data["incident_id"],
        triage_result_id=decision_data["triage_result_id"],
        reasons=decision_data["reasons"],
        decided_at=decision_data["decided_at"],
    ).model_dump(mode="json")
