#!/usr/bin/env python3
"""E2E smoke test verifying Phase 12 in_progress state, /touch heartbeat, and two timeout paths.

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
EXPECTED_IP_ABORT = f"auto_timeout_in_progress_{TIMEOUT_MINUTES}m"


def poll_until(fn, label: str, timeout: float = 60.0, interval: float = 1.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        val = fn()
        if val is not None:
            return val
        time.sleep(interval)
    raise TimeoutError(f"Timed out waiting for {label}")


def post_incident(client: httpx.Client, title: str) -> dict:
    payload = {
        "source": "manual",
        "source_event_id": f"e2e-ip-{uuid.uuid4()}",
        "channel": "manual",
        "incident_type": "flood",
        "severity": "low",
        "title": title,
        "description": "Phase 12 in_progress + heartbeat E2E",
        "latitude": 28.6139,
        "longitude": 77.2090,
        "occurred_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 30)),
        "metadata_json": {},
    }
    resp = client.post(
        f"{S1_BASE}/api/v1/incidents",
        json=payload,
        headers={"X-API-Key": S1_API_KEY},
    )
    assert resp.status_code == 201, f"S1 POST failed: {resp.status_code} {resp.text}"
    return resp.json()


def wait_for_mission(client: httpx.Client, incident_id: str) -> dict:
    triage = poll_until(
        lambda: (
            r.json()
            if (r := client.get(f"{S9_BASE}/api/v1/triage/{incident_id}")).status_code == 200
            else None
        ),
        "S9 triage",
    )
    dispatch = poll_until(
        lambda: (
            r.json()
            if (r := client.get(f"{S6_BASE}/api/v1/dispatch/{triage['id']}")).status_code == 200
            else None
        ),
        "S6 dispatch",
    )
    assert dispatch["decision"] == "ready", dispatch
    return poll_until(
        lambda: (
            r.json()
            if (
                r := client.get(f"{S3_BASE}/api/v1/missions/by-dispatch/{dispatch['id']}")
            ).status_code
            == 200
            else None
        ),
        "S3 mission",
    )


async def backdate_col(mission_id: str, column: str, hours: int = 3) -> None:
    assert column in {"assigned_at", "in_progress_at", "last_touched_at"}
    conn = await asyncpg.connect(S3_PG_DSN)
    try:
        await conn.execute(
            f"UPDATE missions SET {column} = now() - make_interval(hours => $1) WHERE id = $2",
            hours,
            uuid.UUID(mission_id),
        )
    finally:
        await conn.close()


async def get_s6_reserved_quad() -> int:
    conn = await asyncpg.connect(S6_PG_DSN)
    try:
        val = await conn.fetchval(
            "SELECT reserved_quantity FROM resource_inventory "
            "WHERE base_id = 'base-delhi-01' "
            "AND resource_type = 'drone' AND resource_subtype = 'quadcopter'"
        )
        return int(val or 0)
    finally:
        await conn.close()


def main() -> int:
    headers = {"X-API-Key": S3_API_KEY}
    with httpx.Client(timeout=10.0) as client:
        print("Phase 1: Assign mission 1")
        inc1 = post_incident(client, "Phase 12 E2E Mission 1")
        m1 = wait_for_mission(client, inc1["id"])
        m1_id = m1["id"]
        n_drones = sum(1 for a in (m1.get("assignments") or []) if a.get("unit_type") == "drone")
        poll_until(
            lambda: q if (q := asyncio.run(get_s6_reserved_quad())) >= n_drones else None,
            f"S6 reserved >= {n_drones}",
        )

        print("Phase 2: Transition mission 1 to in_progress")
        r_ip = client.post(
            f"{S3_BASE}/api/v1/missions/{m1_id}/in-progress",
            json={"note": "e2e start"},
            headers=headers,
        )
        assert r_ip.status_code == 200, r_ip.text
        ip_body = r_ip.json()
        assert ip_body["status"] == "in_progress"
        assert ip_body["in_progress_at"] and ip_body["last_touched_at"]
        assert asyncio.run(get_s6_reserved_quad()) >= n_drones

        print("Phase 3: Backdate in_progress_at only — sweeper must NOT abort")
        asyncio.run(backdate_col(m1_id, "in_progress_at", hours=3))
        time.sleep(12)
        assert client.get(f"{S3_BASE}/api/v1/missions/{m1_id}").json()["status"] == "in_progress"

        print("Phase 4: Backdate last_touched_at then immediately /touch — sweeper must NOT abort")
        asyncio.run(backdate_col(m1_id, "last_touched_at", hours=3))
        r_touch = client.post(
            f"{S3_BASE}/api/v1/missions/{m1_id}/touch",
            json={"note": "heartbeat"},
            headers=headers,
        )
        assert r_touch.status_code == 200, r_touch.text
        time.sleep(12)
        assert client.get(f"{S3_BASE}/api/v1/missions/{m1_id}").json()["status"] == "in_progress"

        print("Phase 5: Backdate last_touched_at without /touch — sweeper MUST abort")
        asyncio.run(backdate_col(m1_id, "last_touched_at", hours=3))
        aborted = poll_until(
            lambda: (
                m
                if (m := client.get(f"{S3_BASE}/api/v1/missions/{m1_id}").json()).get("status")
                == "aborted"
                else None
            ),
            "in_progress mission auto-abort",
            timeout=40.0,
        )
        assert aborted["abort_reason"] == EXPECTED_IP_ABORT, aborted
        poll_until(
            lambda: 0 if asyncio.run(get_s6_reserved_quad()) == 0 else None,
            "S6 reserved == 0 after auto-abort",
            timeout=30.0,
        )

        print("Phase 6: Verify /touch keeps old assigned mission alive")
        inc2 = post_incident(client, "Phase 12 E2E Mission 2")
        m2 = wait_for_mission(client, inc2["id"])
        m2_id = m2["id"]
        asyncio.run(backdate_col(m2_id, "assigned_at", hours=3))
        r_touch2 = client.post(f"{S3_BASE}/api/v1/missions/{m2_id}/touch", headers=headers)
        assert r_touch2.status_code == 200 and r_touch2.json()["status"] == "assigned"
        time.sleep(12)
        assert client.get(f"{S3_BASE}/api/v1/missions/{m2_id}").json()["status"] == "assigned"

        # Cleanup
        client.post(
            f"{S3_BASE}/api/v1/missions/{m2_id}/abort",
            json={"abort_reason": "e2e_cleanup"},
            headers=headers,
        )
        print("ALL PHASE 12 IN-PROGRESS & HEARTBEAT E2E CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
