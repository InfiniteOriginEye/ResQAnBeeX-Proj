"""Tests for S5 manual dispatch, recall, orders, and progress endpoints."""

import uuid

from tests.conftest import TEST_API_KEY, ApiBundle


async def test_manual_dispatch_conflict_unknown_mission_and_recall(api_bundle: ApiBundle) -> None:
    headers = {"X-API-Key": TEST_API_KEY}
    c = api_bundle.client

    known_mission = uuid.uuid4()
    unknown_mission = uuid.uuid4()
    api_bundle.s3_client.known_missions = {str(known_mission)}

    # Register drone first
    await c.post(
        "/api/v1/drones",
        headers=headers,
        json={"id": "DRONE-CMD-1", "model": "quad", "base_id": "base-delhi-01"},
    )

    # Unknown mission -> 404
    r_unknown = await c.post(
        "/api/v1/command/dispatch",
        headers=headers,
        json={"mission_id": str(unknown_mission), "drone_ids": ["DRONE-CMD-1"]},
    )
    assert r_unknown.status_code == 404

    # Missing auth -> 401
    assert (
        await c.post(
            "/api/v1/command/dispatch",
            json={"mission_id": str(known_mission), "drone_ids": ["DRONE-CMD-1"]},
        )
    ).status_code == 401

    # Valid dispatch -> 201
    created = await c.post(
        "/api/v1/command/dispatch",
        headers=headers,
        json={"mission_id": str(known_mission), "drone_ids": ["DRONE-CMD-1"]},
    )
    assert created.status_code == 201
    order_id = created.json()["id"]
    assert (await c.get("/api/v1/drones/DRONE-CMD-1")).json()["status"] == "busy"

    # Duplicate dispatch -> 409
    dup = await c.post(
        "/api/v1/command/dispatch",
        headers=headers,
        json={"mission_id": str(known_mission), "drone_ids": ["DRONE-CMD-1"]},
    )
    assert dup.status_code == 409

    # Orders list & get
    orders = (await c.get(f"/api/v1/command/orders?mission_id={known_mission}")).json()
    assert orders["total"] == 1
    assert (await c.get(f"/api/v1/command/orders/{order_id}")).status_code == 200
    assert (await c.get(f"/api/v1/command/orders/{uuid.uuid4()}")).status_code == 404

    # Recall -> marks order recalled and drones idle
    recalled = await c.post(
        "/api/v1/command/recall",
        headers=headers,
        json={"mission_id": str(known_mission), "reason": "weather_abort"},
    )
    assert recalled.status_code == 200
    assert recalled.json() == {"recalled": True, "drone_count": 1}
    assert (await c.get(f"/api/v1/command/orders/{order_id}")).json()["status"] == "recalled"
    assert (await c.get("/api/v1/drones/DRONE-CMD-1")).json()["status"] == "idle"
