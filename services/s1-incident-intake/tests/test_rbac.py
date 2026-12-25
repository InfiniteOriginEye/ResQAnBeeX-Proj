"""RBAC enforcement tests for S1 Incident Intake."""

import uuid
from datetime import UTC, datetime

import pytest


def _sample_incident(event_id: str) -> dict:
    return {
        "source": "112",
        "source_event_id": event_id,
        "channel": "112",
        "incident_type": "flood",
        "severity": "medium",
        "title": "RBAC test incident",
        "description": "Testing role enforcement",
        "latitude": 28.6139,
        "longitude": 77.2090,
        "occurred_at": datetime.now(UTC).isoformat(),
    }


@pytest.mark.asyncio
async def test_s1_intake_role_enforcement(s1_app_bundle, role_headers):
    client = s1_app_bundle["client"]

    # POL-112 has FULL on M1_INTAKE -> POST & GET allowed
    r = await client.post(
        "/api/v1/incidents",
        json=_sample_incident("rbac-1"),
        headers=role_headers("POL-112"),
    )
    assert r.status_code == 201
    assert (
        await client.get("/api/v1/incidents", headers=role_headers("POL-112"))
    ).status_code == 200

    # NDMA-MON has READ on M1_INTAKE -> GET ok, POST 403
    assert (
        await client.get("/api/v1/incidents", headers=role_headers("NDMA-MON"))
    ).status_code == 200
    r = await client.post(
        "/api/v1/incidents",
        json=_sample_incident("rbac-2"),
        headers=role_headers("NDMA-MON"),
    )
    assert r.status_code == 403
    assert r.json()["detail"]["module"] == "M1_INTAKE"
    assert r.json()["detail"]["required_level"] == "W"

    # BC-SWARM has NONE on M1_INTAKE -> GET & POST 403
    assert (
        await client.get("/api/v1/incidents", headers=role_headers("BC-SWARM"))
    ).status_code == 403
    assert (
        await client.get(f"/api/v1/incidents/{uuid.uuid4()}", headers=role_headers("BC-SWARM"))
    ).status_code == 403

    # Unknown role -> 400
    assert (await client.get("/api/v1/incidents", headers=role_headers("BOGUS"))).status_code == 400

    # Missing X-Role -> DEV backward compat -> allowed
    r = await client.post(
        "/api/v1/incidents",
        json=_sample_incident("rbac-dev"),
        headers=role_headers(None),
    )
    assert r.status_code == 201


@pytest.mark.asyncio
async def test_s1_dlq_admin_and_ops_endpoints(s1_app_bundle, role_headers):
    client = s1_app_bundle["client"]
    assert (
        await client.get("/api/v1/admin/dlq", headers=role_headers("CDAC-ADMIN"))
    ).status_code == 200
    assert (
        await client.get("/api/v1/admin/dlq", headers=role_headers("SEOC-DUTY"))
    ).status_code == 403
    assert (await client.get("/health")).status_code == 200
    assert (await client.get("/metrics")).status_code == 200
