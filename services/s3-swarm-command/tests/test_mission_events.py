"""Tests verifying mission_events audit records for every lifecycle path (Phase 13)."""

import uuid

import pytest
from sqlalchemy import select

from app.events import record_event
from app.lifecycle import (
    InvalidTransition,
    abort_mission,
    complete_mission,
    extend_mission,
    start_in_progress,
    touch_mission,
)
from app.models import MissionEvent
from app.schemas import DispatchReadyIn, IncidentIn, RecommendedAssetsIn
from app.service import process_dispatch_ready
from app.sweeper import sweep_once
from tests.conftest import FakeS1Client, backdate_mission_assigned_at


async def test_record_event_rejects_unknown_actor(db_session_factory):
    _, factory = db_session_factory
    async with factory() as session:
        with pytest.raises(ValueError):
            await record_event(session, uuid.uuid4(), "assigned", "unknown_actor")


async def test_full_pipeline_and_lifecycle_event_trail(
    db_session_factory,
    small_registry,
    api_client,
):
    app = api_client._transport.app
    s1: FakeS1Client = app.state.s1_client
    factory = app.state.session_factory
    registry = app.state.fleet_registry
    planner = app.state.planner

    # 1. Assign via service.py
    inc_ok = uuid.uuid4()
    s1.incidents[str(inc_ok)] = IncidentIn(
        id=inc_ok, latitude=28.6139, longitude=77.2090, incident_type="flood", severity="low"
    )
    d_ok = DispatchReadyIn(
        id=uuid.uuid4(),
        incident_id=inc_ok,
        triage_result_id=uuid.uuid4(),
        nearest_base="base-delhi-01",
        distance_km=5.0,
        recommended_assets=RecommendedAssetsIn(drones=1, personnel=0, equipment=[]),
    )
    async with factory() as session:
        m_ok = await process_dispatch_ready(
            d_ok, session, s1_client=s1, registry=registry, planner=planner
        )

    # 2. Reject via service.py
    inc_rej = uuid.uuid4()
    s1.incidents[str(inc_rej)] = IncidentIn(
        id=inc_rej, latitude=28.6139, longitude=77.2090, incident_type="flood", severity="low"
    )
    d_rej = DispatchReadyIn(
        id=uuid.uuid4(),
        incident_id=inc_rej,
        triage_result_id=uuid.uuid4(),
        nearest_base="base-delhi-01",
        distance_km=5.0,
        recommended_assets=RecommendedAssetsIn(drones=99, personnel=0, equipment=[]),
    )
    async with factory() as session:
        m_rej = await process_dispatch_ready(
            d_rej, session, s1_client=s1, registry=registry, planner=planner
        )

    # 3. Run in_progress -> touch x2 -> extend -> complete
    async with factory() as session:
        await start_in_progress(m_ok.id, session, note="go")
    async with factory() as session:
        await touch_mission(m_ok.id, session, note="ping 1")
    async with factory() as session:
        await touch_mission(m_ok.id, session, note="ping 2")
    async with factory() as session:
        await extend_mission(m_ok.id, 60, "extra time", session)
    async with factory() as session:
        await complete_mission(m_ok.id, "done", session, registry, actor="operator")

    # Failed transition must not write an event
    async with factory() as session:
        with pytest.raises(InvalidTransition):
            await abort_mission(m_ok.id, "invalid", session, registry)

    # 4. Sweeper abort records actor='sweeper'
    inc_sw = uuid.uuid4()
    s1.incidents[str(inc_sw)] = IncidentIn(
        id=inc_sw, latitude=28.6139, longitude=77.2090, incident_type="flood", severity="low"
    )
    d_sw = DispatchReadyIn(
        id=uuid.uuid4(),
        incident_id=inc_sw,
        triage_result_id=uuid.uuid4(),
        nearest_base="base-delhi-01",
        distance_km=5.0,
        recommended_assets=RecommendedAssetsIn(drones=1, personnel=0, equipment=[]),
    )
    async with factory() as session:
        m_sw = await process_dispatch_ready(
            d_sw, session, s1_client=s1, registry=registry, planner=planner
        )
        await backdate_mission_assigned_at(m_sw.id, 200, session)

    assert await sweep_once(factory, registry, app.state.settings) == 1

    async with factory() as session:
        ev_ok = list(
            (
                await session.scalars(
                    select(MissionEvent)
                    .where(MissionEvent.mission_id == m_ok.id)
                    .order_by(MissionEvent.created_at.asc())
                )
            ).all()
        )
        ev_rej = list(
            (
                await session.scalars(
                    select(MissionEvent)
                    .where(MissionEvent.mission_id == m_rej.id)
                    .order_by(MissionEvent.created_at.asc())
                )
            ).all()
        )
        ev_sw = list(
            (
                await session.scalars(
                    select(MissionEvent)
                    .where(MissionEvent.mission_id == m_sw.id)
                    .order_by(MissionEvent.created_at.asc())
                )
            ).all()
        )

    assert [(e.event_type, e.actor) for e in ev_ok] == [
        ("assigned", "pipeline"),
        ("in_progress", "operator"),
        ("touched", "operator"),
        ("touched", "operator"),
        ("extended", "operator"),
        ("completed", "operator"),
    ]
    assert [e.created_at for e in ev_ok] == sorted(e.created_at for e in ev_ok)
    assert [(e.event_type, e.actor) for e in ev_rej] == [("rejected", "pipeline")]
    assert [(e.event_type, e.actor) for e in ev_sw] == [
        ("assigned", "pipeline"),
        ("aborted", "sweeper"),
    ]
