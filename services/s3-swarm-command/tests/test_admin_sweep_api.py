"""API tests for POST /api/v1/admin/sweep (Phase 13)."""

import asyncio

from sqlalchemy import select

from app.metrics import TIMEOUT_SWEEPER_MANUAL_RUNS_TOTAL
from app.models import Mission, MissionEvent
from app.sweeper import reset_sweeper_state, sweep_once_detailed
from tests.conftest import make_stuck_mission

AUTH = {"X-API-Key": "dev-key-change-me"}


async def test_admin_sweep_auth_empty_and_stuck_does_not_mutate_health(api_client):
    reset_sweeper_state()
    app = api_client._transport.app

    assert (await api_client.post("/api/v1/admin/sweep")).status_code == 401
    assert (
        await api_client.post("/api/v1/admin/sweep", headers={"X-API-Key": "wrong"})
    ).status_code == 401

    before_manual = TIMEOUT_SWEEPER_MANUAL_RUNS_TOTAL._value.get()
    r_empty = await api_client.post("/api/v1/admin/sweep", headers=AUTH)
    assert r_empty.status_code == 200
    assert r_empty.json()["aborted_count"] == 0
    assert r_empty.json()["details"] == []
    assert "swept_at" in r_empty.json()
    assert TIMEOUT_SWEEPER_MANUAL_RUNS_TOTAL._value.get() == before_manual + 1

    # Background sweeper state remains untouched (last_run_completed_at still None)
    h1 = (await api_client.get("/health")).json()
    assert h1["timeout_sweeper"]["last_run_completed_at"] is None

    async with app.state.session_factory() as session:
        m1 = await make_stuck_mission(session, minutes_ago=180, reservations=1, unit_index_offset=0)
        m2 = await make_stuck_mission(session, minutes_ago=200, reservations=1, unit_index_offset=1)

    r_two = await api_client.post("/api/v1/admin/sweep", headers=AUTH)
    assert r_two.status_code == 200
    body = r_two.json()
    assert body["aborted_count"] == 2
    assert len(body["details"]) == 2
    assert all(d["action"] == "aborted" for d in body["details"])

    async with app.state.session_factory() as session:
        for mid in (m1.id, m2.id):
            ev = await session.scalar(
                select(MissionEvent).where(
                    MissionEvent.mission_id == mid, MissionEvent.event_type == "aborted"
                )
            )
            assert ev is not None and ev.actor == "sweeper"


async def test_concurrent_manual_and_background_sweep_abort_once(api_client):
    app = api_client._transport.app
    async with app.state.session_factory() as session:
        m = await make_stuck_mission(session, minutes_ago=200, reservations=2)

    await asyncio.gather(
        api_client.post("/api/v1/admin/sweep", headers=AUTH),
        sweep_once_detailed(
            app.state.session_factory,
            app.state.fleet_registry,
            app.state.settings,
            update_health_state=True,
        ),
    )

    async with app.state.session_factory() as session:
        refreshed = await session.get(Mission, m.id)
        evs = list(
            (
                await session.scalars(
                    select(MissionEvent).where(
                        MissionEvent.mission_id == m.id, MissionEvent.event_type == "aborted"
                    )
                )
            ).all()
        )
    assert refreshed.status == "aborted"
    assert len(evs) == 1
