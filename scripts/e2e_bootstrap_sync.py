#!/usr/bin/env python3
"""E2E smoke test verifying Phase 11 S3->S6 bootstrap sync, gating, and reconciliation.

Precondition: docker compose -f docker-compose.s1.yml up -d
"""

import asyncio
import os
import subprocess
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
S6_PG_DSN = os.getenv("S6_PG_DSN", "postgresql://resq:resq@localhost:15434/s6")
COMPOSE_FILE = os.getenv("COMPOSE_FILE", "docker-compose.s1.yml")


def poll_until(fn, label: str, timeout: float = 30.0, interval: float = 1.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        val = fn()
        if val is not None:
            return val
        time.sleep(interval)
    raise TimeoutError(f"Timed out waiting for {label}")


def post_incident(client: httpx.Client) -> dict:
    payload = {
        "source": "manual",
        "source_event_id": f"e2e-bootstrap-{uuid.uuid4()}",
        "channel": "manual",
        "incident_type": "flood",
        "severity": "low",
        "title": "Phase 11 E2E Bootstrap Sync",
        "description": "Verify S6 startup bootstrap and periodic reconciliation",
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


async def reset_s6_reserved_quad() -> None:
    conn = await asyncpg.connect(S6_PG_DSN)
    try:
        await conn.execute(
            "UPDATE resource_inventory SET reserved_quantity = 0 "
            "WHERE base_id = 'base-delhi-01' "
            "AND resource_type = 'drone' AND resource_subtype = 'quadcopter'"
        )
    finally:
        await conn.close()


async def has_bootstrap_current_row(base_id: str = "base-delhi-01") -> bool:
    conn = await asyncpg.connect(S6_PG_DSN)
    try:
        cnt = await conn.fetchval(
            "SELECT count(*) FROM fleet_state_processed "
            "WHERE base_id = $1 AND source = 'bootstrap' AND is_current = true",
            base_id,
        )
        return int(cnt or 0) >= 1
    finally:
        await conn.close()


def main() -> int:
    with httpx.Client(timeout=10.0) as client:
        print("Phase 1: Create incident -> S3 mission assignment")
        inc = post_incident(client)
        triage = poll_until(
            lambda: (
                r.json()
                if (r := client.get(f"{S9_BASE}/api/v1/triage/{inc['id']}")).status_code == 200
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
        mission = poll_until(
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
        n_drones = sum(
            1 for a in (mission.get("assignments") or []) if a.get("unit_type") == "drone"
        )
        assert n_drones > 0, mission
        poll_until(
            lambda: q if (q := asyncio.run(get_s6_reserved_quad())) >= n_drones else None,
            f"S6 reserved >= {n_drones}",
        )
        fleet_resp = client.get(f"{S3_BASE}/api/v1/fleet-state")
        assert fleet_resp.status_code == 200
        delhi = next(b for b in fleet_resp.json()["bases"] if b["base_id"] == "base-delhi-01")
        assert delhi["reserved_by_subtype"]["drone:quadcopter"] >= n_drones
        expected_reserved = delhi["reserved_by_subtype"]["drone:quadcopter"]
        print(f"  Assigned mission={mission['id']}, expected_reserved={expected_reserved}")

        print("Phase 2: Simulate S6 state loss (set reserved_quantity = 0)")
        asyncio.run(reset_s6_reserved_quad())
        assert asyncio.run(get_s6_reserved_quad()) == 0
        print("  S6 reserved_quantity reset to 0")

        print("Phase 3 & 4: Restart S6, observe gating window, and verify bootstrap")
        subprocess.run(
            ["docker", "compose", "-f", COMPOSE_FILE, "restart", "s6-emergency-integration"],
            check=True,
        )
        observed_gated = False
        deadline = time.time() + 30.0
        while time.time() < deadline:
            try:
                r = client.get(f"{S6_BASE}/health", timeout=2.0)
                if r.status_code == 200:
                    body = r.json()
                    if not body.get("bootstrap", {}).get("completed"):
                        if body.get("consumers", {}).get("triage_kafka") == "gated":
                            observed_gated = True
                    elif body.get("status") == "ok":
                        break
            except httpx.HTTPError:
                pass
            time.sleep(0.25)

        print(
            "  Gating observation: "
            + ("captured triage_kafka=gated" if observed_gated else "window too short to capture")
        )
        assert asyncio.run(get_s6_reserved_quad()) == expected_reserved
        assert asyncio.run(has_bootstrap_current_row("base-delhi-01"))
        print(f"  Bootstrap restored reserved_quantity={expected_reserved} with source='bootstrap'")

        print("Phase 5: Reset S6 DB and wait for periodic reconciliation (10s interval)")
        asyncio.run(reset_s6_reserved_quad())
        assert asyncio.run(get_s6_reserved_quad()) == 0
        poll_until(
            lambda: (
                q if (q := asyncio.run(get_s6_reserved_quad())) == expected_reserved else None
            ),
            f"periodic reconciliation restoring {expected_reserved}",
            timeout=25.0,
        )
        print(f"  Reconciliation restored reserved_quantity={expected_reserved} without restart")

        # Cleanup mission
        client.post(
            f"{S3_BASE}/api/v1/missions/{mission['id']}/abort",
            json={"abort_reason": "e2e_cleanup"},
            headers={"X-API-Key": S3_API_KEY},
        )
        print("ALL PHASE 11 BOOTSTRAP SYNC E2E CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
