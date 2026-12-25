"""Tests for S1 GET /api/v1/auth/whoami role capability discovery endpoint."""

import pytest


@pytest.mark.asyncio
async def test_whoami_missing_role_returns_dev_full(s1_app_bundle):
    r = await s1_app_bundle["client"].get("/api/v1/auth/whoami")
    assert r.status_code == 200
    body = r.json()
    assert body["role"] == "DEV"
    assert body["is_dev"] is True
    assert len(body["modules"]) == 13
    assert all(v == "F" for v in body["modules"].values())
    assert len(body["accessible_modules"]) == 13
    assert len(body["writable_modules"]) == 13


@pytest.mark.asyncio
async def test_whoami_seoc_missn(s1_app_bundle):
    r = await s1_app_bundle["client"].get("/api/v1/auth/whoami", headers={"X-Role": "SEOC-MISSN"})
    assert r.status_code == 200
    body = r.json()
    assert body["role"] == "SEOC-MISSN"
    assert body["is_dev"] is False
    assert body["modules"]["M3_APPROVAL"] == "F"
    assert body["modules"]["M2_TRIAGE"] == "W"
    assert body["modules"]["M4_SWARM_OPS"] == "W"
    assert body["modules"]["M10_REPORTING_SITREP"] == "W"
    assert body["modules"]["M12_PLATFORM_ADMIN"] == "-"
    assert "M12_PLATFORM_ADMIN" not in body["accessible_modules"]
    assert "M3_APPROVAL" in body["writable_modules"]


@pytest.mark.asyncio
async def test_whoami_seoc_duty(s1_app_bundle):
    r = await s1_app_bundle["client"].get("/api/v1/auth/whoami", headers={"X-Role": "SEOC-DUTY"})
    assert r.status_code == 200
    body = r.json()
    assert body["modules"]["M1_INTAKE"] == "W"
    assert body["modules"]["M2_TRIAGE"] == "F"
    assert body["modules"]["M3_APPROVAL"] == "R"
    assert body["modules"]["M4_SWARM_OPS"] == "R"
    assert body["modules"]["M10_REPORTING_SITREP"] == "W"
    assert "M3_APPROVAL" not in body["writable_modules"]


@pytest.mark.asyncio
async def test_whoami_bc_swarm_bc_rescue_pol_112(s1_app_bundle):
    c = s1_app_bundle["client"]

    swarm = (await c.get("/api/v1/auth/whoami", headers={"X-Role": "BC-SWARM"})).json()
    assert swarm["modules"]["M4_SWARM_OPS"] == "F"
    assert swarm["modules"]["M1_INTAKE"] == "-"
    assert swarm["modules"]["M3_APPROVAL"] == "R"

    rescue = (await c.get("/api/v1/auth/whoami", headers={"X-Role": "BC-RESCUE"})).json()
    assert rescue["modules"]["M4_SWARM_OPS"] == "-"
    assert rescue["modules"]["M5_COP_TWIN"] == "F"
    assert rescue["modules"]["M6_SURVIVOR_BOARD"] == "F"
    assert rescue["modules"]["M7_TASKING_ROUTES"] == "F"
    assert rescue["modules"]["M8_MEDICAL"] == "W"

    pol = (await c.get("/api/v1/auth/whoami", headers={"X-Role": "POL-112"})).json()
    assert pol["modules"]["M1_INTAKE"] == "F"
    assert pol["modules"]["M5_COP_TWIN"] == "R"
    assert pol["modules"]["M2_TRIAGE"] == "-"
    assert pol["modules"]["M4_SWARM_OPS"] == "-"
    assert pol["writable_modules"] == ["M1_INTAKE"]


@pytest.mark.asyncio
async def test_whoami_invalid_role_returns_400(s1_app_bundle):
    r = await s1_app_bundle["client"].get("/api/v1/auth/whoami", headers={"X-Role": "NOT-A-ROLE"})
    assert r.status_code == 400
    assert "Unknown role" in r.json()["detail"]
