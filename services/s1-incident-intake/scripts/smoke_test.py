"""End-to-end smoke test for S1: POST + NATS + Kafka + WebSocket verification.

Usage (with docker-compose.s1.yml running):
    python services/s1-incident-intake/scripts/smoke_test.py
"""

import asyncio
import json
import os
import sys
import uuid
from datetime import UTC, datetime

import httpx
import nats
import websockets
from aiokafka import AIOKafkaConsumer

S1_BASE = os.getenv("S1_BASE_URL", "http://127.0.0.1:18001")
S1_WS = os.getenv("S1_WS_URL", "ws://127.0.0.1:18001/ws/incidents")
API_KEY = os.getenv("S1_API_KEY", "change-me-dev-api-key")
NATS_URL = os.getenv("NATS_URL", "nats://127.0.0.1:14222")
NATS_SUBJECT = os.getenv("NATS_SUBJECT_INCIDENT_CREATED", "incident.created")
KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "127.0.0.1:19092")
KAFKA_TOPIC = os.getenv("KAFKA_TOPIC_INCIDENTS_CREATED", "incidents.created")


async def run_smoke() -> None:
    event_id = f"SMOKE-{uuid.uuid4().hex[:8]}"
    payload = {
        "source": "smoke_test",
        "source_event_id": event_id,
        "channel": "112",
        "incident_type": "flood",
        "severity": "low",
        "title": "Smoke test flash flood event",
        "description": "Automated end-to-end Phase 2 verification",
        "latitude": 11.528,
        "longitude": 76.1685,
        "occurred_at": datetime.now(UTC).isoformat(),
    }

    nc = await nats.connect(servers=[NATS_URL])
    nats_received: list[dict] = []

    async def on_nats(msg):
        data = json.loads(msg.data.decode("utf-8"))
        if data.get("source_event_id") == event_id:
            nats_received.append(data)

    sub = await nc.subscribe(NATS_SUBJECT, cb=on_nats)
    consumer = AIOKafkaConsumer(
        KAFKA_TOPIC,
        bootstrap_servers=KAFKA_BOOTSTRAP,
        auto_offset_reset="latest",
        group_id=f"s1-smoke-{uuid.uuid4().hex[:6]}",
    )
    await consumer.start()

    try:
        async with websockets.connect(S1_WS) as ws:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    f"{S1_BASE}/api/v1/incidents",
                    json=payload,
                    headers={"X-API-Key": API_KEY},
                )
                assert resp.status_code == 201, f"Expected 201, got {resp.status_code}: {resp.text}"
                created = resp.json()
                assert created["severity"] == "high", f"Expected enriched high: {created}"

            ws_msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=10.0))
            assert ws_msg["event"] == "incident.ingested"
            assert ws_msg["data"]["source_event_id"] == event_id

        # Wait up to 15s for outbox sweeper to deliver to NATS & Kafka
        kafka_matched = False
        deadline = asyncio.get_running_loop().time() + 15.0
        while asyncio.get_running_loop().time() < deadline:
            batches = await consumer.getmany(timeout_ms=500)
            for _, msgs in batches.items():
                for m in msgs:
                    val = json.loads(m.value.decode("utf-8"))
                    if val.get("source_event_id") == event_id:
                        kafka_matched = True
            if kafka_matched and nats_received:
                break
            await asyncio.sleep(0.3)

        assert kafka_matched, f"Did not observe {event_id} on Kafka topic {KAFKA_TOPIC}"
        assert nats_received, f"Did not observe {event_id} on NATS subject {NATS_SUBJECT}"
        print(f"SMOKE OK: id={created['id']} severity={created['severity']} nats=OK kafka=OK ws=OK")
    finally:
        await sub.unsubscribe()
        await nc.drain()
        await consumer.stop()


if __name__ == "__main__":
    try:
        asyncio.run(run_smoke())
    except Exception as exc:
        print(f"SMOKE FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
