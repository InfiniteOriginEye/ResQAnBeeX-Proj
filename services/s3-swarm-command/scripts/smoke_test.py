"""E2E 4-hop smoke test: S1 -> S9 -> S6 -> S3 (ASSIGNED, REJECTED, IDEMPOTENCY)."""

import asyncio
import json
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta

import asyncpg
import httpx
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer

S1_BASE = os.getenv("S1_BASE_URL", "http://localhost:18001")
S1_API_KEY = os.getenv("S1_API_KEY", "dev-key-change-me")
S9_BASE = os.getenv("S9_BASE_URL", "http://localhost:18009")
S6_BASE = os.getenv("S6_BASE_URL", "http://localhost:18006")
S3_BASE = os.getenv("S3_BASE_URL", "http://localhost:18003")
S3_PG_DSN = os.getenv("S3_PG_DSN", "postgresql://resq:resq@localhost:15435/s3")
KAFKA_BOOTSTRAP = os.getenv("S3_KAFKA_BOOTSTRAP_SERVERS", "localhost:19092")


async def _poll_json(url: str, timeout: float = 60.0) -> dict:
    async with httpx.AsyncClient(timeout=5.0) as client:
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            resp = await client.get(url)
            if resp.status_code == 200:
                return resp.json()
            await asyncio.sleep(1.0)
        raise TimeoutError(f"Timed out polling {url}")


async def _wait_for_kafka_event(topic: str, incident_id: str, timeout: float = 60.0) -> dict:
    consumer = AIOKafkaConsumer(
        topic,
        bootstrap_servers=KAFKA_BOOTSTRAP,
        auto_offset_reset="earliest",
        group_id=f"s3-smoke-{uuid.uuid4().hex[:8]}",
    )
    await consumer.start()
    try:
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            batch = await consumer.getmany(timeout_ms=1000, max_records=20)
            for _tp, records in batch.items():
                for rec in records:
                    payload = json.loads(rec.value.decode("utf-8"))
                    if str(payload.get("incident_id")) == incident_id:
                        return payload
        raise TimeoutError(f"Timed out waiting for Kafka {topic} for {incident_id}")
    finally:
        await consumer.stop()


async def _post_incident(title: str) -> dict:
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            f"{S1_BASE}/api/v1/incidents",
            json={
                "source": "manual",
                "source_event_id": f"S3-SMOKE-{uuid.uuid4().hex[:8]}",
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


async def run_scenario_assigned() -> tuple[dict, dict]:
    print("=== Scenario A: ASSIGNED ===")
    inc = await _post_incident("Test flood near Delhi (assigned)")
    inc_id = inc["id"]
    triage = await _poll_json(f"{S9_BASE}/api/v1/triage/{inc_id}")
    assert triage["triage_level"].upper() in {"HIGH", "CRITICAL"}
    dispatch = await _poll_json(f"{S6_BASE}/api/v1/dispatch/{triage['id']}")
    assert dispatch["decision"] == "ready"
    mission, kafka_msg = await asyncio.gather(
        _poll_json(f"{S3_BASE}/api/v1/missions/by-dispatch/{dispatch['id']}"),
        _wait_for_kafka_event("mission.assigned", inc_id),
    )
    assert mission["status"] == "assigned", mission
    assert kafka_msg["status"] == "assigned"
    assert len(kafka_msg["waypoints"]) == 2
    assert kafka_msg["assignments"]
    assert kafka_msg["estimated_arrival_seconds"] >= 0
    print(f"[S3] ASSIGNED mission_id={mission['id']} units={len(mission['assignments'])}")
    return dispatch, mission


async def run_scenario_rejected() -> None:
    print("=== Scenario B: REJECTED (pre-fill 9 quadcopters in S3 DB) ===")
    conn = await asyncpg.connect(S3_PG_DSN)
    placeholder_mission_id = uuid.uuid4()
    inserted_ids: list[uuid.UUID] = []
    try:
        for idx in range(1, 10):
            rid = uuid.uuid4()
            inserted_ids.append(rid)
            await conn.execute(
                """
                INSERT INTO drone_reservations
                  (id, mission_id, base_id, unit_type, unit_subtype, unit_index,
                   status, reserved_at)
                VALUES ($1, $2, 'base-delhi-01', 'drone', 'quadcopter', $3, 'reserved', NOW())
                ON CONFLICT DO NOTHING
                """,
                rid,
                placeholder_mission_id,
                idx,
            )

        inc = await _post_incident("Test flood near Delhi (fleet exhausted)")
        inc_id = inc["id"]
        triage = await _poll_json(f"{S9_BASE}/api/v1/triage/{inc_id}")
        dispatch = await _poll_json(f"{S6_BASE}/api/v1/dispatch/{triage['id']}")
        assert dispatch["decision"] == "ready"
        mission, kafka_msg = await asyncio.gather(
            _poll_json(f"{S3_BASE}/api/v1/missions/by-dispatch/{dispatch['id']}"),
            _wait_for_kafka_event("mission.rejected", inc_id),
        )
        assert mission["status"] == "rejected", mission
        assert mission["outcome_reason"] == "insufficient_fleet_capacity"
        assert kafka_msg["status"] == "rejected"
        print(f"[S3] REJECTED mission_id={mission['id']} detail={kafka_msg['detail']}")
    finally:
        if inserted_ids:
            await conn.execute(
                "DELETE FROM drone_reservations WHERE id = ANY($1::uuid[])", inserted_ids
            )
        await conn.close()


async def run_scenario_idempotency(dispatch: dict, original_mission: dict) -> None:
    print("=== Scenario C: IDEMPOTENCY (redeliver dispatch.ready) ===")
    producer = AIOKafkaProducer(
        bootstrap_servers=KAFKA_BOOTSTRAP,
        value_serializer=lambda v: json.dumps(v).encode("utf-8"),
        key_serializer=lambda k: k.encode("utf-8"),
    )
    await producer.start()
    try:
        await producer.send_and_wait("dispatch.ready", value=dispatch, key=dispatch["incident_id"])
    finally:
        await producer.stop()

    await asyncio.sleep(3.0)
    async with httpx.AsyncClient(timeout=5.0) as client:
        resp = await client.get(f"{S3_BASE}/api/v1/missions?incident_id={dispatch['incident_id']}")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 1, body
        assert body["items"][0]["id"] == original_mission["id"]
    print(f"[S3] IDEMPOTENCY OK total=1 mission_id={original_mission['id']}")


async def main() -> None:
    dispatch, mission = await run_scenario_assigned()
    await run_scenario_rejected()
    await run_scenario_idempotency(dispatch, mission)
    print("S3_E2E_SMOKE_TEST: PASS")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        print(f"SMOKE_TEST_FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
