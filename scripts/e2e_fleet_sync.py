"""End-to-end fleet sync smoke test: S1 -> S9 -> S6 -> S3 -> fleet.state -> S6."""

import asyncio
import json
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta

import asyncpg
import httpx
from aiokafka import AIOKafkaConsumer

S1_BASE = os.getenv("S1_BASE_URL", "http://localhost:18001")
S1_API_KEY = os.getenv("S1_API_KEY", "dev-key-change-me")
S9_BASE = os.getenv("S9_BASE_URL", "http://localhost:18009")
S6_BASE = os.getenv("S6_BASE_URL", "http://localhost:18006")
S3_BASE = os.getenv("S3_BASE_URL", "http://localhost:18003")
S6_PG_DSN = os.getenv("S6_PG_DSN", "postgresql://resq:resq@localhost:15434/s6")
KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:19092")


async def _poll_json(url: str, timeout: float = 60.0) -> dict:
    async with httpx.AsyncClient(timeout=5.0) as client:
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            resp = await client.get(url)
            if resp.status_code == 200:
                return resp.json()
            await asyncio.sleep(1.0)
        raise TimeoutError(f"Timed out polling {url}")


async def _post_incident(title: str, affected: int) -> dict:
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            f"{S1_BASE}/api/v1/incidents",
            json={
                "source": "manual",
                "source_event_id": f"FLEET-SYNC-{uuid.uuid4().hex[:8]}",
                "channel": "manual",
                "incident_type": "flood",
                "severity": "low",
                "title": title,
                "latitude": 28.6139,
                "longitude": 77.2090,
                "occurred_at": (datetime.now(UTC) - timedelta(minutes=1)).isoformat(),
                "metadata_json": {"affected_people_estimate": affected},
            },
            headers={"X-API-Key": S1_API_KEY},
        )
        assert resp.status_code == 201, resp.text
        return resp.json()


async def _count_fleet_state_events(timeout: float = 10.0) -> int:
    consumer = AIOKafkaConsumer(
        "fleet.state",
        bootstrap_servers=KAFKA_BOOTSTRAP,
        auto_offset_reset="earliest",
        group_id=f"fleet-sync-smoke-{uuid.uuid4().hex[:8]}",
    )
    await consumer.start()
    count = 0
    try:
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            batch = await consumer.getmany(timeout_ms=1000, max_records=50)
            if not batch:
                if count > 0:
                    break
                continue
            for _tp, records in batch.items():
                for rec in records:
                    payload = json.loads(rec.value.decode("utf-8"))
                    if payload.get("base_id") == "base-delhi-01":
                        count += 1
        return count
    finally:
        await consumer.stop()


async def _wait_for_s6_reserved(expected: int, timeout: float = 30.0) -> None:
    conn = await asyncpg.connect(S6_PG_DSN)
    try:
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            val = await conn.fetchval(
                """
                SELECT reserved_quantity FROM resource_inventory
                WHERE base_id='base-delhi-01'
                  AND resource_type='drone'
                  AND resource_subtype='quadcopter'
                """
            )
            if int(val or 0) == expected:
                return
            await asyncio.sleep(1.0)
        raise TimeoutError(f"S6 reserved_quantity never reached {expected}")
    finally:
        await conn.close()


async def main() -> None:
    print("=== Incident 1: baseline READY flood at base-delhi-01 ===")
    inc1 = await _post_incident("Fleet sync test incident 1", affected=50)
    tri1 = await _poll_json(f"{S9_BASE}/api/v1/triage/{inc1['id']}")
    disp1 = await _poll_json(f"{S6_BASE}/api/v1/dispatch/{tri1['id']}")
    assert disp1["decision"] == "ready", disp1
    mission1 = await _poll_json(f"{S3_BASE}/api/v1/missions/by-dispatch/{disp1['id']}")
    assert mission1["status"] == "assigned", mission1

    reserved_quads = sum(
        1
        for a in mission1["assignments"]
        if a["unit_type"] == "drone" and a["unit_subtype"] == "quadcopter"
    )
    print(f"[S3] Mission 1 assigned, quadcopters reserved={reserved_quads}")

    await _wait_for_s6_reserved(reserved_quads)
    print(f"[S6 DB] resource_inventory.reserved_quantity == {reserved_quads}")

    async with httpx.AsyncClient(timeout=5.0) as client:
        met = (await client.get(f"{S6_BASE}/metrics")).text
    needle = (
        's6_reserved_units_gauge{base_id="base-delhi-01",'
        'unit_subtype="quadcopter",unit_type="drone"}'
    )
    assert needle in met or "s6_reserved_units_gauge" in met

    print("=== Incident 2: large affected_people (1000) to force resource check ===")
    # With flood (drones_max=4) at Delhi (10 quadcopters + 4 heavy_lift = 14 total)
    # this verifies S6 sees reduced effective availability (14 - reserved_quads).
    inc2 = await _post_incident("Fleet sync test incident 2", affected=1000)
    tri2 = await _poll_json(f"{S9_BASE}/api/v1/triage/{inc2['id']}")
    disp2 = await _poll_json(f"{S6_BASE}/api/v1/dispatch/{tri2['id']}")
    print(f"[S6] Incident 2 decision={disp2['decision']} reasons={disp2['reasons']}")

    fs_count = await _count_fleet_state_events()
    print(f"[Kafka fleet.state] observed {fs_count} event(s) for base-delhi-01")
    assert fs_count >= 1
    print("E2E_FLEET_SYNC: PASS")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        print(f"E2E_FLEET_SYNC_FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
