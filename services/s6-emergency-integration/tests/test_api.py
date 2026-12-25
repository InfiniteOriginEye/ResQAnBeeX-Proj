"""Tests for S6 REST endpoints, filters, pagination, /health, and /metrics."""

import uuid

from app.schemas import IncidentIn, ResourceRequirementsIn, TriageIn
from app.service import process_triage
from app.sources.memory import MemoryHazardSource, MemoryResourceSource


async def test_dispatch_get_filter_pagination_and_metrics(api_client):
    app = api_client._transport.app
    s1 = app.state.s1_client

    created_tri_ids: list[uuid.UUID] = []
    created_inc_ids: list[uuid.UUID] = []
    for i in range(6):
        is_mumbai = i < 2
        inc_id = uuid.uuid4()
        tri_id = uuid.uuid4()
        s1.incidents[str(inc_id)] = IncidentIn(
            id=inc_id,
            incident_type="fire" if is_mumbai else "flood",
            severity="high",
            latitude=19.0760 if is_mumbai else 28.6139,
            longitude=72.8777 if is_mumbai else 77.2090,
        )
        tri = TriageIn(
            id=tri_id,
            incident_id=inc_id,
            triage_level="HIGH",
            resource_requirements=ResourceRequirementsIn(drones=2, personnel=4, equipment=[]),
        )
        async with app.state.session_factory() as session:
            await process_triage(
                tri,
                session,
                s1_client=s1,
                resource_source=MemoryResourceSource(),
                hazard_source=MemoryHazardSource(),
                bus="kafka",
            )
        created_tri_ids.append(tri_id)
        created_inc_ids.append(inc_id)

    one = await api_client.get(f"/api/v1/dispatch/{created_tri_ids[-1]}")
    assert one.status_code == 200
    assert one.json()["decision"] == "ready"

    missing = await api_client.get(f"/api/v1/dispatch/{uuid.uuid4()}")
    assert missing.status_code == 404

    blocked = await api_client.get("/api/v1/dispatch?decision=blocked")
    assert blocked.status_code == 200
    assert blocked.json()["total"] == 2

    by_inc = await api_client.get(f"/api/v1/dispatch?incident_id={created_inc_ids[0]}")
    assert by_inc.status_code == 200
    assert by_inc.json()["total"] == 1

    paged = await api_client.get("/api/v1/dispatch?limit=2&offset=2")
    assert paged.status_code == 200
    assert paged.json()["total"] == 6
    assert len(paged.json()["items"]) == 2

    health = await api_client.get("/health")
    assert health.status_code == 200
    assert health.json()["db"] == "ok"

    metrics = await api_client.get("/metrics")
    assert metrics.status_code == 200
    assert "s6_dispatch_decided_total" in metrics.text
    assert "s6_triage_consumed_total" in metrics.text
    assert "s6_fleet_state_received_total" in metrics.text
