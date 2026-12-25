"""RBAC enforcement tests for S9 AI/ML Triage."""

import uuid

import pytest


@pytest.mark.asyncio
async def test_s9_triage_and_admin_rbac(client, role_headers):
    # SEOC-DUTY has FULL on M2_TRIAGE -> GET ok
    assert (
        await client.get("/api/v1/triage", headers=role_headers("SEOC-DUTY"))
    ).status_code == 200
    assert (
        await client.get(f"/api/v1/triage/{uuid.uuid4()}", headers=role_headers("SEOC-DUTY"))
    ).status_code == 404

    # POL-112 has NONE on M2_TRIAGE -> 403
    r = await client.get("/api/v1/triage", headers=role_headers("POL-112"))
    assert r.status_code == 403
    assert r.json()["detail"]["module"] == "M2_TRIAGE"

    # Unknown role -> 400
    assert (await client.get("/api/v1/triage", headers=role_headers("NOPE"))).status_code == 400

    # Backward compat: no X-Role -> DEV -> 200
    assert (await client.get("/api/v1/triage")).status_code == 200

    # ML admin requires M12_PLATFORM_ADMIN
    assert (
        await client.get("/api/v1/admin/ml/versions", headers=role_headers("CDAC-ADMIN"))
    ).status_code == 200
    assert (
        await client.get("/api/v1/admin/ml/versions", headers=role_headers("SEOC-DUTY"))
    ).status_code == 403
    assert (
        await client.post("/api/v1/admin/ml/switch?version=v1.0", headers=role_headers("NDMA-APEX"))
    ).status_code == 403

    # DLQ admin requires M12_PLATFORM_ADMIN
    assert (
        await client.get("/api/v1/admin/dlq", headers=role_headers("CDAC-ADMIN"))
    ).status_code == 200
    assert (
        await client.get("/api/v1/admin/dlq", headers=role_headers("BC-SWARM"))
    ).status_code == 403

    # Ops open
    assert (await client.get("/health")).status_code == 200
    assert (await client.get("/metrics")).status_code == 200
