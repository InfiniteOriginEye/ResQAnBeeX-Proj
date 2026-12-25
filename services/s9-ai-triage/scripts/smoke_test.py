"""End-to-end smoke test: S1 POST -> Kafka/NATS -> S9 -> triage.completed -> REST GET."""

import asyncio
import json
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import nats
from aiokafka import AIOKafkaConsumer

S1_BASE = os.getenv("S1_BASE_URL", "http://localhost:18001")
S1_API_KEY = os.getenv("S1_API_KEY", "dev-key-change-me")
S9_BASE = os.getenv("S9_BASE_URL", "http://localhost:18009")
KAFKA_BOOTSTRAP = os.getenv("S9_KAFKA_BOOTSTRAP", "localhost:19092")
KAFKA_TOPIC = os.getenv("S9_KAFKA_PUBLISH_TOPIC", "triage.completed")
NATS_URL = os.getenv("S9_NATS_URL", "nats://localhost:14222")
NATS_SUBJECT = os.getenv("S9_NATS_PUBLISH_SUBJECT", "triage.completed")
CHECK_NATS = os.getenv("CHECK_NATS", "true").lower() == "true"


async def _wait_for_kafka(incident_id: str, timeout: float = 30.0) -> dict:
    consumer = AIOKafkaConsumer(
        KAFKA_TOPIC,
        bootstrap_servers=KAFKA_BOOTSTRAP,
        auto_offset_reset="earliest",
        group_id=f"s9-smoke-{uuid.uuid4().hex[:8]}",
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
        raise TimeoutError(f"Timed out waiting for Kafka {KAFKA_TOPIC} for {incident_id}")
    finally:
        await consumer.stop()


async def _wait_for_nats(incident_id: str, timeout: float = 30.0) -> dict:
    nc = await nats.connect(servers=[NATS_URL])
    fut: asyncio.Future[dict] = asyncio.get_running_loop().create_future()

    async def _cb(msg) -> None:
        payload = json.loads(msg.data.decode("utf-8"))
        if str(payload.get("incident_id")) == incident_id and not fut.done():
            fut.set_result(payload)

    sub = await nc.subscribe(NATS_SUBJECT, cb=_cb)
    try:
        return await asyncio.wait_for(fut, timeout=timeout)
    finally:
        await sub.unsubscribe()
        await nc.close()


async def _poll_s9_api(incident_id: str, timeout: float = 30.0) -> dict:
    async with httpx.AsyncClient(timeout=5.0) as client:
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            resp = await client.get(f"{S9_BASE}/api/v1/triage/{incident_id}")
            if resp.status_code == 200:
                return resp.json()
            await asyncio.sleep(1.0)
        raise TimeoutError(f"Timed out polling {S9_BASE}/api/v1/triage/{incident_id}")


async def main() -> None:
    source_event_id = f"S9-SMOKE-{uuid.uuid4().hex[:8]}"
    incident_payload = {
        "source": "manual",
        "source_event_id": source_event_id,
        "channel": "manual",
        "incident_type": "flood",
        "severity": "low",
        "title": "S9 E2E flood smoke test",
        "description": "End-to-end verification from S1 through S9 triage.completed",
        "latitude": 11.528,
        "longitude": 76.1685,
        "occurred_at": (datetime.now(UTC) - timedelta(minutes=1)).isoformat(),
        "metadata_json": {"affected_people_estimate": 50},
    }

    async with httpx.AsyncClient(timeout=10.0) as client:
        s1_resp = await client.post(
            f"{S1_BASE}/api/v1/incidents",
            json=incident_payload,
            headers={"X-API-Key": S1_API_KEY},
        )
        assert s1_resp.status_code == 201, f"S1 POST failed: {s1_resp.status_code} {s1_resp.text}"
        created = s1_resp.json()
        incident_id = created["id"]
        print(f"[S1] Created incident id={incident_id} severity={created['severity']}")

    tasks = [_poll_s9_api(incident_id), _wait_for_kafka(incident_id)]
    if CHECK_NATS:
        tasks.append(_wait_for_nats(incident_id))

    results = await asyncio.gather(*tasks)
    api_result = results[0]
    kafka_event = results[1]

    assert api_result["incident_id"] == incident_id
    assert api_result["id"]
    assert api_result["triage_level"] == "HIGH", api_result
    assert kafka_event["incident_id"] == incident_id
    assert kafka_event["id"] == api_result["id"]
    print(
        f"[S9 API] OK id={api_result['id']} incident_id={incident_id} "
        f"triage_level={api_result['triage_level']} score={api_result['priority_score']}"
    )
    print(f"[Kafka {KAFKA_TOPIC}] OK flat event id={kafka_event['id']}")
    if CHECK_NATS:
        nats_event = results[2]
        assert nats_event["incident_id"] == incident_id
        print(f"[NATS {NATS_SUBJECT}] OK flat event id={nats_event['id']}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        print(f"SMOKE_TEST_FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
