"""Tests for dedicated fleet.state consumer (valid, malformed, commit/pause, dual-bus)."""

import json
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

from app.consumers.fleet_state_consumer import (
    KafkaFleetStateConsumer,
    handle_raw_fleet_state_message,
)
from app.metrics import FLEET_STATE_MALFORMED_TOTAL
from app.service_fleet_state import apply_fleet_state


class _FakeKafkaClient:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1


def _valid_fs_bytes(event_id: str | None = None) -> bytes:
    now = datetime.now(UTC).isoformat()
    return json.dumps(
        {
            "event_id": event_id or str(uuid.uuid4()),
            "base_id": "base-delhi-01",
            "reserved_by_subtype": {"drone:quadcopter": 3},
            "reason": "mission_assigned",
            "mission_id": str(uuid.uuid4()),
            "assigned_at": now,
            "occurred_at": now,
        }
    ).encode("utf-8")


async def test_fleet_state_malformed_and_missing_field_dlq():
    before = FLEET_STATE_MALFORMED_TOTAL.labels(bus="kafka")._value.get()
    dlq: list[dict] = []

    async def _dlq(p):
        dlq.append(p)

    async def _on_fs(_e, _b):
        raise AssertionError("must not be called")

    assert await handle_raw_fleet_state_message(b"{bad", "kafka", _on_fs, _dlq) is True
    assert await handle_raw_fleet_state_message(b'{"reason":"x"}', "kafka", _on_fs, _dlq) is True
    assert len(dlq) == 2
    assert FLEET_STATE_MALFORMED_TOTAL.labels(bus="kafka")._value.get() == before + 2


async def test_fleet_state_commit_only_on_success_and_dual_bus_dedupe(seeded_factory):
    client = _FakeKafkaClient()
    consumer = KafkaFleetStateConsumer(bootstrap_servers="unused:9092", consumer_client=client)
    rec = SimpleNamespace(value=_valid_fs_bytes())

    applied_calls = 0

    async def _ok(event, bus):
        nonlocal applied_calls
        async with seeded_factory() as session:
            if await apply_fleet_state(event, session, bus=bus):
                applied_calls += 1

    assert await consumer.process_record(rec, _ok) is True
    assert client.commits == 1
    assert applied_calls == 1

    # Redeliver same event_id from NATS -> idempotently skipped
    assert await handle_raw_fleet_state_message(rec.value, "nats", _ok) is True
    assert applied_calls == 1

    async def _boom(_e, _b):
        raise RuntimeError("db error")

    assert await consumer.process_record(rec, _boom) is False
    assert client.commits == 1
