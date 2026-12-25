"""E2E 4-phase mission lifecycle smoke test: assign -> complete -> recover -> idempotency/auth."""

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
S3_API_KEY = os.getenv("S3_API_KEY", "dev-key-change-me")
S3_PG_DSN = os.getenv("S3_PG_DSN", "postgresql://resq:resq@localhost:15435/s3")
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


async def _post_incident(title: str) -> dict:
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            f"{S1_BASE}/api/v1/incidents",
            json={
                "source": "manual",
                "source_event_id": f"LIFE-{uuid.uuid4().hex[:8]}",
                "channel": "manual",
                "incident_type": "flood",
                "severity": "low",
                "title": title,
                "latitude": 28.6139,
                "longitude": 77.2090,
                "occurred_at": (datetime.now(UTC) - timedelta(minutes=1)).isoformat(),
                "metadata_json": {"affected_people_estimate": 50},
            },
            headers={"X-API-Key": S1_API_KEY},
        )
        assert resp.status_code == 201, resp.text
        return resp.json()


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


async def _wait_for_kafka_topic(topic: str, match_fn, timeout: float = 30.0) -> dict:
    consumer = AIOKafkaConsumer(
        topic,
        bootstrap_servers=KAFKA_BOOTSTRAP,
        auto_offset_reset="earliest",
        group_id=f"life-smoke-{uuid.uuid4().hex[:8]}",
    )
    await consumer.start()
    try:
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            batch = await consumer.getmany(timeout_ms=1000, max_records=30)
            for _tp, records in batch.items():
                for rec in records:
                    payload = json.loads(rec.value.decode("utf-8"))
                    if match_fn(payload):
                        return payload
        raise TimeoutError(f"Timed out waiting for Kafka {topic}")
    finally:
        await consumer.stop()


async def main() -> None:
    print("=== Phase 1: Assignment ===")
    inc1 = await _post_incident("Lifecycle test 1")
    tri1 = await _poll_json(f"{S9_BASE}/api/v1/triage/{inc1['id']}")
    disp1 = await _poll_json(f"{S6_BASE}/api/v1/dispatch/{tri1['id']}")
    assert disp1["decision"] == "ready"
    m1 = await _poll_json(f"{S3_BASE}/api/v1/missions/by-dispatch/{disp1['id']}")
    assert m1["status"] == "assigned"
    quads_n = sum(
        1
        for a in m1["assignments"]
        if a["unit_type"] == "drone" and a["unit_subtype"] == "quadcopter"
    )
    await _wait_for_s6_reserved(quads_n)
    print(f"[Phase 1] OK mission1={m1['id']} quads_reserved={quads_n}")

    print("=== Phase 2: Completion & Release ===")
    async with httpx.AsyncClient(timeout=10.0) as client:
        comp = await client.post(
            f"{S3_BASE}/api/v1/missions/{m1['id']}/complete",
            json={"completion_reason": "objective_achieved"},
            headers={"X-API-Key": S3_API_KEY},
        )
        assert comp.status_code == 200, comp.text
        assert comp.json()["status"] == "completed"
        assert comp.json()["completion_reason"] == "objective_achieved"

    s3_conn = await asyncpg.connect(S3_PG_DSN)
    try:
        unreleased = await s3_conn.fetchval(
            "SELECT COUNT(*) FROM drone_reservations WHERE mission_id=$1 AND status='reserved'",
            uuid.UUID(m1["id"]),
        )
        assert unreleased == 0, f"Expected 0 reserved rows, got {unreleased}"
        outbox_before = await s3_conn.fetchval(
            "SELECT COUNT(*) FROM swarm_outbox WHERE mission_id=$1 AND topic='mission.completed'",
            uuid.UUID(m1["id"]),
        )
    finally:
        await s3_conn.close()

    comp_evt = await _wait_for_kafka_topic(
        "mission.completed", lambda p: str(p.get("id")) == m1["id"]
    )
    assert comp_evt["status"] == "completed"
    await _wait_for_s6_reserved(0)
    print(f"[Phase 2] OK mission1 released {len(comp_evt['released_units'])} units, S6 reserved=0")

    print("=== Phase 3: Capacity Recovery ===")
    inc2 = await _post_incident("Lifecycle test 2")
    tri2 = await _poll_json(f"{S9_BASE}/api/v1/triage/{inc2['id']}")
    disp2 = await _poll_json(f"{S6_BASE}/api/v1/dispatch/{tri2['id']}")
    assert disp2["decision"] == "ready"
    m2 = await _poll_json(f"{S3_BASE}/api/v1/missions/by-dispatch/{disp2['id']}")
    assert m2["status"] == "assigned"
    print(f"[Phase 3] OK mission2={m2['id']} assigned after recovery")

    print("=== Phase 4: Idempotency, Invalid Transition, Auth ===")
    async with httpx.AsyncClient(timeout=10.0) as client:
        repeat = await client.post(
            f"{S3_BASE}/api/v1/missions/{m1['id']}/complete",
            headers={"X-API-Key": S3_API_KEY},
        )
        assert repeat.status_code == 200 and repeat.json()["status"] == "completed"

        bad_abort = await client.post(
            f"{S3_BASE}/api/v1/missions/{m1['id']}/abort",
            headers={"X-API-Key": S3_API_KEY},
        )
        assert bad_abort.status_code == 409

        no_auth = await client.post(f"{S3_BASE}/api/v1/missions/{m2['id']}/complete")
        assert no_auth.status_code == 401

    s3_conn = await asyncpg.connect(S3_PG_DSN)
    try:
        outbox_after = await s3_conn.fetchval(
            "SELECT COUNT(*) FROM swarm_outbox WHERE mission_id=$1 AND topic='mission.completed'",
            uuid.UUID(m1["id"]),
        )
        assert outbox_after == outbox_before
    finally:
        await s3_conn.close()

    print("[Phase 4] OK idempotent 200, invalid abort 409, missing key 401")
    print("E2E_MISSION_LIFECYCLE: PASS")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        print(f"E2E_MISSION_LIFECYCLE_FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
