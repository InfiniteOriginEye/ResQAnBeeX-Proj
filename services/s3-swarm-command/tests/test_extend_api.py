"""API tests for POST /api/v1/missions/{id}/extend (Phase 13)."""

import uuid

from sqlalchemy import select

from app.models import MissionEvent
from tests.conftest import make_in_progress_mission, make_stuck_mission

AUTH = {"X-API-Key": "dev-key-change-me"}


async def test_extend_api_full_matrix(api_client):
    app = api_client._transport.app
    async with app.state.session_factory() as session:
        m_a = await make_stuck_mission(session, minutes_ago=60, reservations=1, unit_index_offset=0)
        m_ip = await make_in_progress_mission(
            session, minutes_ago=60, touch_minutes_ago=30, reservations=1, unit_index_offset=1
        )
        m_done = await make_stuck_mission(
            session, minutes_ago=5, reservations=0, status="completed"
        )

    # Auth
    assert (
        await api_client.post(f"/api/v1/missions/{m_a.id}/extend", json={"extra_minutes": 60})
    ).status_code == 401
    assert (
        await api_client.post(
            f"/api/v1/missions/{m_a.id}/extend",
            json={"extra_minutes": 60},
            headers={"X-API-Key": "bad"},
        )
    ).status_code == 401

    # 404 & 409
    assert (
        await api_client.post(
            f"/api/v1/missions/{uuid.uuid4()}/extend", json={"extra_minutes": 60}, headers=AUTH
        )
    ).status_code == 404
    assert (
        await api_client.post(
            f"/api/v1/missions/{m_done.id}/extend", json={"extra_minutes": 60}, headers=AUTH
        )
    ).status_code == 409

    # 422 validation
    assert (
        await api_client.post(f"/api/v1/missions/{m_a.id}/extend", json={}, headers=AUTH)
    ).status_code == 422
    assert (
        await api_client.post(
            f"/api/v1/missions/{m_a.id}/extend", json={"extra_minutes": 0}, headers=AUTH
        )
    ).status_code == 422
    assert (
        await api_client.post(
            f"/api/v1/missions/{m_a.id}/extend", json={"extra_minutes": 1441}, headers=AUTH
        )
    ).status_code == 422
    assert (
        await api_client.post(
            f"/api/v1/missions/{m_a.id}/extend",
            json={"extra_minutes": 30, "reason": "x" * 201},
            headers=AUTH,
        )
    ).status_code == 422

    # Valid assigned + reason
    r1 = await api_client.post(
        f"/api/v1/missions/{m_a.id}/extend",
        json={"extra_minutes": 180, "reason": "floodwater still rising"},
        headers=AUTH,
    )
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["timeout_override_at"] is not None
    assert body1["effective_timeout_at"] is not None

    # Valid in_progress
    r2 = await api_client.post(
        f"/api/v1/missions/{m_ip.id}/extend",
        json={"extra_minutes": 60},
        headers=AUTH,
    )
    assert r2.status_code == 200
    assert r2.json()["timeout_override_at"] is not None

    async with app.state.session_factory() as session:
        ev = await session.scalar(
            select(MissionEvent).where(
                MissionEvent.mission_id == m_a.id, MissionEvent.event_type == "extended"
            )
        )
    assert ev is not None and ev.event_data["reason"] == "floodwater still rising"
