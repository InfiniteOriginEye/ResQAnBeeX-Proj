"""API tests for POST /api/v1/missions/{id}/complete and /abort (auth, validation, transitions)."""

import uuid

from app.schemas import DispatchReadyIn, IncidentIn, RecommendedAssetsIn
from app.service import process_dispatch_ready

AUTH = {"X-API-Key": "dev-key-change-me"}


async def _seed_mission(api_client, drones: int = 1):
    app = api_client._transport.app
    inc_id = uuid.uuid4()
    app.state.s1_client.incidents[str(inc_id)] = IncidentIn(
        id=inc_id,
        latitude=28.6139,
        longitude=77.2090,
        incident_type="flood",
        severity="high",
    )
    async with app.state.session_factory() as session:
        return await process_dispatch_ready(
            DispatchReadyIn(
                id=uuid.uuid4(),
                incident_id=inc_id,
                triage_result_id=uuid.uuid4(),
                nearest_base="base-delhi-01",
                distance_km=5.0,
                recommended_assets=RecommendedAssetsIn(drones=drones, personnel=0, equipment=[]),
            ),
            session,
            s1_client=app.state.s1_client,
            registry=app.state.fleet_registry,
            planner=app.state.planner,
        )


async def test_complete_and_abort_api_auth_validation_and_transitions(api_client):
    m = await _seed_mission(api_client, drones=1)
    assert m is not None

    # Auth checks
    assert (await api_client.post(f"/api/v1/missions/{m.id}/complete")).status_code == 401
    assert (
        await api_client.post(f"/api/v1/missions/{m.id}/complete", headers={"X-API-Key": "wrong"})
    ).status_code == 401

    # Validation checks
    assert (
        await api_client.post(
            f"/api/v1/missions/{m.id}/complete",
            json={"completion_reason": ""},
            headers=AUTH,
        )
    ).status_code == 422
    assert (
        await api_client.post(
            f"/api/v1/missions/{m.id}/complete",
            json={"completion_reason": "x" * 201},
            headers=AUTH,
        )
    ).status_code == 422

    # Unknown id -> 404
    assert (
        await api_client.post(f"/api/v1/missions/{uuid.uuid4()}/complete", headers=AUTH)
    ).status_code == 404

    # Default empty body -> 200 ("unspecified")
    ok = await api_client.post(f"/api/v1/missions/{m.id}/complete", headers=AUTH)
    assert ok.status_code == 200
    assert ok.json()["status"] == "completed"
    assert ok.json()["completion_reason"] == "unspecified"

    # Idempotent repeat -> 200; abort after complete -> 409
    assert (
        await api_client.post(f"/api/v1/missions/{m.id}/complete", headers=AUTH)
    ).status_code == 200
    assert (
        await api_client.post(f"/api/v1/missions/{m.id}/abort", headers=AUTH)
    ).status_code == 409

    # Abort happy path + invalid complete after abort
    m2 = await _seed_mission(api_client, drones=1)
    assert m2 is not None
    ab = await api_client.post(
        f"/api/v1/missions/{m2.id}/abort", json={"abort_reason": "weather"}, headers=AUTH
    )
    assert ab.status_code == 200 and ab.json()["status"] == "aborted"
    assert (
        await api_client.post(f"/api/v1/missions/{m2.id}/complete", headers=AUTH)
    ).status_code == 409

    # Rejected mission -> 409 on both complete and abort
    m_rej = await _seed_mission(api_client, drones=99)
    assert m_rej is not None and m_rej.status == "rejected"
    assert (
        await api_client.post(f"/api/v1/missions/{m_rej.id}/complete", headers=AUTH)
    ).status_code == 409
    assert (
        await api_client.post(f"/api/v1/missions/{m_rej.id}/abort", headers=AUTH)
    ).status_code == 409
