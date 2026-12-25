"""Read-only S10 analytics reporting endpoints (6 open GET routes)."""

from datetime import UTC, datetime, timedelta

from auth_guard import AccessLevel, ModuleCode, authorize
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select

from app.clients.s3_client import FetchFailed
from app.models import (
    IncidentRollupHourly,
    MissionRollupDaily,
    RawEvent,
    SlaSnapshot,
    TriageRollupDaily,
)
from app.schemas import (
    AnalyticsTotals,
    BaseUtilizationItem,
    BaseUtilizationResponse,
    IncidentTimelineItem,
    IncidentTimelineResponse,
    MissionByStatusItem,
    MissionByStatusResponse,
    SlaMetricItem,
    SlaResponse,
    SummaryResponse,
    TriageAgreementItem,
    TriageAgreementResponse,
    WindowActivity,
)

router = APIRouter(
    prefix="/api/v1/analytics",
    tags=["analytics"],
    dependencies=[Depends(authorize(ModuleCode.M10_REPORTING_SITREP, AccessLevel.READ))],
)

TIMELINE_MAX_ROWS = 500


def _utc(dt: datetime | None, default: datetime) -> datetime:
    if dt is None:
        return default
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


async def _window_activity(session, since: datetime) -> WindowActivity:
    async def _cnt(ev_type: str) -> int:
        return int(
            (
                await session.scalar(
                    select(func.count(RawEvent.id)).where(
                        RawEvent.event_type == ev_type,
                        RawEvent.occurred_at >= since,
                    )
                )
            )
            or 0
        )

    return WindowActivity(
        incidents=await _cnt("incidents.created"),
        missions_assigned=await _cnt("mission.assigned"),
        missions_completed=await _cnt("mission.completed"),
        missions_aborted=await _cnt("mission.aborted"),
    )


@router.get("/summary", response_model=SummaryResponse)
async def get_summary(request: Request) -> SummaryResponse:
    now = datetime.now(UTC)
    async with request.app.state.session_factory() as session:
        tot_inc = int(
            (
                await session.scalar(
                    select(func.count(RawEvent.id)).where(
                        RawEvent.event_type == "incidents.created"
                    )
                )
            )
            or 0
        )
        tot_mis = int(
            (
                await session.scalar(
                    select(func.count(func.distinct(RawEvent.event_id))).where(
                        RawEvent.event_type.like("mission.%")
                    )
                )
            )
            or 0
        )
        tot_bases = int(
            (await session.scalar(select(func.count(func.distinct(MissionRollupDaily.base_id)))))
            or 0
        )
        last_24h = await _window_activity(session, now - timedelta(hours=24))
        last_7d = await _window_activity(session, now - timedelta(days=7))
    return SummaryResponse(
        totals=AnalyticsTotals(incidents=tot_inc, missions=tot_mis, bases=tot_bases),
        last_24h=last_24h,
        last_7d=last_7d,
        computed_at=now,
    )


@router.get("/incidents/timeline", response_model=IncidentTimelineResponse)
async def get_incidents_timeline(
    request: Request,
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
    source: str | None = Query(default=None),
    severity: str | None = Query(default=None),
) -> IncidentTimelineResponse:
    now = datetime.now(UTC)
    since_dt = _utc(since, now - timedelta(days=7))
    until_dt = _utc(until, now)

    conds = [
        IncidentRollupHourly.hour_bucket >= since_dt,
        IncidentRollupHourly.hour_bucket <= until_dt,
    ]
    if source:
        conds.append(IncidentRollupHourly.source == source)
    if severity:
        conds.append(func.lower(IncidentRollupHourly.severity) == severity.strip().lower())

    async with request.app.state.session_factory() as session:
        rows = list(
            (
                await session.scalars(
                    select(IncidentRollupHourly)
                    .where(*conds)
                    .order_by(IncidentRollupHourly.hour_bucket.asc())
                    .limit(TIMELINE_MAX_ROWS + 1)
                )
            ).all()
        )
    truncated = len(rows) > TIMELINE_MAX_ROWS
    sliced = rows[:TIMELINE_MAX_ROWS]
    return IncidentTimelineResponse(
        items=[
            IncidentTimelineItem(
                hour_bucket=r.hour_bucket,
                source=r.source,
                severity=r.severity,
                incident_count=r.incident_count,
            )
            for r in sliced
        ],
        total=len(sliced),
        since=since_dt,
        until=until_dt,
        truncated=truncated,
    )


@router.get("/missions/by-status", response_model=MissionByStatusResponse)
async def get_missions_by_status(
    request: Request,
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
    base_id: str | None = Query(default=None),
) -> MissionByStatusResponse:
    now = datetime.now(UTC)
    since_date = _utc(since, now - timedelta(days=30)).date()
    until_date = _utc(until, now).date()

    conds = [
        MissionRollupDaily.day_bucket >= since_date,
        MissionRollupDaily.day_bucket <= until_date,
    ]
    if base_id:
        conds.append(MissionRollupDaily.base_id == base_id)

    async with request.app.state.session_factory() as session:
        rows = list(
            (
                await session.scalars(
                    select(MissionRollupDaily)
                    .where(*conds)
                    .order_by(
                        MissionRollupDaily.day_bucket.asc(),
                        MissionRollupDaily.base_id.asc(),
                        MissionRollupDaily.status.asc(),
                    )
                )
            ).all()
        )
    items = [
        MissionByStatusItem(
            day_bucket=r.day_bucket,
            base_id=r.base_id,
            status=r.status,
            mission_count=r.mission_count,
        )
        for r in rows
    ]
    return MissionByStatusResponse(items=items, total=len(items))


@router.get("/triage/agreement", response_model=TriageAgreementResponse)
async def get_triage_agreement(
    request: Request,
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
) -> TriageAgreementResponse:
    now = datetime.now(UTC)
    since_date = _utc(since, now - timedelta(days=30)).date()
    until_date = _utc(until, now).date()

    async with request.app.state.session_factory() as session:
        rows = list(
            (
                await session.scalars(
                    select(TriageRollupDaily)
                    .where(
                        TriageRollupDaily.day_bucket >= since_date,
                        TriageRollupDaily.day_bucket <= until_date,
                    )
                    .order_by(TriageRollupDaily.day_bucket.asc())
                )
            ).all()
        )

    hybrid_cnt = sum(r.count for r in rows if r.triage_method == "hybrid")
    rules_cnt = sum(r.count for r in rows if r.triage_method == "rules")
    denom = hybrid_cnt + rules_cnt
    rate = round(hybrid_cnt / denom, 4) if denom > 0 else 0.0
    items = [
        TriageAgreementItem(
            day_bucket=r.day_bucket,
            triage_method=r.triage_method,
            triage_level=r.triage_level,
            count=r.count,
        )
        for r in rows
    ]
    return TriageAgreementResponse(
        items=items, agreement_rate=rate, total=sum(r.count for r in rows)
    )


@router.get("/sla", response_model=SlaResponse)
async def get_sla(request: Request) -> SlaResponse:
    async with request.app.state.session_factory() as session:
        rows = list(
            (
                await session.scalars(select(SlaSnapshot).order_by(SlaSnapshot.computed_at.desc()))
            ).all()
        )
    latest_by_metric: dict[str, SlaSnapshot] = {}
    for row in rows:
        if row.metric_name not in latest_by_metric:
            latest_by_metric[row.metric_name] = row
    metrics = [
        SlaMetricItem(
            metric_name=m.metric_name,
            metric_value=m.metric_value,
            sample_size=m.sample_size,
            computed_at=m.computed_at,
        )
        for m in sorted(latest_by_metric.values(), key=lambda x: x.metric_name)
    ]
    return SlaResponse(metrics=metrics)


@router.get("/bases/utilization", response_model=BaseUtilizationResponse)
async def get_bases_utilization(request: Request) -> BaseUtilizationResponse:
    s3_client = request.app.state.s3_client
    try:
        cfg = await s3_client.fetch_config()
        fleet = await s3_client.fetch_fleet_state()
    except FetchFailed as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="S3 unavailable",
        ) from exc

    reserved_map: dict[str, dict[str, int]] = {
        b.base_id: dict(b.reserved_by_subtype) for b in fleet.bases
    }
    now = datetime.now(UTC)
    d_24h = (now - timedelta(hours=24)).date()
    d_7d = (now - timedelta(days=7)).date()

    async with request.app.state.session_factory() as session:
        rollups = list(
            (
                await session.scalars(
                    select(MissionRollupDaily).where(MissionRollupDaily.day_bucket >= d_7d)
                )
            ).all()
        )

    m_24h: dict[str, int] = {}
    m_7d: dict[str, int] = {}
    for r in rollups:
        m_7d[r.base_id] = m_7d.get(r.base_id, 0) + r.mission_count
        if r.day_bucket >= d_24h:
            m_24h[r.base_id] = m_24h.get(r.base_id, 0) + r.mission_count

    bases_out: list[BaseUtilizationItem] = []
    for base in cfg.bases:
        cap: dict[str, int] = {}
        for utype, subtypes in base.fleet.items():
            for sub, qty in subtypes.items():
                cap[f"{utype}:{sub}"] = int(qty)
        res = reserved_map.get(base.base_id, {})
        util = {k: round((res.get(k, 0) / v) * 100.0, 2) if v > 0 else 0.0 for k, v in cap.items()}
        bases_out.append(
            BaseUtilizationItem(
                base_id=base.base_id,
                capacity=cap,
                reserved={k: int(res.get(k, 0)) for k in cap},
                utilization_pct=util,
                missions_24h=m_24h.get(base.base_id, 0),
                missions_7d=m_7d.get(base.base_id, 0),
            )
        )
    return BaseUtilizationResponse(bases=bases_out)
