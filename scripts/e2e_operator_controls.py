#!/usr/bin/env python3
"""E2E smoke test verifying Phase 13 extend, manual sweep, and mission_events audit trail.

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
        "source_event_id": f"e2e-ops-{uuid.uuid4()}",
        "channel": "manual",
        "incident_type": "flood",
        "severity": "low",
        "title": title,
        "description": "Phase 13 operator controls E2E",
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
    assert resp.status_code == 201, resp.text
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


async def backdate_col(mission_id: str, column: str, minutes: int) -> None:
    assert column in {"assigned_at", "timeout_override_at"}
    conn = await asyncpg.connect(S3_PG_DSN)
    try:
        await conn.execute(
            f"UPDATE missions SET {column} = now() - make_interval(mins => $1) WHERE id = $2",
            minutes,
            uuid.UUID(mission_id),
        )
    finally:
        await conn.close()


async def get_events(mission_id: str) -> list[tuple[str, str]]:
    conn = await asyncpg.connect(S3_PG_DSN)
    try:
        rows = await conn.fetch(
            "SELECT event_type, actor FROM mission_events "
            "WHERE mission_id = $1 ORDER BY created_at ASC",
            uuid.UUID(mission_id),
        )
        return [(r["event_type"], r["actor"]) for r in rows]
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
        inc1 = post_incident(client, "Phase 13 E2E Mission 1")
        m1 = wait_for_mission(client, inc1["id"])
        m1_id = m1["id"]
        assert m1["effective_timeout_at"] is not None

        print("Phase 2: Backdate assigned_at, extend by 180m, verify sweeper does not abort")
        asyncio.run(backdate_col(m1_id, "assigned_at", 180))
        r_ext = client.post(
            f"{S3_BASE}/api/v1/missions/{m1_id}/extend",
            json={"extra_minutes": 180, "reason": "long operation"},
            headers=headers,
        )
        assert r_ext.status_code == 200, r_ext.text
        time.sleep(15)
        assert client.get(f"{S3_BASE}/api/v1/missions/{m1_id}").json()["status"] == "assigned"

        print("Phase 3: Expire override and wait for sweeper abort + S6 recovery")
        asyncio.run(backdate_col(m1_id, "timeout_override_at", 5))
        aborted = poll_until(
            lambda: (
                m
                if (m := client.get(f"{S3_BASE}/api/v1/missions/{m1_id}").json()).get("status")
                == "aborted"
                else None
            ),
            "mission 1 auto-abort after override expired",
            timeout=35.0,
        )
        assert aborted["abort_reason"].startswith("auto_timeout_")
        poll_until(
            lambda: 0 if asyncio.run(get_s6_reserved_quad()) == 0 else None,
            "S6 reserved == 0",
            timeout=30.0,
        )

        print("Phase 4: Assign mission 2, backdate, and trigger manual /admin/sweep")
        inc2 = post_incident(client, "Phase 13 E2E Mission 2")
        m2 = wait_for_mission(client, inc2["id"])
        m2_id = m2["id"]
        asyncio.run(backdate_col(m2_id, "assigned_at", 180))
        r_sw = client.post(f"{S3_BASE}/api/v1/admin/sweep", headers=headers)
        assert r_sw.status_code == 200, r_sw.text
        assert r_sw.json()["aborted_count"] >= 1
        assert client.get(f"{S3_BASE}/api/v1/missions/{m2_id}").json()["status"] == "aborted"
        assert "s3_timeout_sweeper_manual_runs_total" in client.get(f"{S3_BASE}/metrics").text
        assert client.get(f"{S3_BASE}/health").json()["status"] == "ok"

        print("Phase 5: Verify mission_events completeness")
        ev1 = asyncio.run(get_events(m1_id))
        ev2 = asyncio.run(get_events(m2_id))
        assert ev1 == [
            ("assigned", "pipeline"),
            ("extended", "operator"),
            ("aborted", "sweeper"),
        ], ev1
        assert ev2 == [("assigned", "pipeline"), ("aborted", "sweeper")], ev2
        print("ALL PHASE 13 OPERATOR CONTROLS E2E CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
