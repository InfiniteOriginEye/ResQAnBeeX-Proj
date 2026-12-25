"""Tests for Kafka/NATS message decoding, DLQ routing, commit semantics, and LRU dedupe."""

import json
import uuid
from types import SimpleNamespace

from app.consumers.base import decode_incident_message, handle_raw_message
from app.consumers.composite import CompositeConsumer
from app.consumers.kafka import KafkaIncidentConsumer
from app.metrics import INCIDENTS_MALFORMED_TOTAL


def _counter_val(counter, **labels) -> float:
    return counter.labels(**labels)._value.get()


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


async def test_decode_flat_and_wrapped_payloads():
    inc_id = str(uuid.uuid4())
    flat = json.dumps(
        {
            "id": inc_id,
            "source": "erss_112",
            "incident_type": "flood",
            "severity": "high",
            "is_recent": True,
            "extra_future_field": "ignored",
        }
    ).encode("utf-8")
    parsed, err = decode_incident_message(flat, bus="kafka")
    assert err is None
    assert parsed is not None
    assert str(parsed["id"]) == inc_id

    wrapped = json.dumps({"event": "incident.ingested", "data": json.loads(flat)}).encode("utf-8")
    parsed_w, err_w = decode_incident_message(wrapped, bus="nats")
    assert err_w is None
    assert parsed_w is not None
    assert str(parsed_w["id"]) == inc_id


async def test_malformed_json_and_missing_field_route_to_dlq():
    before = _counter_val(INCIDENTS_MALFORMED_TOTAL, bus="kafka")
    dlq_events: list[dict] = []
    called = False

    async def _on_inc(_inc, _bus):
        nonlocal called
        called = True

    async def _dlq(payload):
        dlq_events.append(payload)

    assert await handle_raw_message(b"{not-json", "kafka", _on_inc, _dlq) is True
    assert await handle_raw_message(b'{"severity":"high"}', "kafka", _on_inc, _dlq) is True
    assert called is False
    assert len(dlq_events) == 2
    assert _counter_val(INCIDENTS_MALFORMED_TOTAL, bus="kafka") == before + 2


async def test_kafka_commit_on_success_and_no_commit_on_failure():
    fake_client = _FakeKafkaClient()
    fake_dlq = _FakeDlqProducer()
    consumer = KafkaIncidentConsumer(
        bootstrap_servers="unused:9092",
        consumer_client=fake_client,
        dlq_producer=fake_dlq,
    )
    payload = json.dumps(
        {
            "id": str(uuid.uuid4()),
            "source": "manual",
            "incident_type": "fire",
            "severity": "medium",
            "is_recent": True,
        }
    ).encode("utf-8")
    rec = SimpleNamespace(value=payload)

    seen = []

    async def _ok(inc, bus):
        seen.append((inc["incident_type"], bus))

    assert await consumer.process_record(rec, _ok) is True
    assert fake_client.commits == 1
    assert len(seen) == 1

    async def _boom(_inc, _bus):
        raise RuntimeError("db temporarily down")

    assert await consumer.process_record(rec, _boom) is False
    # Offset must NOT be committed when processing raises
    assert fake_client.commits == 1


async def test_composite_consumer_lru_dedupes_across_buses():
    inc_id = str(uuid.uuid4())
    processed: list[tuple[str, str]] = []

    class _ScriptedConsumer:
        def __init__(self, name: str) -> None:
            self.name = name
            self.is_running = True

        def status(self) -> str:
            return "running"

        async def start(self) -> None:
            return None

        async def stop(self) -> None:
            return None

        async def run(self, on_incident) -> None:
            await on_incident({"id": inc_id, "incident_type": "flood"}, self.name)

    async def _handler(inc, bus):
        processed.append((inc["id"], bus))

    comp = CompositeConsumer([_ScriptedConsumer("kafka"), _ScriptedConsumer("nats")])
    await comp.run(_handler)
    assert len(processed) == 1
