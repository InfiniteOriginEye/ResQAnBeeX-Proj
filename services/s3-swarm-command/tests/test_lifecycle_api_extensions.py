"""API tests for Phase 12 POST /in-progress, POST /touch, and complete/abort from in_progress."""

import uuid

from tests.conftest import make_stuck_mission

AUTH_HEADERS = {"X-API-Key": "dev-key-change-me"}


async def test_in_progress_and_touch_endpoints_full_matrix(api_client):
    app = api_client._transport.app
    async with app.state.session_factory() as session:
        m_main = await make_stuck_mission(
            session, minutes_ago=5, reservations=2, unit_index_offset=0
        )
        m_assigned_touch = await make_stuck_mission(
            session, minutes_ago=5, reservations=1, unit_index_offset=2
        )
        m_abort = await make_stuck_mission(
            session, minutes_ago=5, reservations=1, unit_index_offset=3
        )
        m_done = await make_stuck_mission(
            session, minutes_ago=5, reservations=0, status="completed"
        )

    # Auth checks
    assert (await api_client.post(f"/api/v1/missions/{m_main.id}/in-progress")).status_code == 401
    assert (
        await api_client.post(
            f"/api/v1/missions/{m_main.id}/in-progress",
            headers={"X-API-Key": "wrong"},
        )
    ).status_code == 401
    assert (await api_client.post(f"/api/v1/missions/{m_main.id}/touch")).status_code == 401

    # Not found checks
    unknown = uuid.uuid4()
    assert (
        await api_client.post(f"/api/v1/missions/{unknown}/in-progress", headers=AUTH_HEADERS)
    ).status_code == 404
    assert (
        await api_client.post(f"/api/v1/missions/{unknown}/touch", headers=AUTH_HEADERS)
    ).status_code == 404

    # Terminal rejections
    assert (
        await api_client.post(f"/api/v1/missions/{m_done.id}/in-progress", headers=AUTH_HEADERS)
    ).status_code == 409
    assert (
        await api_client.post(f"/api/v1/missions/{m_done.id}/touch", headers=AUTH_HEADERS)
    ).status_code == 409

    # Start in_progress with optional note
    r_ip = await api_client.post(
        f"/api/v1/missions/{m_main.id}/in-progress",
        json={"note": "crew deployed"},
        headers=AUTH_HEADERS,
    )
    assert r_ip.status_code == 200
    body_ip = r_ip.json()
    assert body_ip["status"] == "in_progress"
    assert body_ip["in_progress_at"] is not None
    assert body_ip["last_touched_at"] is not None

    # Idempotent repeat
    r_ip_again = await api_client.post(
        f"/api/v1/missions/{m_main.id}/in-progress",
        headers=AUTH_HEADERS,
    )
    assert r_ip_again.status_code == 200
    assert r_ip_again.json()["in_progress_at"] == body_ip["in_progress_at"]

    # Touch in_progress
    r_touch_ip = await api_client.post(
        f"/api/v1/missions/{m_main.id}/touch",
        json={"note": "telemetry ok"},
        headers=AUTH_HEADERS,
    )
    assert r_touch_ip.status_code == 200
    assert r_touch_ip.json()["status"] == "in_progress"
    assert r_touch_ip.json()["in_progress_at"] == body_ip["in_progress_at"]

    # Touch from assigned keeps status='assigned'
    r_touch_a = await api_client.post(
        f"/api/v1/missions/{m_assigned_touch.id}/touch",
        headers=AUTH_HEADERS,
    )
    assert r_touch_a.status_code == 200
    assert r_touch_a.json()["status"] == "assigned"
    assert r_touch_a.json()["in_progress_at"] is None
    assert r_touch_a.json()["last_touched_at"] is not None

    # Complete from in_progress
    r_complete = await api_client.post(
        f"/api/v1/missions/{m_main.id}/complete",
        json={"completion_reason": "evac_complete"},
        headers=AUTH_HEADERS,
    )
    assert r_complete.status_code == 200
    assert r_complete.json()["status"] == "completed"

    # Transition m_abort to in_progress then abort
    assert (
        await api_client.post(f"/api/v1/missions/{m_abort.id}/in-progress", headers=AUTH_HEADERS)
    ).status_code == 200
    r_abort = await api_client.post(
        f"/api/v1/missions/{m_abort.id}/abort",
        json={"abort_reason": "unsafe_wind"},
        headers=AUTH_HEADERS,
    )
    assert r_abort.status_code == 200
    assert r_abort.json()["status"] == "aborted"
