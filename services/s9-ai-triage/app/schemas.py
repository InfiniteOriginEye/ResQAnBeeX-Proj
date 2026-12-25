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
    incident_type: str
    severity: Literal["low", "medium", "high", "critical"] = "low"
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
    triaged_at: datetime


class TriageListResponse(BaseModel):
    items: list[TriageResultOut]
    total: int
    limit: int
    offset: int
