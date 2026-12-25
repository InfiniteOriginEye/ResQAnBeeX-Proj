"""Tests for S9 REST endpoints, filtering, pagination, /health, and /metrics."""

import uuid

from app.service import process_incident


async def test_triage_get_by_incident_id_and_404(client):
    app = client._transport.app
    inc_id = uuid.uuid4()
    async with app.state.session_factory() as session:
        created = await process_incident(
            {
                "id": str(inc_id),
                "source": "manual",
                "incident_type": "flood",
                "severity": "low",
                "is_recent": True,
                "metadata_json": {},
            },
            session,
            app.state.triage_engine,
            bus="kafka",
        )
    assert created is not None

    resp = await client.get(f"/api/v1/triage/{inc_id}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == str(created.id)
    assert body["incident_id"] == str(inc_id)
    assert body["triage_level"] == "HIGH"
    assert body["triage_method"] == "rules"

    missing = await client.get(f"/api/v1/triage/{uuid.uuid4()}")
    assert missing.status_code == 404


async def test_triage_list_filters_and_pagination(client):
    app = client._transport.app
    for i in range(8):
        inc_type = "earthquake" if i < 3 else "flood"
        async with app.state.session_factory() as session:
            await process_incident(
                {
                    "id": str(uuid.uuid4()),
                    "source": "manual",
                    "incident_type": inc_type,
                    "severity": "low",
                    "is_recent": False,
                    "metadata_json": {},
                },
                session,
                app.state.triage_engine,
                bus="kafka",
            )

    high_resp = await client.get("/api/v1/triage?triage_level=HIGH")
    assert high_resp.status_code == 200
    high_body = high_resp.json()
    assert high_body["total"] == 5
    assert all(item["triage_level"] == "HIGH" for item in high_body["items"])

    page_resp = await client.get("/api/v1/triage?limit=2&offset=5")
    assert page_resp.status_code == 200
    page_body = page_resp.json()
    assert page_body["total"] == 8
    assert len(page_body["items"]) == 2
    assert page_body["limit"] == 2
    assert page_body["offset"] == 5


async def test_health_and_metrics_endpoints(client):
    health_resp = await client.get("/health")
    assert health_resp.status_code == 200
    hb = health_resp.json()
    assert hb["db"] == "ok"
    assert "consumers" in hb
    assert "kafka" in hb["consumers"] and "nats" in hb["consumers"]

    metrics_resp = await client.get("/metrics")
    assert metrics_resp.status_code == 200
    assert "s9_triage_completed_total" in metrics_resp.text
    assert "s9_incidents_consumed_total" in metrics_resp.text
