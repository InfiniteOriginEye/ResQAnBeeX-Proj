"""Tests for S3 REST endpoints, by-dispatch lookup, filters, pagination, /health, /metrics."""

import uuid

from app.schemas import DispatchReadyIn, IncidentIn, RecommendedAssetsIn
from app.service import process_dispatch_ready


async def test_missions_api_filters_by_dispatch_pagination_and_metrics(api_client):
    app = api_client._transport.app
    s1 = app.state.s1_client

    missions = []
    dispatches = []
    for i in range(4):
        inc_id = uuid.uuid4()
        s1.incidents[str(inc_id)] = IncidentIn(
            id=inc_id,
            latitude=28.6139,
            longitude=77.2090,
            incident_type="flood",
            severity="high",
        )
        d = DispatchReadyIn(
            id=uuid.uuid4(),
            incident_id=inc_id,
            triage_result_id=uuid.uuid4(),
            nearest_base="base-delhi-01",
            distance_km=5.0,
            recommended_assets=RecommendedAssetsIn(
                drones=99 if i == 3 else 1, personnel=0, equipment=[]
            ),
        )
        async with app.state.session_factory() as session:
            m = await process_dispatch_ready(
                d,
                session,
                s1_client=s1,
                registry=app.state.fleet_registry,
                planner=app.state.planner,
            )
        missions.append(m)
        dispatches.append(d)

    r_one = await api_client.get(f"/api/v1/missions/{missions[0].id}")
    assert r_one.status_code == 200 and r_one.json()["status"] == "assigned"
    assert r_one.json()["in_progress_at"] is None
    assert r_one.json()["last_touched_at"] is None

    r_by_d = await api_client.get(f"/api/v1/missions/by-dispatch/{dispatches[0].id}")
    assert r_by_d.status_code == 200 and r_by_d.json()["id"] == str(missions[0].id)

    # Transition one mission to in_progress and verify ?status=in_progress filter
    r_ip = await api_client.post(
        f"/api/v1/missions/{missions[0].id}/in-progress",
        headers={"X-API-Key": "dev-key-change-me"},
    )
    assert r_ip.status_code == 200
    assert (await api_client.get("/api/v1/missions?status=in_progress")).json()["total"] == 1

    assert (await api_client.get(f"/api/v1/missions/{uuid.uuid4()}")).status_code == 404
    assert (await api_client.get("/api/v1/missions?status=assigned")).json()["total"] == 2
    assert (await api_client.get("/api/v1/missions?status=rejected")).json()["total"] == 1
    assert (
        await api_client.get(f"/api/v1/missions?incident_id={dispatches[0].incident_id}")
    ).json()["total"] == 1
    assert len((await api_client.get("/api/v1/missions?limit=2&offset=1")).json()["items"]) == 2

    h = await api_client.get("/health")
    assert h.status_code == 200 and h.json()["status"] == "ok"
    assert h.json()["missions_by_status"] == {
        "assigned": 2,
        "in_progress": 1,
        "completed": 0,
        "aborted": 0,
        "rejected": 1,
    }
    assert h.json()["missions_in_flight"] == 3

    met = await api_client.get("/metrics")
    assert met.status_code == 200 and "s3_mission_created_total" in met.text
