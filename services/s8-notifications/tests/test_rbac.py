"""RBAC enforcement tests for S8 Notification Service."""

import pytest


@pytest.mark.asyncio
async def test_s8_rbac_enforcement(api_bundle, role_headers):
    client = api_bundle["client"]

    # M12_PLATFORM_ADMIN FULL: CDAC-ADMIN allowed on read & write
    assert (
        await client.get("/api/v1/subscriptions", headers=role_headers("CDAC-ADMIN"))
    ).status_code == 200
    assert (
        await client.post(
            "/api/v1/subscriptions",
            json={
                "name": "test",
                "url": "https://example.com/hook",
                "event_types": ["mission.assigned"],
            },
            headers=role_headers("CDAC-ADMIN"),
        )
    ).status_code == 201
    assert (
        await client.get("/api/v1/deliveries", headers=role_headers("CDAC-ADMIN"))
    ).status_code == 200
    assert (
        await client.get("/api/v1/admin/dlq", headers=role_headers("CDAC-ADMIN"))
    ).status_code == 200

    # NDMA-APEX has READ on M12 -> GET ok, POST 403
    assert (
        await client.get("/api/v1/subscriptions", headers=role_headers("NDMA-APEX"))
    ).status_code == 200
    assert (
        await client.post(
            "/api/v1/subscriptions",
            json={
                "name": "no",
                "url": "https://example.com/hook",
                "event_types": ["mission.assigned"],
            },
            headers=role_headers("NDMA-APEX"),
        )
    ).status_code == 403

    # SEOC-DUTY has NONE on M12 -> GET 403
    assert (
        await client.get("/api/v1/subscriptions", headers=role_headers("SEOC-DUTY"))
    ).status_code == 403
    assert (
        await client.get("/api/v1/deliveries", headers=role_headers("SEOC-DUTY"))
    ).status_code == 403
    assert (
        await client.get("/api/v1/admin/dlq", headers=role_headers("SEOC-DUTY"))
    ).status_code == 403

    # Unknown role -> 400; missing role -> DEV -> 200
    assert (await client.get("/api/v1/deliveries", headers=role_headers("FAKE"))).status_code == 400
    assert (await client.get("/api/v1/deliveries")).status_code == 200
    assert (await client.get("/health")).status_code == 200
    assert (await client.get("/metrics")).status_code == 200
