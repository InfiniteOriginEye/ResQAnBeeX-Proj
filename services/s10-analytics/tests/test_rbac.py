"""RBAC enforcement tests for S10 Analytics."""

import pytest


@pytest.mark.asyncio
async def test_s10_rbac_enforcement(api_bundle, role_headers):
    client = api_bundle.client

    # M10_REPORTING_SITREP READ: NDMA-MON & SEOC-DUTY allowed; POL-112 denied
    assert (
        await client.get("/api/v1/analytics/summary", headers=role_headers("NDMA-MON"))
    ).status_code == 200
    assert (
        await client.get("/api/v1/analytics/sla", headers=role_headers("SEOC-DUTY"))
    ).status_code == 200
    r = await client.get("/api/v1/analytics/summary", headers=role_headers("POL-112"))
    assert r.status_code == 403
    assert r.json()["detail"]["module"] == "M10_REPORTING_SITREP"

    # M12_PLATFORM_ADMIN WRITE: rollup refresh
    assert (
        await client.post("/api/v1/admin/rollup/refresh", headers=role_headers("CDAC-ADMIN"))
    ).status_code == 200
    assert (
        await client.post("/api/v1/admin/rollup/refresh", headers=role_headers("NDMA-APEX"))
    ).status_code == 403
    assert (
        await client.post("/api/v1/admin/rollup/refresh", headers=role_headers("SEOC-DUTY"))
    ).status_code == 403

    # Unknown role -> 400; missing role -> DEV -> 200
    assert (
        await client.get("/api/v1/analytics/summary", headers=role_headers("ZZZ"))
    ).status_code == 400
    assert (await client.get("/api/v1/analytics/summary")).status_code == 200
    assert (await client.get("/health")).status_code == 200
    assert (await client.get("/metrics")).status_code == 200
