#!/usr/bin/env python3
"""E2E smoke test verifying Phase 10 S3 auto-timeout sweeper and S6 capacity recovery.

Precondition: docker compose -f docker-compose.s1.yml up -d
"""

import asyncio
import os
import sys
import time
import uuid

import asyncpg
import httpx

S1_BASE = os.getenv("S1_BASE_URL", "http://localhost:18001")
S9_BASE = os.getenv("S9_BASE_URL", "http://localhost:18009")
S6_BASE = os.getenv("S6_BASE_URL", "http://localhost:18006")
S3_BASE = os.getenv("S3_BASE_URL", "http://localhost:18003")
S1_API_KEY = os.getenv("S1_API_KEY", "dev-key-change-me")
S3_API_KEY = os.getenv("S3_API_KEY", "dev-key-change-me")
S3_PG_DSN = os.getenv("S3_PG_DSN", "postgresql://resq:resq@localhost:15435/s3")
S6_PG_DSN = os.getenv("S6_PG_DSN", "postgresql://resq:resq@localhost:15434/s6")
TIMEOUT_MINUTES = int(os.getenv("S3_MISSION_TIMEOUT_MINUTES", "120"))
EXPECTED_REASON = f"auto_timeout_{TIMEOUT_MINUTES}m"


def post_incident(client: httpx.Client, title: str) -> dict:
    payload = {
        "source": "manual",
        "source_event_id": f"e2e-timeout-{uuid.uuid4()}",
        "channel": "manual",
        "incident_type": "flood",
        "severity": "low",
        "title": title,
        "description": "Phase 10 auto-timeout E2E smoke test",
        "latitude": 28.6139,
        "longitude": 77.2090,
        "occurred_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 30)),
        "metadata_json": {},
    }
    resp = client.post(
        f"{S1_BASE}/api/v1/incidents",
        json=payload,
        headers={"X-API-Key": S1_API_KEY},
        timeout=10.0,
    )
    assert resp.status_code == 201, f"S1 POST failed: {resp.status_code} {resp.text}"
    return resp.json()


def poll_until(fn, label: str, timeout: float = 30.0, interval: float = 1.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        val = fn()
        if val is not None:
            return val
        time.sleep(interval)
    raise TimeoutError(f"Timed out waiting for {label}")


async def backdate_mission_in_s3(mission_id: str, hours: int = 3) -> None:
    conn = await asyncpg.connect(S3_PG_DSN)
    try:
        await conn.execute(
            "UPDATE missions SET assigned_at = now() - make_interval(hours => $1) WHERE id = $2",
            hours,
            uuid.UUID(mission_id),
        )
    finally:
        await conn.close()


async def count_reserved_in_s3(mission_id: str) -> int:
    conn = await asyncpg.connect(S3_PG_DSN)
    try:
        row = await conn.fetchval(
            "SELECT count(*) FROM drone_reservations "
            "WHERE mission_id = $1 AND status = 'reserved'",
            uuid.UUID(mission_id),
        )
        return int(row or 0)
    finally:
        await conn.close()


async def get_s6_reserved_quadcopters() -> int:
    conn = await asyncpg.connect(S6_PG_DSN)
    try:
        row = await conn.fetchval(
            "SELECT reserved_quantity FROM resource_inventory "
            "WHERE base_id = 'base-delhi-01' "
            "AND resource_type = 'drone' AND resource_subtype = 'quadcopter'"
        )
        return int(row or 0)
    finally:
        await conn.close()


async def get_s3_outbox_topics(mission_id: str) -> list[str]:
    conn = await asyncpg.connect(S3_PG_DSN)
    try:
        rows = await conn.fetch(
            "SELECT topic FROM swarm_outbox WHERE mission_id = $1 ORDER BY topic ASC",
            uuid.UUID(mission_id),
        )
        return [r["topic"] for r in rows]
    finally:
        await conn.close()


def wait_for_pipeline(client: httpx.Client, incident_id: str) -> tuple[dict, dict, dict]:
    triage = poll_until(
        lambda: (
            r.json()
            if (r := client.get(f"{S9_BASE}/api/v1/triage/{incident_id}")).status_code == 200
            else None
        ),
        f"S9 triage for {incident_id}",
    )
    dispatch = poll_until(
        lambda: (
            r.json()
            if (r := client.get(f"{S6_BASE}/api/v1/dispatch/{triage['id']}")).status_code == 200
            else None
        ),
        f"S6 dispatch for triage {triage['id']}",
    )
    mission = poll_until(
        lambda: (
            r.json()
            if (r := client.get(f"{S3_BASE}/api/v1/missions/by-dispatch/{dispatch['id']}")).status_code
            == 200
            else None
        ),
        f"S3 mission for dispatch {dispatch['id']}",
    )
    return triage, dispatch, mission


def main() -> int:
    with httpx.Client(timeout=10.0) as client:
        print("Phase 1: Create incident 1 and wait for assignment")
        inc1 = post_incident(client, "Phase 10 E2E Auto-Timeout Mission 1")
        _, disp1, mis1 = wait_for_pipeline(client, inc1["id"])
        assert disp1["decision"] == "ready", f"Expected ready, got {disp1}"
        assert mis1["status"] == "assigned", f"Expected assigned, got {mis1}"
        mission1_id = mis1["id"]
        drones_reserved = sum(
            1 for a in (mis1.get("assignments") or []) if a.get("unit_type") == "drone"
        )
        print(f"  Mission 1 assigned: id={mission1_id}, drones_reserved={drones_reserved}")

        poll_until(
            lambda: (
                q if (q := asyncio.run(get_s6_reserved_quadcopters())) >= drones_reserved else None
            ),
            f"S6 reserved quadcopters >= {drones_reserved}",
        )

        print("Phase 2: Backdate mission 1 assigned_at by 3 hours and await sweeper")
        asyncio.run(backdate_mission_in_s3(mission1_id, hours=3))

        aborted = poll_until(
            lambda: (
                m
                if (m := client.get(f"{S3_BASE}/api/v1/missions/{mission1_id}").json()).get(
                    "status"
                )
                == "aborted"
                else None
            ),
            f"S3 mission {mission1_id} auto-aborted",
            timeout=35.0,
        )
        assert (
            aborted["abort_reason"] == EXPECTED_REASON
        ), f"Expected abort_reason={EXPECTED_REASON}, got {aborted['abort_reason']}"
        print(f"  Mission 1 auto-aborted with reason={aborted['abort_reason']}")

        print("Phase 3: Verify reservation release, outbox events, and S6 capacity restore")
        remaining = asyncio.run(count_reserved_in_s3(mission1_id))
        assert remaining == 0, f"Expected 0 active reservations, found {remaining}"

        topics = asyncio.run(get_s3_outbox_topics(mission1_id))
        assert "mission.aborted" in topics and "fleet.state" in topics, f"Outbox topics: {topics}"

        poll_until(
            lambda: 0 if asyncio.run(get_s6_reserved_quadcopters()) == 0 else None,
            "S6 reserved quadcopters == 0 after release",
            timeout=30.0,
        )
        print(f"  Reservations released; outbox topics={topics}; S6 reserved=0")

        print("Phase 4: Verify capacity recovery with incident 2 at same base")
        inc2 = post_incident(client, "Phase 10 E2E Capacity Recovery Mission 2")
        _, disp2, mis2 = wait_for_pipeline(client, inc2["id"])
        assert disp2["decision"] == "ready", f"Expected ready, got {disp2}"
        assert mis2["status"] == "assigned", f"Expected assigned, got {mis2}"
        print(f"  Mission 2 assigned: id={mis2['id']}")

        # Clean up mission 2 manually
        cleanup = client.post(
            f"{S3_BASE}/api/v1/missions/{mis2['id']}/abort",
            json={"abort_reason": "e2e_cleanup"},
            headers={"X-API-Key": S3_API_KEY},
        )
        assert cleanup.status_code == 200, f"Cleanup abort failed: {cleanup.text}"
        print("ALL PHASE 10 AUTO-TIMEOUT E2E CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
