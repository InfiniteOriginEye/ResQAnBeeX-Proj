"""E2E smoke test: S1 -> S9 -> S6 across both READY (Delhi) and BLOCKED (Mumbai) scenarios."""

import asyncio
import json
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta

import httpx
from aiokafka import AIOKafkaConsumer

S1_BASE = os.getenv("S1_BASE_URL", "http://localhost:18001")
S1_API_KEY = os.getenv("S1_API_KEY", "dev-key-change-me")
S9_BASE = os.getenv("S9_BASE_URL", "http://localhost:18009")
S6_BASE = os.getenv("S6_BASE_URL", "http://localhost:18006")
KAFKA_BOOTSTRAP = os.getenv("S6_KAFKA_BOOTSTRAP_SERVERS", "localhost:19092")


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
        group_id=f"s6-smoke-{uuid.uuid4().hex[:8]}",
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
        raise TimeoutError(f"Timed out waiting for Kafka {topic} for incident {incident_id}")
    finally:
        await consumer.stop()


async def _post_incident(payload: dict) -> dict:
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            f"{S1_BASE}/api/v1/incidents",
            json=payload,
            headers={"X-API-Key": S1_API_KEY},
        )
        assert resp.status_code == 201, f"S1 POST failed: {resp.status_code} {resp.text}"
        return resp.json()


async def run_scenario_ready() -> None:
    print("=== Scenario A: READY (Delhi flood) ===")
    inc = await _post_incident(
        {
            "source": "manual",
            "source_event_id": f"S6-READY-{uuid.uuid4().hex[:8]}",
            "channel": "manual",
            "incident_type": "flood",
            "severity": "low",
            "title": "Test flood near Delhi",
            "description": "Smoke test Scenario A (expected READY)",
            "latitude": 28.6139,
            "longitude": 77.2090,
            "occurred_at": (datetime.now(UTC) - timedelta(minutes=1)).isoformat(),
            "metadata_json": {"affected_people_estimate": 50},
        }
    )
    inc_id = inc["id"]
    print(f"[S1] 201 incident_id={inc_id} severity={inc['severity']}")

    triage = await _poll_json(f"{S9_BASE}/api/v1/triage/{inc_id}")
    assert triage["triage_level"].upper() in {"HIGH", "CRITICAL"}, triage
    triage_id = triage["id"]
    print(f"[S9] 200 triage_result_id={triage_id} triage_level={triage['triage_level']}")

    dispatch, kafka_msg = await asyncio.gather(
        _poll_json(f"{S6_BASE}/api/v1/dispatch/{triage_id}"),
        _wait_for_kafka_event("dispatch.ready", inc_id),
    )
    assert dispatch["decision"] == "ready", dispatch
    assert kafka_msg["incident_id"] == inc_id
    assert kafka_msg["decision"] == "ready"
    assert kafka_msg["nearest_base"]
    assert kafka_msg["recommended_assets"]["resource_ids"]
    print(
        f"[S6] OK decision=ready base={dispatch['nearest_base']} "
        f"distance_km={dispatch['distance_km']}"
    )
    print(f"[Kafka dispatch.ready] OK id={kafka_msg['id']}")


async def run_scenario_blocked() -> None:
    print("=== Scenario B: BLOCKED (Mumbai active high-severity hazard) ===")
    inc = await _post_incident(
        {
            "source": "manual",
            "source_event_id": f"S6-BLOCKED-{uuid.uuid4().hex[:8]}",
            "channel": "manual",
            "incident_type": "fire",
            "severity": "medium",
            "title": "Test incident near Mumbai fire",
            "description": "Smoke test Scenario B (expected BLOCKED by hazard)",
            "latitude": 19.0760,
            "longitude": 72.8777,
            "occurred_at": (datetime.now(UTC) - timedelta(minutes=1)).isoformat(),
            "metadata_json": {"affected_people_estimate": 20},
        }
    )
    inc_id = inc["id"]
    print(f"[S1] 201 incident_id={inc_id} severity={inc['severity']}")

    triage = await _poll_json(f"{S9_BASE}/api/v1/triage/{inc_id}")
    triage_id = triage["id"]
    print(f"[S9] 200 triage_result_id={triage_id} triage_level={triage['triage_level']}")

    dispatch, kafka_msg = await asyncio.gather(
        _poll_json(f"{S6_BASE}/api/v1/dispatch/{triage_id}"),
        _wait_for_kafka_event("dispatch.blocked", inc_id),
    )
    assert dispatch["decision"] == "blocked", dispatch
    assert any("hazard_in_area:hz-fire-mumbai-01:fire" in r for r in dispatch["reasons"]), dispatch
    assert kafka_msg["decision"] == "blocked"
    assert kafka_msg["reasons"]
    print(f"[S6] OK decision=blocked reasons={dispatch['reasons']}")
    print(f"[Kafka dispatch.blocked] OK id={kafka_msg['id']}")


async def main() -> None:
    await run_scenario_ready()
    await run_scenario_blocked()
    print("S6_E2E_SMOKE_TEST: PASS")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        print(f"SMOKE_TEST_FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
