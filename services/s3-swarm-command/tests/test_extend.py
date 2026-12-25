"""Unit tests for extend_mission() logic and validation (Phase 13)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.lifecycle import InvalidTransition, MissionNotFound, extend_mission
from app.metrics import MISSIONS_EXTENDED_TOTAL
from app.models import MissionEvent
from tests.conftest import make_in_progress_mission, make_stuck_mission


async def test_extend_assigned_and_in_progress_and_repeat(db_session_factory):
    _, factory = db_session_factory
    async with factory() as session:
        m_a = await make_stuck_mission(session, minutes_ago=60, reservations=1, unit_index_offset=0)
        m_ip = await make_in_progress_mission(
            session, minutes_ago=60, touch_minutes_ago=30, reservations=1, unit_index_offset=1
        )

    before = MISSIONS_EXTENDED_TOTAL._value.get()
    now_before = datetime.now(UTC)
    async with factory() as session:
        res1 = await extend_mission(m_a.id, 60, "long rescue", session)
    expected = now_before + timedelta(minutes=60)
    ov1 = res1.timeout_override_at
    ov1_utc = ov1.replace(tzinfo=UTC) if ov1.tzinfo is None else ov1.astimezone(UTC)
    assert abs((ov1_utc - expected).total_seconds()) < 5.0
    assert MISSIONS_EXTENDED_TOTAL._value.get() == before + 1

    # Extend again (resets from now, non-cumulative)
    async with factory() as session:
        res2 = await extend_mission(m_a.id, 120, None, session)
    assert res2.timeout_override_at > res1.timeout_override_at

    # Extend in_progress
    async with factory() as session:
        res_ip = await extend_mission(m_ip.id, 90, "awaiting airlift", session)
    assert res_ip.timeout_override_at is not None

    async with factory() as session:
        evs = list(
            (
                await session.scalars(
                    select(MissionEvent)
                    .where(MissionEvent.mission_id == m_a.id, MissionEvent.event_type == "extended")
                    .order_by(MissionEvent.created_at.asc())
                )
            ).all()
        )
    assert len(evs) == 2
    assert evs[0].actor == "operator"
    assert evs[0].event_data["extra_minutes"] == 60
    assert evs[0].event_data["reason"] == "long rescue"
    assert evs[1].event_data["extra_minutes"] == 120
    assert evs[1].event_data["reason"] is None


@pytest.mark.parametrize("bad_status", ["completed", "aborted", "rejected"])
async def test_extend_rejects_terminal_states(db_session_factory, bad_status: str):
    _, factory = db_session_factory
    async with factory() as session:
        m = await make_stuck_mission(session, minutes_ago=5, reservations=0, status=bad_status)
    async with factory() as session:
        with pytest.raises(InvalidTransition):
            await extend_mission(m.id, 60, "too late", session)


async def test_extend_not_found_and_validation(db_session_factory):
    _, factory = db_session_factory
    async with factory() as session:
        with pytest.raises(MissionNotFound):
            await extend_mission(uuid.uuid4(), 60, None, session)
        for bad_val in (0, -10, 1441):
            with pytest.raises(ValueError):
                await extend_mission(uuid.uuid4(), bad_val, None, session, max_extend_minutes=1440)
