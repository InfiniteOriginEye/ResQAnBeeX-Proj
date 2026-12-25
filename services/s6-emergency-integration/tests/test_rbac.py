"""RBAC enforcement tests for S6 Emergency Integration."""

import pytest


@pytest.mark.asyncio
async def test_s6_rbac_enforcement(api_client, role_headers):
    # Dispatch requires M2_TRIAGE READ
    assert (
        await api_client.get("/api/v1/dispatch", headers=role_headers("SEOC-DUTY"))
    ).status_code == 200
    assert (
        await api_client.get("/api/v1/dispatch", headers=role_headers("POL-112"))
    ).status_code == 403

    # Bases & hazards require M4_SWARM_OPS READ
    assert (
        await api_client.get("/api/v1/bases", headers=role_headers("BC-SWARM"))
    ).status_code == 200
    assert (
        await api_client.get("/api/v1/hazards", headers=role_headers("DGCA-AUD"))
    ).status_code == 200
    assert (
        await api_client.get("/api/v1/bases", headers=role_headers("POL-112"))
    ).status_code == 403
    assert (
        await api_client.get("/api/v1/hazards", headers=role_headers("NDMA-MON"))
    ).status_code == 403

    # Config drift requires M12_PLATFORM_ADMIN
    assert (
        await api_client.get("/api/v1/admin/config-drift", headers=role_headers("NDMA-APEX"))
    ).status_code == 200
    assert (
        await api_client.post("/api/v1/admin/config-drift/check", headers=role_headers("NDMA-APEX"))
    ).status_code == 403
    assert (
        await api_client.post(
            "/api/v1/admin/config-drift/check", headers=role_headers("CDAC-ADMIN")
        )
    ).status_code == 200
    assert (
        await api_client.get("/api/v1/admin/config-drift", headers=role_headers("SEOC-DUTY"))
    ).status_code == 403

    # Unknown role -> 400; missing role -> DEV -> 200
    assert (
        await api_client.get("/api/v1/bases", headers=role_headers("INVALID"))
    ).status_code == 400
    assert (await api_client.get("/api/v1/bases")).status_code == 200
    assert (await api_client.get("/health")).status_code == 200
    assert (await api_client.get("/metrics")).status_code == 200
