"""Tests for SLA percentile snapshot computation and latest-metric retrieval."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.aggregation.event_handler import record_raw_event
from app.aggregation.rollups import _percentile, rebuild_rollups
from app.models import SlaSnapshot
from tests.conftest import ApiBundle


async def _seed_incidents_with_latencies(
    sf: async_sessionmaker[AsyncSession],
    base_time: datetime,
    triage_secs: list[float],
    mission_secs: list[float] | None = None,
) -> None:
    async with sf() as session:
        for idx, t_sec in enumerate(triage_secs):
            inc_id = uuid.uuid4()
            ing = base_time + timedelta(seconds=idx)
            await record_raw_event(
                session,
                event_type="incidents.created",
                event_id=inc_id,
                payload={
                    "id": str(inc_id),
                    "source": "112",
                    "severity": "high",
                    "ingested_at": ing.isoformat(),
                },
            )
            await record_raw_event(
                session,
                event_type="triage.completed",
                event_id=uuid.uuid4(),
                payload={
                    "incident_id": str(inc_id),
                    "triage_method": "rules",
                    "triage_level": "HIGH",
                    "triaged_at": (ing + timedelta(seconds=t_sec)).isoformat(),
                },
            )
            if mission_secs is not None and idx < len(mission_secs):
                await record_raw_event(
                    session,
                    event_type="mission.assigned",
                    event_id=uuid.uuid4(),
                    payload={
                        "incident_id": str(inc_id),
                        "nearest_base": "base-delhi-01",
                        "status": "assigned",
                        "assigned_at": (ing + timedelta(seconds=mission_secs[idx])).isoformat(),
                    },
                )


def test_percentile_helper_values() -> None:
    vals = [float(x) for x in range(1, 101)]
    assert _percentile(vals, 50.0) == 50.5
    assert _percentile(vals, 90.0) == 90.1
    assert _percentile(vals, 99.0) == 99.01
    assert _percentile([], 50.0) == 0.0
    assert _percentile([42.0], 99.0) == 42.0


async def test_sla_skipped_when_sample_size_below_10(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    now = datetime(2026, 12, 10, 12, 0, 0, tzinfo=UTC)
    await _seed_incidents_with_latencies(
        db_session_factory,
        base_time=now - timedelta(minutes=30),
        triage_secs=[float(i) for i in range(1, 10)],  # 9 samples < 10
    )
    await rebuild_rollups(db_session_factory, lookback_days=30, now=now)

    async with db_session_factory() as session:
        snaps = list((await session.scalars(select(SlaSnapshot))).all())
    assert snaps == []


async def test_sla_snapshots_written_when_sample_size_gte_10_and_partial_excluded(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    now = datetime(2026, 12, 10, 12, 0, 0, tzinfo=UTC)
    # 10 complete triage + mission latencies
    t_secs = [float(i * 10) for i in range(1, 11)]  # 10..100
    m_secs = [float(i * 30) for i in range(1, 11)]  # 30..300
    await _seed_incidents_with_latencies(
        db_session_factory,
        base_time=now - timedelta(hours=1),
        triage_secs=t_secs,
        mission_secs=m_secs,
    )
    # Add orphan triage event with unknown incident_id (must be excluded)
    async with db_session_factory() as session:
        await record_raw_event(
            session,
            event_type="triage.completed",
            event_id=uuid.uuid4(),
            payload={
                "incident_id": str(uuid.uuid4()),
                "triage_method": "rules",
                "triage_level": "LOW",
                "triaged_at": now.isoformat(),
            },
        )
        # Add incident missing ingested_at (must be excluded)
        await record_raw_event(
            session,
            event_type="incidents.created",
            event_id=uuid.uuid4(),
            payload={"source": "112", "severity": "low"},
        )

    await rebuild_rollups(db_session_factory, lookback_days=30, now=now)

    async with db_session_factory() as session:
        snaps = list((await session.scalars(select(SlaSnapshot))).all())
    by_name = {s.metric_name: s for s in snaps}
    assert set(by_name.keys()) == {
        "triage_latency_p50_seconds",
        "triage_latency_p90_seconds",
        "triage_latency_p99_seconds",
        "incident_to_mission_p50_seconds",
        "incident_to_mission_p90_seconds",
        "incident_to_mission_p99_seconds",
    }
    assert by_name["triage_latency_p50_seconds"].sample_size == 10
    assert by_name["triage_latency_p50_seconds"].metric_value == 55.0
    assert by_name["incident_to_mission_p50_seconds"].metric_value == 165.0
    assert by_name["incident_to_mission_p90_seconds"].metric_value == 273.0


async def test_sla_endpoint_returns_latest_per_metric(api_bundle: ApiBundle) -> None:
    t_old = datetime(2026, 12, 10, 10, 0, 0, tzinfo=UTC)
    t_new = datetime(2026, 12, 10, 12, 0, 0, tzinfo=UTC)
    async with api_bundle.session_factory() as session:
        session.add_all(
            [
                SlaSnapshot(
                    id=uuid.uuid4(),
                    computed_at=t_old,
                    metric_name="triage_latency_p50_seconds",
                    metric_value=12.0,
                    sample_size=10,
                ),
                SlaSnapshot(
                    id=uuid.uuid4(),
                    computed_at=t_new,
                    metric_name="triage_latency_p50_seconds",
                    metric_value=8.5,
                    sample_size=25,
                ),
            ]
        )
        await session.commit()

    resp = await api_bundle.client.get("/api/v1/analytics/sla")
    assert resp.status_code == 200
    metrics = resp.json()["metrics"]
    assert len(metrics) == 1
    assert metrics[0]["metric_name"] == "triage_latency_p50_seconds"
    assert metrics[0]["metric_value"] == 8.5
    assert metrics[0]["sample_size"] == 25
