"""Tests for Phase 12 two-criteria sweeper (assigned vs in_progress timeouts)."""

import asyncio

from app.config import Settings
from app.lifecycle import touch_mission
from app.models import Mission
from app.sweeper import reset_sweeper_state, sweep_once
from tests.conftest import (
    backdate_last_touched_at,
    make_in_progress_mission,
    make_stuck_mission,
)


def _settings(**overrides) -> Settings:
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


async def test_assigned_untouched_aborts_with_assigned_reason(db_session_factory, small_registry):
    reset_sweeper_state()
    _, factory = db_session_factory
    async with factory() as session:
        m = await make_stuck_mission(session, minutes_ago=125, reservations=2)

    assert await sweep_once(factory, small_registry, _settings()) == 1
    async with factory() as session:
        row = await session.get(Mission, m.id)
    assert row.status == "aborted"
    assert row.abort_reason == "auto_timeout_120m"


async def test_assigned_recently_touched_is_not_aborted(db_session_factory, small_registry):
    reset_sweeper_state()
    _, factory = db_session_factory
    async with factory() as session:
        m = await make_stuck_mission(session, minutes_ago=180, reservations=2)
        await touch_mission(m.id, session)

    assert await sweep_once(factory, small_registry, _settings()) == 0
    async with factory() as session:
        row = await session.get(Mission, m.id)
    assert row.status == "assigned"


async def test_assigned_young_not_aborted(db_session_factory, small_registry):
    reset_sweeper_state()
    _, factory = db_session_factory
    async with factory() as session:
        m = await make_stuck_mission(session, minutes_ago=30, reservations=1)

    assert await sweep_once(factory, small_registry, _settings()) == 0
    async with factory() as session:
        assert (await session.get(Mission, m.id)).status == "assigned"


async def test_in_progress_timeout_uses_distinct_reason(db_session_factory, small_registry):
    reset_sweeper_state()
    _, factory = db_session_factory
    async with factory() as session:
        m = await make_in_progress_mission(
            session, minutes_ago=180, touch_minutes_ago=121, reservations=2
        )

    assert await sweep_once(factory, small_registry, _settings()) == 1
    async with factory() as session:
        row = await session.get(Mission, m.id)
    assert row.status == "aborted"
    assert row.abort_reason == "auto_timeout_in_progress_120m"


async def test_in_progress_recently_touched_not_aborted(db_session_factory, small_registry):
    reset_sweeper_state()
    _, factory = db_session_factory
    async with factory() as session:
        m = await make_in_progress_mission(
            session, minutes_ago=300, touch_minutes_ago=119, reservations=2
        )

    assert await sweep_once(factory, small_registry, _settings()) == 0
    async with factory() as session:
        assert (await session.get(Mission, m.id)).status == "in_progress"


async def test_mixed_batch_interleaves_oldest_first(db_session_factory, small_registry):
    reset_sweeper_state()
    _, factory = db_session_factory
    async with factory() as session:
        m_assigned_old = await make_stuck_mission(
            session, minutes_ago=200, reservations=1, unit_index_offset=0
        )
        m_in_prog_mid = await make_in_progress_mission(
            session,
            minutes_ago=250,
            touch_minutes_ago=160,
            reservations=1,
            unit_index_offset=1,
        )
        m_assigned_newer = await make_stuck_mission(
            session, minutes_ago=140, reservations=1, unit_index_offset=2
        )

    cfg = _settings(S3_TIMEOUT_SWEEPER_BATCH_SIZE=2)
    assert await sweep_once(factory, small_registry, cfg) == 2

    async with factory() as session:
        r_old = await session.get(Mission, m_assigned_old.id)
        r_mid = await session.get(Mission, m_in_prog_mid.id)
        r_new = await session.get(Mission, m_assigned_newer.id)

    assert r_old.status == "aborted" and r_old.abort_reason == "auto_timeout_120m"
    assert r_mid.status == "aborted" and r_mid.abort_reason == "auto_timeout_in_progress_120m"
    assert r_new.status == "assigned"

    assert await sweep_once(factory, small_registry, cfg) == 1
    async with factory() as session:
        assert (await session.get(Mission, m_assigned_newer.id)).status == "aborted"


async def test_concurrent_touch_during_sweep_no_error(db_session_factory, small_registry):
    reset_sweeper_state()
    _, factory = db_session_factory
    async with factory() as session:
        m = await make_in_progress_mission(
            session, minutes_ago=180, touch_minutes_ago=125, reservations=2
        )

    async def _touch():
        try:
            async with factory() as ts:
                await touch_mission(m.id, ts)
        except Exception:
            return

    await asyncio.gather(_touch(), sweep_once(factory, small_registry, _settings()))

    async with factory() as session:
        row = await session.get(Mission, m.id)
    assert row.status in {"in_progress", "aborted"}

    # Ensure backdate helper works cleanly for boundary test
    if row.status == "in_progress":
        async with factory() as session:
            await backdate_last_touched_at(m.id, 130, session)
        assert await sweep_once(factory, small_registry, _settings()) == 1
