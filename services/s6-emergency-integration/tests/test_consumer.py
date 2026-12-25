"""Tests for S6 consumer decoding, DLQ reasons, and Kafka commit/pause semantics."""

import json
import uuid
from types import SimpleNamespace

from app.clients.s1_client import FetchFailed
from app.consumers.base import MalformedTriageError, handle_raw_triage_message
from app.consumers.kafka import KafkaTriageConsumer
from app.metrics import TRIAGE_MALFORMED_TOTAL


class _FakeKafkaClient:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1


class _FakeDlqProducer:
    def __init__(self) -> None:
        self.messages: list[tuple[str, dict]] = []

    async def send_and_wait(self, topic: str, value: dict) -> None:
        self.messages.append((topic, value))


def _valid_triage_bytes() -> bytes:
    return json.dumps(
        {
            "id": str(uuid.uuid4()),
            "incident_id": str(uuid.uuid4()),
            "triage_level": "HIGH",
            "response_tier": "district",
            "priority_score": 80,
            "resource_requirements": {"drones": 2, "personnel": 4, "equipment": []},
        }
    ).encode("utf-8")


async def test_malformed_json_routes_to_dlq_and_increments_metric():
    before = TRIAGE_MALFORMED_TOTAL.labels(bus="kafka")._value.get()
    dlq: list[dict] = []

    async def _on_triage(_t, _b):
        raise AssertionError("should not be called")

    async def _dlq_pub(payload):
        dlq.append(payload)

    assert await handle_raw_triage_message(b"{bad-json", "kafka", _on_triage, _dlq_pub) is True
    assert len(dlq) == 1
    assert dlq[0]["reason"] == "triage_schema_invalid"
    assert TRIAGE_MALFORMED_TOTAL.labels(bus="kafka")._value.get() == before + 1


async def test_s1_not_found_and_unreachable_dlq_with_exact_reasons():
    dlq: list[dict] = []

    async def _dlq_pub(payload):
        dlq.append(payload)

    async def _not_found(_t, _b):
        raise MalformedTriageError("s1_incident_not_found", "404")

    async def _unreachable(_t, _b):
        raise FetchFailed("connection refused")

    raw = _valid_triage_bytes()
    assert await handle_raw_triage_message(raw, "kafka", _not_found, _dlq_pub) is True
    assert await handle_raw_triage_message(raw, "kafka", _unreachable, _dlq_pub) is True
    assert [m["reason"] for m in dlq] == ["s1_incident_not_found", "s1_unreachable"]


async def test_kafka_commit_on_success_and_no_commit_on_transient_failure():
    client = _FakeKafkaClient()
    dlq = _FakeDlqProducer()
    consumer = KafkaTriageConsumer(
        bootstrap_servers="unused:9092",
        consumer_client=client,
        dlq_producer=dlq,
    )
    rec = SimpleNamespace(value=_valid_triage_bytes())

    async def _ok(_t, _b):
        return None

    assert await consumer.process_record(rec, _ok) is True
    assert client.commits == 1

    async def _boom(_t, _b):
        raise RuntimeError("db temporarily down")

    assert await consumer.process_record(rec, _boom) is False
    assert client.commits == 1
