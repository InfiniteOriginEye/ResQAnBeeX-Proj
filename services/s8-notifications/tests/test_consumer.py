"""Tests for multi-topic Kafka consumer (event_type from topic, malformed DLQ, commit timing)."""

import json
import uuid
from types import SimpleNamespace

from app.consumers.base import handle_raw_mission_event
from app.consumers.kafka import KafkaMissionConsumer


class _StubKafka:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1


async def test_consumer_uses_topic_not_payload_status():
    seen = []

    async def on_event(ev_type, ev_id, payload, bus):
        seen.append((ev_type, ev_id, bus))

    mid = uuid.uuid4()
    raw = json.dumps({"id": str(mid), "event_type": "spoofed.type"}).encode("utf-8")
    ok = await handle_raw_mission_event(
        raw, event_type="mission.completed", bus="kafka", on_event=on_event
    )
    assert ok is True
    assert seen == [("mission.completed", mid, "kafka")]


async def test_consumer_malformed_goes_to_dlq_and_commits():
    dlq_msgs = []

    async def dlq_pub(p):
        dlq_msgs.append(p)

    async def on_event(*_args):
        raise AssertionError("should not be called")

    ok1 = await handle_raw_mission_event(
        b"not json",
        event_type="mission.assigned",
        bus="kafka",
        on_event=on_event,
        dlq_publish=dlq_pub,
    )
    ok2 = await handle_raw_mission_event(
        b'{"no_id": true}',
        event_type="mission.aborted",
        bus="nats",
        on_event=on_event,
        dlq_publish=dlq_pub,
    )
    assert ok1 is True and ok2 is True
    assert len(dlq_msgs) == 2


async def test_kafka_consumer_does_not_commit_on_handler_failure():
    stub = _StubKafka()
    cons = KafkaMissionConsumer(
        bootstrap_servers="unused",
        topics=["mission.assigned"],
        consumer_client=stub,
    )

    async def boom(*_args):
        raise RuntimeError("db down")

    rec = SimpleNamespace(
        topic="mission.assigned", value=json.dumps({"id": str(uuid.uuid4())}).encode()
    )
    committed = await cons.process_record(rec, boom)
    assert committed is False
    assert stub.commits == 0
