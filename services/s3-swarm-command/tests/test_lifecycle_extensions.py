"""Unit tests for Phase 12 lifecycle extensions: start_in_progress, touch_mission, transitions."""

import uuid

import pytest
from sqlalchemy import select

from app.lifecycle import (
    InvalidTransition,
    MissionNotFound,
    abort_mission,
    complete_mission,
    start_in_progress,
    touch_mission,
)
from app.metrics import MISSIONS_IN_PROGRESS_TOTAL, MISSIONS_TOUCHED_TOTAL
from app.models import DroneReservation, Mission, SwarmOutbox
from tests.conftest import make_in_progress_mission, make_stuck_mission


async def test_start_in_progress_happy_and_idempotent(db_session_factory):
    _, factory = db_session_factory
    async with factory() as session:
        m = await make_stuck_mission(session, minutes_ago=5, reservations=2)

    before = MISSIONS_IN_PROGRESS_TOTAL._value.get()
    async with factory() as session:
        started = await start_in_progress(m.id, session, note="team departing")
    assert started.status == "in_progress"
    assert started.in_progress_at is not None
    assert started.last_touched_at is not None
    assert started.last_touched_at >= started.in_progress_at
    assert MISSIONS_IN_PROGRESS_TOTAL._value.get() == before + 1

    # Idempotent repeat does not increment metric
    async with factory() as session:
        again = await start_in_progress(m.id, session)
    assert again.status == "in_progress"
    assert again.in_progress_at == started.in_progress_at
    assert MISSIONS_IN_PROGRESS_TOTAL._value.get() == before + 1


@pytest.mark.parametrize("bad_status", ["completed", "aborted", "rejected"])
async def test_start_in_progress_rejects_terminal(db_session_factory, bad_status: str):
    _, factory = db_session_factory
    async with factory() as session:
        m = await make_stuck_mission(session, minutes_ago=5, reservations=0, status=bad_status)
    async with factory() as session:
        with pytest.raises(InvalidTransition):
            await start_in_progress(m.id, session)


async def test_start_in_progress_and_touch_not_found(db_session_factory):
    _, factory = db_session_factory
    async with factory() as session:
        with pytest.raises(MissionNotFound):
            await start_in_progress(uuid.uuid4(), session)
    async with factory() as session:
        with pytest.raises(MissionNotFound):
            await touch_mission(uuid.uuid4(), session)


async def test_touch_assigned_and_in_progress(db_session_factory):
    _, factory = db_session_factory
    async with factory() as session:
        assigned = await make_stuck_mission(session, minutes_ago=30, reservations=1)
        in_prog = await make_in_progress_mission(
            session, minutes_ago=60, touch_minutes_ago=50, reservations=1, unit_index_offset=5
        )
        orig_in_prog_at = in_prog.in_progress_at
        orig_touched_at = in_prog.last_touched_at

    before = MISSIONS_TOUCHED_TOTAL._value.get()
    async with factory() as session:
        t1 = await touch_mission(assigned.id, session)
    assert t1.status == "assigned"
    assert t1.in_progress_at is None
    assert t1.last_touched_at is not None

    async with factory() as session:
        t2 = await touch_mission(in_prog.id, session)
    assert t2.status == "in_progress"
    assert t2.in_progress_at == orig_in_prog_at
    assert t2.last_touched_at > orig_touched_at
    assert MISSIONS_TOUCHED_TOTAL._value.get() == before + 2


@pytest.mark.parametrize("bad_status", ["completed", "aborted", "rejected"])
async def test_touch_rejects_terminal(db_session_factory, bad_status: str):
    _, factory = db_session_factory
    async with factory() as session:
        m = await make_stuck_mission(session, minutes_ago=5, reservations=0, status=bad_status)
    async with factory() as session:
        with pytest.raises(InvalidTransition):
            await touch_mission(m.id, session)


async def test_complete_and_abort_from_in_progress_release_units(
    db_session_factory, small_registry
):
    _, factory = db_session_factory
    async with factory() as session:
        m1 = await make_in_progress_mission(
            session, minutes_ago=20, reservations=2, unit_index_offset=0
        )
        m2 = await make_in_progress_mission(
            session, minutes_ago=20, reservations=2, unit_index_offset=2
        )

    async with factory() as session:
        done = await complete_mission(m1.id, "rescued", session, small_registry)
    assert done.status == "completed"
    assert done.in_progress_at is not None
    assert done.last_touched_at is not None

    async with factory() as session:
        aborted = await abort_mission(m2.id, "weather_turn", session, small_registry)
    assert aborted.status == "aborted"
    assert aborted.abort_reason == "weather_turn"

    async with factory() as session:
        r1 = list(
            (
                await session.scalars(
                    select(DroneReservation).where(DroneReservation.mission_id == m1.id)
                )
            ).all()
        )
        r2 = list(
            (
                await session.scalars(
                    select(DroneReservation).where(DroneReservation.mission_id == m2.id)
                )
            ).all()
        )
        out1 = list(
            (
                await session.scalars(
                    select(SwarmOutbox)
                    .where(SwarmOutbox.mission_id == m1.id)
                    .order_by(SwarmOutbox.topic.asc())
                )
            ).all()
        )
        out2 = list(
            (
                await session.scalars(
                    select(SwarmOutbox)
                    .where(SwarmOutbox.mission_id == m2.id)
                    .order_by(SwarmOutbox.topic.asc())
                )
            ).all()
        )
    assert len(r1) == 2 and all(r.status == "released" for r in r1)
    assert len(r2) == 2 and all(r.status == "released" for r in r2)
    assert [o.topic for o in out1] == ["fleet.state", "mission.completed"]
    assert [o.topic for o in out2] == ["fleet.state", "mission.aborted"]


async def test_complete_and_abort_direct_from_assigned_still_work(
    db_session_factory, small_registry
):
    _, factory = db_session_factory
    async with factory() as session:
        m1 = await make_stuck_mission(session, minutes_ago=5, reservations=1, unit_index_offset=0)
        m2 = await make_stuck_mission(session, minutes_ago=5, reservations=1, unit_index_offset=1)

    async with factory() as session:
        done = await complete_mission(m1.id, "direct_ok", session, small_registry)
    async with factory() as session:
        aborted = await abort_mission(m2.id, "direct_abort", session, small_registry)

    assert done.status == "completed" and done.in_progress_at is None
    assert aborted.status == "aborted" and (await _get_in_progress(factory, m2.id)) is None


async def _get_in_progress(factory, mid):
    async with factory() as session:
        return (await session.get(Mission, mid)).in_progress_at
