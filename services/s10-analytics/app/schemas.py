"""Pydantic v2 schemas for S10 Analytics reports, S3 responses, and DLQ admin."""

import uuid
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class S3BaseConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    base_id: str
    base_name: str = ""
    latitude: float = 0.0
    longitude: float = 0.0
    fleet: dict[str, dict[str, int]] = Field(default_factory=dict)


class S3BasesConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    bases: list[S3BaseConfig] = Field(default_factory=list)
    source: str = "bases.yaml"


class S3FleetStateBase(BaseModel):
    model_config = ConfigDict(extra="ignore")

    base_id: str
    reserved_by_subtype: dict[str, int] = Field(default_factory=dict)


class S3FleetState(BaseModel):
    model_config = ConfigDict(extra="ignore")

    snapshot_at: datetime
    bases: list[S3FleetStateBase] = Field(default_factory=list)


class WindowActivity(BaseModel):
    incidents: int
    missions_assigned: int
    missions_completed: int
    missions_aborted: int


class AnalyticsTotals(BaseModel):
    incidents: int
    missions: int
    bases: int


class SummaryResponse(BaseModel):
    totals: AnalyticsTotals
    last_24h: WindowActivity
    last_7d: WindowActivity
    computed_at: datetime


class IncidentTimelineItem(BaseModel):
    hour_bucket: datetime
    source: str
    severity: str
    incident_count: int


class IncidentTimelineResponse(BaseModel):
    items: list[IncidentTimelineItem]
    total: int
    since: datetime
    until: datetime
    truncated: bool = False


class MissionByStatusItem(BaseModel):
    day_bucket: date
    base_id: str
    status: str
    mission_count: int


class MissionByStatusResponse(BaseModel):
    items: list[MissionByStatusItem]
    total: int


class TriageAgreementItem(BaseModel):
    day_bucket: date
    triage_method: str
    triage_level: str
    count: int


class TriageAgreementResponse(BaseModel):
    items: list[TriageAgreementItem]
    agreement_rate: float
    total: int


class SlaMetricItem(BaseModel):
    metric_name: str
    metric_value: float
    sample_size: int
    computed_at: datetime


class SlaResponse(BaseModel):
    metrics: list[SlaMetricItem]


class BaseUtilizationItem(BaseModel):
    base_id: str
    capacity: dict[str, int]
    reserved: dict[str, int]
    utilization_pct: dict[str, float]
    missions_24h: int
    missions_7d: int


class BaseUtilizationResponse(BaseModel):
    bases: list[BaseUtilizationItem]


class RollupRefreshResponse(BaseModel):
    refreshed: bool
    rows_rebuilt: int
    refreshed_at: datetime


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
