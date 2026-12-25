"""Unit and concurrency tests for S3 mission auto-timeout sweeper (Phase 10)."""

import asyncio

import pytest
import structlog.testing
from pydantic import ValidationError
from sqlalchemy import func, select

from app.config import Settings
from app.lifecycle import complete_mission
from app.metrics import (
    MISSIONS_AUTO_ABORTED_TOTAL,
    TIMEOUT_SWEEPER_LAST_RUN_TIMESTAMP,
    TIMEOUT_SWEEPER_RUNS_TOTAL,
)
from app.models import DroneReservation, Mission, SwarmOutbox
from app.sweeper import get_sweeper_status, reset_sweeper_state, sweep_once
from tests.conftest import make_stuck_mission


def _test_settings(**overrides) -> Settings:
    defaults = {
        "S3_MISSION_TIMEOUT_MINUTES": 120,
        "S3_TIMEOUT_SWEEPER_ENABLED": True,
        "S3_TIMEOUT_SWEEPER_POLL_SECONDS": 60,
        "S3_TIMEOUT_SWEEPER_BATCH_SIZE": 50,
        "S3_TIMEOUT_SWEEPER_DRY_RUN": False,
        "S3_EVENT_BUS_MODE": "null",
        "S3_OUTBOX_ENABLED": False,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def test_settings_rejects_invalid_timeout_and_poll():
    with pytest.raises(ValidationError):
        _test_settings(S3_MISSION_TIMEOUT_MINUTES=0)
    with pytest.raises(ValidationError):
        _test_settings(S3_MISSION_TIMEOUT_MINUTES=-5)
    with pytest.raises(ValidationError):
        _test_settings(S3_TIMEOUT_SWEEPER_POLL_SECONDS=0)
    with pytest.raises(ValidationError):
        _test_settings(S3_TIMEOUT_SWEEPER_BATCH_SIZE=0)


async def test_sweep_once_aborts_single_stuck_mission(db_session_factory, small_registry):
    reset_sweeper_state()
    _, factory = db_session_factory
    settings = _test_settings(S3_MISSION_TIMEOUT_MINUTES=120)

    async with factory() as session:
        mission = await make_stuck_mission(session, minutes_ago=121, reservations=3)

    count = await sweep_once(factory, small_registry, settings)
    assert count == 1

    async with factory() as session:
        refreshed = await session.get(Mission, mission.id)
        assert refreshed is not None
        assert refreshed.status == "aborted"
        assert refreshed.aborted_at is not None
        assert refreshed.abort_reason == "auto_timeout_120m"

        res_rows = list(
            (
                await session.scalars(
                    select(DroneReservation).where(DroneReservation.mission_id == mission.id)
                )
            ).all()
        )
        assert len(res_rows) == 3
        assert all(r.status == "released" and r.released_at is not None for r in res_rows)

        outbox_rows = list(
            (
                await session.scalars(
                    select(SwarmOutbox)
                    .where(SwarmOutbox.mission_id == mission.id)
                    .order_by(SwarmOutbox.topic.asc())
                )
            ).all()
        )
        assert [row.topic for row in outbox_rows] == ["fleet.state", "mission.aborted"]
        aborted_evt = outbox_rows[1].payload
        assert aborted_evt["abort_reason"] == "auto_timeout_120m"
        assert aborted_evt["status"] == "aborted"
        assert outbox_rows[0].payload["reason"] == "mission_aborted"


async def test_sweep_once_skips_young_missions(db_session_factory, small_registry):
    reset_sweeper_state()
    _, factory = db_session_factory
    settings = _test_settings(S3_MISSION_TIMEOUT_MINUTES=120)

    async with factory() as session:
        mission = await make_stuck_mission(session, minutes_ago=119, reservations=2)

    count = await sweep_once(factory, small_registry, settings)
    assert count == 0

    async with factory() as session:
        refreshed = await session.get(Mission, mission.id)
        assert refreshed.status == "assigned"
        outbox_cnt = await session.scalar(select(func.count(SwarmOutbox.id)))
        assert int(outbox_cnt or 0) == 0


async def test_sweep_once_skips_completed_missions(db_session_factory, small_registry):
    reset_sweeper_state()
    _, factory = db_session_factory
    settings = _test_settings(S3_MISSION_TIMEOUT_MINUTES=120)

    async with factory() as session:
        mission = await make_stuck_mission(
            session, minutes_ago=240, reservations=1, status="completed"
        )

    count = await sweep_once(factory, small_registry, settings)
    assert count == 0
    async with factory() as session:
        refreshed = await session.get(Mission, mission.id)
        assert refreshed.status == "completed"


async def test_sweep_once_skips_rejected_missions(db_session_factory, small_registry):
    reset_sweeper_state()
    _, factory = db_session_factory
    settings = _test_settings(S3_MISSION_TIMEOUT_MINUTES=120)

    async with factory() as session:
        mission = await make_stuck_mission(
            session, minutes_ago=240, reservations=0, status="rejected"
        )

    count = await sweep_once(factory, small_registry, settings)
    assert count == 0
    async with factory() as session:
        refreshed = await session.get(Mission, mission.id)
        assert refreshed.status == "rejected"


async def test_sweep_once_respects_batch_size(db_session_factory, small_registry):
    reset_sweeper_state()
    _, factory = db_session_factory
    settings = _test_settings(S3_MISSION_TIMEOUT_MINUTES=120, S3_TIMEOUT_SWEEPER_BATCH_SIZE=2)

    async with factory() as session:
        for i in range(5):
            await make_stuck_mission(
                session,
                minutes_ago=200 + i * 5,
                reservations=1,
                unit_index_offset=i,
            )

    assert await sweep_once(factory, small_registry, settings) == 2
    assert await sweep_once(factory, small_registry, settings) == 2
    assert await sweep_once(factory, small_registry, settings) == 1
    assert await sweep_once(factory, small_registry, settings) == 0


async def test_sweep_once_aborts_oldest_first(db_session_factory, small_registry):
    reset_sweeper_state()
    _, factory = db_session_factory
    settings = _test_settings(S3_MISSION_TIMEOUT_MINUTES=120, S3_TIMEOUT_SWEEPER_BATCH_SIZE=1)

    async with factory() as session:
        m_newest = await make_stuck_mission(
            session, minutes_ago=121, reservations=1, unit_index_offset=0
        )
        m_mid = await make_stuck_mission(
            session, minutes_ago=123, reservations=1, unit_index_offset=1
        )
        m_oldest = await make_stuck_mission(
            session, minutes_ago=125, reservations=1, unit_index_offset=2
        )

    assert await sweep_once(factory, small_registry, settings) == 1
    async with factory() as session:
        assert (await session.get(Mission, m_oldest.id)).status == "aborted"
        assert (await session.get(Mission, m_mid.id)).status == "assigned"
        assert (await session.get(Mission, m_newest.id)).status == "assigned"


async def test_sweep_once_dry_run_no_writes(db_session_factory, small_registry, capsys):
    reset_sweeper_state()
    _, factory = db_session_factory
    settings = _test_settings(S3_MISSION_TIMEOUT_MINUTES=120, S3_TIMEOUT_SWEEPER_DRY_RUN=True)

    async with factory() as session:
        mission = await make_stuck_mission(session, minutes_ago=180, reservations=2)

    with structlog.testing.capture_logs() as logs:
        count = await sweep_once(factory, small_registry, settings)

    captured = capsys.readouterr().out
    assert count == 1
    assert (
        any(entry.get("event") == "s3.timeout_sweeper.dry_run_would_abort" for entry in logs)
        or "s3.timeout_sweeper.dry_run_would_abort" in captured
    )

    async with factory() as session:
        refreshed = await session.get(Mission, mission.id)
        assert refreshed.status == "assigned"
        outbox_cnt = await session.scalar(select(func.count(SwarmOutbox.id)))
        assert int(outbox_cnt or 0) == 0


async def test_sweep_once_handles_concurrent_complete(db_session_factory, small_registry):
    reset_sweeper_state()
    _, factory = db_session_factory
    settings = _test_settings(S3_MISSION_TIMEOUT_MINUTES=120)

    async with factory() as session:
        mission = await make_stuck_mission(session, minutes_ago=180, reservations=2)

    async def _complete():
        try:
            async with factory() as c_session:
                await complete_mission(mission.id, "manual", c_session, small_registry)
        except Exception:
            # Expected if sweeper wins the conditional status='assigned' UPDATE.
            return

    await asyncio.gather(_complete(), sweep_once(factory, small_registry, settings))

    async with factory() as session:
        refreshed = await session.get(Mission, mission.id)
        assert refreshed.status in {"completed", "aborted"}
        if refreshed.status == "completed":
            assert refreshed.abort_reason is None
        else:
            assert refreshed.abort_reason == "auto_timeout_120m"


async def test_sweep_once_no_stuck_missions(db_session_factory, small_registry):
    reset_sweeper_state()
    _, factory = db_session_factory
    settings = _test_settings(S3_MISSION_TIMEOUT_MINUTES=120)

    before_aborted = MISSIONS_AUTO_ABORTED_TOTAL._value.get()
    count = await sweep_once(factory, small_registry, settings)
    after_aborted = MISSIONS_AUTO_ABORTED_TOTAL._value.get()

    assert count == 0
    assert after_aborted == before_aborted


async def test_sweep_once_updates_metrics(db_session_factory, small_registry):
    reset_sweeper_state()
    _, factory = db_session_factory
    settings = _test_settings(S3_MISSION_TIMEOUT_MINUTES=120)

    async with factory() as session:
        for i in range(3):
            await make_stuck_mission(
                session, minutes_ago=180 + i, reservations=1, unit_index_offset=i
            )

    before_aborted = MISSIONS_AUTO_ABORTED_TOTAL._value.get()
    before_runs = TIMEOUT_SWEEPER_RUNS_TOTAL.labels(result="ok")._value.get()

    count = await sweep_once(factory, small_registry, settings)
    assert count == 3
    assert MISSIONS_AUTO_ABORTED_TOTAL._value.get() - before_aborted == 3
    assert TIMEOUT_SWEEPER_RUNS_TOTAL.labels(result="ok")._value.get() - before_runs == 1
    assert TIMEOUT_SWEEPER_LAST_RUN_TIMESTAMP._value.get() > 0


async def test_sweep_once_updates_last_run_state(db_session_factory, small_registry):
    reset_sweeper_state()
    _, factory = db_session_factory
    settings = _test_settings(S3_MISSION_TIMEOUT_MINUTES=120)

    await sweep_once(factory, small_registry, settings)
    st = get_sweeper_status(settings, uptime_seconds=5.0)
    assert st["last_run_started_at"] is not None
    assert st["last_run_completed_at"] is not None
    assert st["last_run_completed_at"] >= st["last_run_started_at"]
    assert st["last_run_result"] == "ok"
    assert st["status"] == "running"
