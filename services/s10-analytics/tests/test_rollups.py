"""Tests for dialect-portable rollup aggregation."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.aggregation.event_handler import record_raw_event
from app.aggregation.rollups import rebuild_rollups
from app.models import IncidentRollupHourly, MissionRollupDaily, TriageRollupDaily


async def test_rebuild_rollups_on_empty_db(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    rows = await rebuild_rollups(db_session_factory, lookback_days=30)
    assert rows == 0


async def test_hour_and_day_truncation_and_idempotent_double_rebuild(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    ref = datetime(2026, 12, 10, 18, 0, 0, tzinfo=UTC)
    occ = datetime(2026, 12, 10, 14, 37, 22, tzinfo=UTC)

    async with db_session_factory() as session:
        for _ in range(2):
            await record_raw_event(
                session,
                event_type="incidents.created",
                event_id=uuid.uuid4(),
                payload={
                    "source": "112",
                    "severity": "HIGH",
                    "ingested_at": occ.isoformat(),
                },
                bus="kafka",
            )
        await record_raw_event(
            session,
            event_type="triage.completed",
            event_id=uuid.uuid4(),
            payload={
                "incident_id": str(uuid.uuid4()),
                "triage_method": "hybrid",
                "triage_level": "critical",
                "triaged_at": occ.isoformat(),
            },
            bus="kafka",
        )
        await record_raw_event(
            session,
            event_type="mission.assigned",
            event_id=uuid.uuid4(),
            payload={
                "nearest_base": "base-delhi-01",
                "status": "assigned",
                "assigned_at": occ.isoformat(),
            },
            bus="kafka",
        )
        # mission.rejected intentionally has NO nearest_base
        await record_raw_event(
            session,
            event_type="mission.rejected",
            event_id=uuid.uuid4(),
            payload={"status": "rejected", "rejected_at": occ.isoformat()},
            bus="kafka",
        )

    rows_first = await rebuild_rollups(db_session_factory, lookback_days=30, now=ref)
    rows_second = await rebuild_rollups(db_session_factory, lookback_days=30, now=ref)
    assert rows_first == rows_second == 4

    async with db_session_factory() as session:
        inc_rows = list((await session.scalars(select(IncidentRollupHourly))).all())
        mis_rows = list((await session.scalars(select(MissionRollupDaily))).all())
        tri_rows = list((await session.scalars(select(TriageRollupDaily))).all())

    assert len(inc_rows) == 1
    assert inc_rows[0].hour_bucket.replace(tzinfo=None) == datetime(2026, 12, 10, 14, 0, 0)
    assert inc_rows[0].source == "112"
    assert inc_rows[0].severity == "high"
    assert inc_rows[0].incident_count == 2

    by_base_status = {(r.base_id, r.status): r.mission_count for r in mis_rows}
    assert by_base_status == {
        ("base-delhi-01", "assigned"): 1,
        ("unknown", "rejected"): 1,
    }
    assert mis_rows[0].day_bucket == occ.date()

    assert len(tri_rows) == 1
    assert tri_rows[0].day_bucket == occ.date()
    assert tri_rows[0].triage_method == "hybrid"
    assert tri_rows[0].triage_level == "CRITICAL"
    assert tri_rows[0].count == 1


async def test_lookback_window_preserves_older_rollups(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    ref = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
    old_bucket = ref - timedelta(days=60)
    old_bucket = old_bucket.replace(minute=0, second=0, microsecond=0)

    async with db_session_factory() as session:
        session.add(
            IncidentRollupHourly(
                id=uuid.uuid4(),
                hour_bucket=old_bucket,
                source="legacy",
                severity="low",
                incident_count=7,
            )
        )
        await session.commit()

    await rebuild_rollups(db_session_factory, lookback_days=30, now=ref)

    async with db_session_factory() as session:
        rows = list((await session.scalars(select(IncidentRollupHourly))).all())
    assert len(rows) == 1
    assert rows[0].source == "legacy"
    assert rows[0].incident_count == 7
