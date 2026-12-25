"""Strict Phase 28 RBAC matrix tests for S2 Review Dashboard."""

import pytest

from app.service import process_triage_completed
from tests.conftest import make_triage

APPROVE_ALLOWED = ["SEOC-MISSN", "SDMA-COM", "NDMA-APEX"]
APPROVE_FORBIDDEN = ["SEOC-DUTY", "BC-SWARM", "NDMA-MON", "POL-112"]
ESCALATE_ALLOWED = ["SEOC-DUTY", "SEOC-MISSN", "SDMA-COM", "NDMA-APEX", "BC-SWARM"]
ESCALATE_FORBIDDEN = ["NDMA-MON", "POL-112"]
QUEUE_ALLOWED = ["SEOC-DUTY", "SEOC-MISSN", "SDMA-COM", "NDMA-APEX", "BC-SWARM"]
QUEUE_FORBIDDEN = ["NDMA-MON", "POL-112"]


@pytest.mark.asyncio
@pytest.mark.parametrize("role", APPROVE_ALLOWED)
async def test_approve_reject_allowed_roles(api_bundle, role_headers, role):
    t = make_triage(age_seconds=5)
    async with api_bundle.sf() as s:
        await process_triage_completed(t, s)
    r = await api_bundle.client.post(
        f"/api/v1/review/{t.incident_id}/approve",
        json={"notes": "ok"},
        headers=role_headers(role),
    )
    assert r.status_code == 200
    assert r.json()["approved_by_role"] == role


@pytest.mark.asyncio
@pytest.mark.parametrize("role", APPROVE_FORBIDDEN)
async def test_approve_reject_forbidden_roles(api_bundle, role_headers, role):
    t = make_triage(age_seconds=5)
    async with api_bundle.sf() as s:
        await process_triage_completed(t, s)
    r_app = await api_bundle.client.post(
        f"/api/v1/review/{t.incident_id}/approve",
        json={"notes": "no"},
        headers=role_headers(role),
    )
    assert r_app.status_code == 403
    assert r_app.json()["detail"]["module"] == "M3_APPROVAL"
    r_rej = await api_bundle.client.post(
        f"/api/v1/review/{t.incident_id}/reject",
        json={"reason": "not allowed here"},
        headers=role_headers(role),
    )
    assert r_rej.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ESCALATE_ALLOWED)
async def test_escalate_allowed_roles(api_bundle, role_headers, role):
    t = make_triage(age_seconds=5)
    async with api_bundle.sf() as s:
        await process_triage_completed(t, s)
    target = "NDMA-APEX"
    r = await api_bundle.client.post(
        f"/api/v1/review/{t.incident_id}/escalate",
        json={"target_role": target, "reason": "escalation check"},
        headers=role_headers(role),
    )
    # NDMA-APEX passes RBAC (not 403) and gets 422 because no higher-tier approver exists
    expected = 422 if role == "NDMA-APEX" else 200
    assert r.status_code == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ESCALATE_FORBIDDEN)
async def test_escalate_forbidden_roles(api_bundle, role_headers, role):
    t = make_triage(age_seconds=5)
    async with api_bundle.sf() as s:
        await process_triage_completed(t, s)
    r = await api_bundle.client.post(
        f"/api/v1/review/{t.incident_id}/escalate",
        json={"target_role": "NDMA-APEX", "reason": "should fail"},
        headers=role_headers(role),
    )
    assert r.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("role", QUEUE_ALLOWED)
async def test_queue_allowed_roles(api_bundle, role_headers, role):
    r = await api_bundle.client.get("/api/v1/review/queue", headers=role_headers(role))
    assert r.status_code == 200
    r_me = await api_bundle.client.get("/api/v1/review/me", headers=role_headers(role))
    assert r_me.status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize("role", QUEUE_FORBIDDEN)
async def test_queue_forbidden_roles(api_bundle, role_headers, role):
    r = await api_bundle.client.get("/api/v1/review/queue", headers=role_headers(role))
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_dev_backward_compat_and_health_open(api_bundle, role_headers):
    t = make_triage(age_seconds=5)
    async with api_bundle.sf() as s:
        await process_triage_completed(t, s)
    r = await api_bundle.client.post(
        f"/api/v1/review/{t.incident_id}/approve",
        json={"notes": "dev compat"},
        headers=role_headers(None),
    )
    assert r.status_code == 200
    assert r.json()["approved_by_role"] == "DEV"
    assert (await api_bundle.client.get("/health")).status_code == 200
    assert (await api_bundle.client.get("/metrics")).status_code == 200
