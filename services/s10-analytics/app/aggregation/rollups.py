"""Dialect-portable SQL/Python rollup and SLA snapshot builder (PostgreSQL & SQLite)."""

import math
import uuid
from collections import Counter
from datetime import UTC, date, datetime, timedelta

import structlog
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.aggregation.event_handler import parse_timestamp
from app.models import (
    IncidentRollupHourly,
    MissionRollupDaily,
    RawEvent,
    SlaSnapshot,
    TriageRollupDaily,
)

logger = structlog.get_logger(__name__)

MIN_SLA_SAMPLE_SIZE = 10
MISSION_EVENT_TYPES = (
    "mission.assigned",
    "mission.started",
    "mission.completed",
    "mission.aborted",
    "mission.rejected",
)


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _truncate_hour_utc(dt: datetime) -> datetime:
    u = _utc(dt)
    return u.replace(minute=0, second=0, microsecond=0)


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 4)
    rank = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return round(sorted_vals[lo], 4)
    frac = rank - lo
    return round(sorted_vals[lo] + frac * (sorted_vals[hi] - sorted_vals[lo]), 4)


async def _rebuild_in_session(session: AsyncSession, lookback_days: int, now: datetime) -> int:
    since = now - timedelta(days=lookback_days)
    since_date: date = since.date()

    # Clear lookback window idempotently
    await session.execute(
        delete(IncidentRollupHourly).where(IncidentRollupHourly.hour_bucket >= since)
    )
    await session.execute(
        delete(MissionRollupDaily).where(MissionRollupDaily.day_bucket >= since_date)
    )
    await session.execute(
        delete(TriageRollupDaily).where(TriageRollupDaily.day_bucket >= since_date)
    )

    events = list(
        (await session.scalars(select(RawEvent).where(RawEvent.occurred_at >= since))).all()
    )

    inc_counts: Counter[tuple[datetime, str, str]] = Counter()
    mis_counts: Counter[tuple[date, str, str]] = Counter()
    tri_counts: Counter[tuple[date, str, str]] = Counter()

    incident_ingested: dict[str, datetime] = {}
    triage_latencies: list[float] = []
    mission_latencies: list[float] = []

    for ev in events:
        payload = ev.payload if isinstance(ev.payload, dict) else {}
        occ = _utc(ev.occurred_at)
        if ev.event_type == "incidents.created":
            source = str(payload.get("source") or "unknown")
            severity = str(payload.get("severity") or "unknown").lower()
            inc_counts[(_truncate_hour_utc(occ), source, severity)] += 1
            ing = parse_timestamp(payload.get("ingested_at"))
            if ing is not None:
                incident_ingested[str(ev.event_id)] = ing
        elif ev.event_type == "triage.completed":
            method = str(payload.get("triage_method") or "unknown").lower()
            level = str(payload.get("triage_level") or "unknown").upper()
            tri_counts[(occ.date(), method, level)] += 1
        elif ev.event_type in MISSION_EVENT_TYPES:
            base_id = payload.get("nearest_base") or payload.get("base_id")
            if not base_id:
                if ev.event_type != "mission.rejected":
                    logger.warning("s10.rollup.missing_base_id", event_type=ev.event_type)
                base_id = "unknown"
            status = str(payload.get("status") or ev.event_type.split(".", 1)[-1]).lower()
            mis_counts[(occ.date(), str(base_id), status)] += 1

    # SLA calculations (join against incident.ingested_at)
    for ev in events:
        payload = ev.payload if isinstance(ev.payload, dict) else {}
        inc_id = payload.get("incident_id")
        if not inc_id or str(inc_id) not in incident_ingested:
            continue
        ing = incident_ingested[str(inc_id)]
        if ev.event_type == "triage.completed":
            tri_at = parse_timestamp(payload.get("triaged_at"))
            if tri_at is not None and tri_at >= ing:
                triage_latencies.append((tri_at - ing).total_seconds())
        elif ev.event_type == "mission.assigned":
            ass_at = parse_timestamp(payload.get("assigned_at"))
            if ass_at is not None and ass_at >= ing:
                mission_latencies.append((ass_at - ing).total_seconds())

    rows_written = 0
    for (hour_bucket, source, severity), cnt in inc_counts.items():
        session.add(
            IncidentRollupHourly(
                id=uuid.uuid4(),
                hour_bucket=hour_bucket,
                source=source,
                severity=severity,
                incident_count=cnt,
            )
        )
        rows_written += 1

    for (day_bucket, base_id, status), cnt in mis_counts.items():
        session.add(
            MissionRollupDaily(
                id=uuid.uuid4(),
                day_bucket=day_bucket,
                base_id=base_id,
                status=status,
                mission_count=cnt,
            )
        )
        rows_written += 1

    for (day_bucket, method, level), cnt in tri_counts.items():
        session.add(
            TriageRollupDaily(
                id=uuid.uuid4(),
                day_bucket=day_bucket,
                triage_method=method,
                triage_level=level,
                count=cnt,
            )
        )
        rows_written += 1

    for prefix, values in (
        ("incident_to_mission", sorted(mission_latencies)),
        ("triage_latency", sorted(triage_latencies)),
    ):
        if len(values) >= MIN_SLA_SAMPLE_SIZE:
            for pct in (50, 90, 99):
                session.add(
                    SlaSnapshot(
                        id=uuid.uuid4(),
                        computed_at=now,
                        metric_name=f"{prefix}_p{pct}_seconds",
                        metric_value=_percentile(values, float(pct)),
                        sample_size=len(values),
                    )
                )
                rows_written += 1

    await session.commit()
    return rows_written


async def rebuild_rollups(
    session_factory: async_sessionmaker[AsyncSession],
    lookback_days: int = 30,
    *,
    now: datetime | None = None,
) -> int:
    ref = now or datetime.now(UTC)
    async with session_factory() as session:
        return await _rebuild_in_session(session, lookback_days, ref)
