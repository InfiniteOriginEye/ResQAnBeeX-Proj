"""Tests confirming sweeper respects timeout_override_at floor (Phase 13)."""

from app.config import Settings
from app.models import Mission
from app.sweeper import reset_sweeper_state, sweep_once
from tests.conftest import (
    backdate_timeout_override_at,
    make_in_progress_mission,
    make_stuck_mission,
)


def _cfg() -> Settings:
    return Settings(
        S3_MISSION_TIMEOUT_MINUTES=120,
        S3_TIMEOUT_SWEEPER_ENABLED=True,
        S3_TIMEOUT_SWEEPER_POLL_SECONDS=60,
        S3_TIMEOUT_SWEEPER_BATCH_SIZE=50,
        S3_TIMEOUT_SWEEPER_DRY_RUN=False,
        S3_EVENT_BUS_MODE="null",
        S3_OUTBOX_ENABLED=False,
    )


async def test_assigned_override_future_vs_past(db_session_factory, small_registry):
    reset_sweeper_state()
    _, factory = db_session_factory
    async with factory() as session:
        m = await make_stuck_mission(session, minutes_ago=200, reservations=1)
        await backdate_timeout_override_at(m.id, -60, session)  # +60m future

    assert await sweep_once(factory, small_registry, _cfg()) == 0
    async with factory() as session:
        assert (await session.get(Mission, m.id)).status == "assigned"
        await backdate_timeout_override_at(m.id, 1, session)  # -1m past

    assert await sweep_once(factory, small_registry, _cfg()) == 1
    async with factory() as session:
        assert (await session.get(Mission, m.id)).status == "aborted"


async def test_in_progress_override_future_vs_past(db_session_factory, small_registry):
    reset_sweeper_state()
    _, factory = db_session_factory
    async with factory() as session:
        m = await make_in_progress_mission(
            session, minutes_ago=240, touch_minutes_ago=200, reservations=1
        )
        await backdate_timeout_override_at(m.id, -45, session)  # future

    assert await sweep_once(factory, small_registry, _cfg()) == 0
    async with factory() as session:
        await backdate_timeout_override_at(m.id, 5, session)  # past

    assert await sweep_once(factory, small_registry, _cfg()) == 1
    async with factory() as session:
        row = await session.get(Mission, m.id)
    assert row.status == "aborted"
    assert row.abort_reason == "auto_timeout_in_progress_120m"


async def test_recent_touch_protects_even_with_past_override(db_session_factory, small_registry):
    reset_sweeper_state()
    _, factory = db_session_factory
    async with factory() as session:
        m = await make_in_progress_mission(
            session, minutes_ago=240, touch_minutes_ago=10, reservations=1
        )
        await backdate_timeout_override_at(m.id, 5, session)  # past override, but fresh touch

    assert await sweep_once(factory, small_registry, _cfg()) == 0
    async with factory() as session:
        assert (await session.get(Mission, m.id)).status == "in_progress"
