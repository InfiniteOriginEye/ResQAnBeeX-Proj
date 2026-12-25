"""RBAC enforcement tests for S3 Swarm Command."""

import uuid

import pytest


@pytest.mark.asyncio
async def test_s3_rbac_enforcement(api_client, role_headers):
    # M4_SWARM_OPS read: BC-SWARM & DGCA-AUD ok, POL-112 denied
    assert (
        await api_client.get("/api/v1/missions", headers=role_headers("BC-SWARM"))
    ).status_code == 200
    assert (
        await api_client.get("/api/v1/fleet-state", headers=role_headers("DGCA-AUD"))
    ).status_code == 200
    assert (
        await api_client.get("/api/v1/missions", headers=role_headers("POL-112"))
    ).status_code == 403

    # M4_SWARM_OPS write: DGCA-AUD (READ) -> 403, BC-SWARM (FULL) -> 404 (passed authz)
    mid = uuid.uuid4()
    r = await api_client.post(f"/api/v1/missions/{mid}/complete", headers=role_headers("DGCA-AUD"))
    assert r.status_code == 403
    r = await api_client.post(f"/api/v1/missions/{mid}/complete", headers=role_headers("BC-SWARM"))
    assert r.status_code == 404

    # M12_PLATFORM_ADMIN: config (READ) vs sweep (WRITE)
    assert (
        await api_client.get("/api/v1/admin/config", headers=role_headers("NDMA-APEX"))
    ).status_code == 200
    assert (
        await api_client.post("/api/v1/admin/sweep", headers=role_headers("NDMA-APEX"))
    ).status_code == 403
    assert (
        await api_client.post("/api/v1/admin/sweep", headers=role_headers("CDAC-ADMIN"))
    ).status_code == 200
    assert (
        await api_client.get("/api/v1/admin/config", headers=role_headers("BC-SWARM"))
    ).status_code == 403

    # Unknown role -> 400; missing role -> DEV -> 200
    assert (
        await api_client.get("/api/v1/missions", headers=role_headers("BAD"))
    ).status_code == 400
    assert (await api_client.get("/api/v1/missions")).status_code == 200
    assert (await api_client.get("/health")).status_code == 200
    assert (await api_client.get("/metrics")).status_code == 200
