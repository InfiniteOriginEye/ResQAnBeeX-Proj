"""RBAC enforcement tests for S4/S5 Drone Stack."""

import uuid

import pytest


@pytest.mark.asyncio
async def test_s4s5_rbac_enforcement(api_bundle, role_headers):
    client = api_bundle.client

    # M4_SWARM_OPS READ: BC-SWARM & DGCA-AUD ok; POL-112 denied
    assert (await client.get("/api/v1/drones", headers=role_headers("BC-SWARM"))).status_code == 200
    assert (
        await client.get("/api/v1/telemetry", headers=role_headers("DGCA-AUD"))
    ).status_code == 200
    assert (
        await client.get("/api/v1/command/orders", headers=role_headers("DGCA-AUD"))
    ).status_code == 200
    assert (await client.get("/api/v1/drones", headers=role_headers("POL-112"))).status_code == 403

    # M4_SWARM_OPS WRITE: DGCA-AUD (READ) -> 403; BC-SWARM (FULL) -> allowed
    drone_payload = {"id": "drone-rbac-1", "model": "quad", "base_id": "base-delhi-01"}
    assert (
        await client.post("/api/v1/drones", json=drone_payload, headers=role_headers("DGCA-AUD"))
    ).status_code == 403
    assert (
        await client.post("/api/v1/drones", json=drone_payload, headers=role_headers("BC-SWARM"))
    ).status_code == 200
    assert (
        await client.post(
            "/api/v1/command/recall",
            json={"mission_id": str(uuid.uuid4()), "reason": "rbac"},
            headers=role_headers("DGCA-AUD"),
        )
    ).status_code == 403

    # DLQ admin requires M12_PLATFORM_ADMIN
    assert (
        await client.get("/api/v1/admin/dlq", headers=role_headers("CDAC-ADMIN"))
    ).status_code == 200
    assert (
        await client.get("/api/v1/admin/dlq", headers=role_headers("BC-SWARM"))
    ).status_code == 403

    # Unknown role -> 400; missing role -> DEV -> 200
    assert (await client.get("/api/v1/drones", headers=role_headers("UNKNOWN"))).status_code == 400
    assert (await client.get("/api/v1/drones")).status_code == 200
    assert (await client.get("/health")).status_code == 200
    assert (await client.get("/metrics")).status_code == 200
