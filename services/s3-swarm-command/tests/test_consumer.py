"""Tests for S3 consumer decode, DLQ reasons, race retries, and Kafka commit semantics."""

import json
import uuid
from types import SimpleNamespace

from app.clients.s1_client import FetchFailed
from app.consumers.base import (
    MalformedDispatchError,
    ReservationRaceError,
    handle_raw_dispatch_message,
)
from app.consumers.kafka import KafkaDispatchConsumer
from app.metrics import DISPATCH_MALFORMED_TOTAL


class _FakeKafkaClient:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1


def _valid_dispatch_bytes() -> bytes:
    return json.dumps(
        {
            "id": str(uuid.uuid4()),
            "incident_id": str(uuid.uuid4()),
            "triage_result_id": str(uuid.uuid4()),
            "decision": "ready",
            "nearest_base": "base-delhi-01",
            "distance_km": 12.0,
            "recommended_assets": {"drones": 2, "personnel": 2, "equipment": []},
        }
    ).encode("utf-8")


async def test_malformed_and_s1_errors_route_to_dlq():
    before = DISPATCH_MALFORMED_TOTAL.labels(bus="kafka")._value.get()
    dlq: list[dict] = []

    async def _dlq(p):
        dlq.append(p)

    async def _ok(_d, _b):
        return None

    async def _nf(_d, _b):
        raise MalformedDispatchError("s1_incident_not_found", "404")

    async def _unr(_d, _b):
        raise FetchFailed("down")

    raw = _valid_dispatch_bytes()
    assert await handle_raw_dispatch_message(b"{bad", "kafka", _ok, _dlq) is True
    assert await handle_raw_dispatch_message(raw, "kafka", _nf, _dlq) is True
    assert await handle_raw_dispatch_message(raw, "kafka", _unr, _dlq) is True
    assert [m["reason"] for m in dlq] == [
        "dispatch_schema_invalid",
        "s1_incident_not_found",
        "s1_unreachable",
    ]
    assert DISPATCH_MALFORMED_TOTAL.labels(bus="kafka")._value.get() == before + 3


async def test_reservation_race_retries_then_dlq():
    dlq: list[dict] = []
    calls = 0

    async def _always_race(_d, _b):
        nonlocal calls
        calls += 1
        raise ReservationRaceError("uq_reserved_unit collision")

    async def _dlq(p):
        dlq.append(p)

    assert (
        await handle_raw_dispatch_message(
            _valid_dispatch_bytes(), "kafka", _always_race, _dlq, reservation_retries=3
        )
        is True
    )
    assert calls == 3
    assert dlq[0]["reason"] == "reservation_race_persistent"


async def test_kafka_commit_only_on_success():
    client = _FakeKafkaClient()
    consumer = KafkaDispatchConsumer(bootstrap_servers="unused:9092", consumer_client=client)
    rec = SimpleNamespace(value=_valid_dispatch_bytes())

    async def _ok(_d, _b):
        return None

    async def _boom(_d, _b):
        raise RuntimeError("db down")

    assert await consumer.process_record(rec, _ok) is True
    assert client.commits == 1
    assert await consumer.process_record(rec, _boom) is False
    assert client.commits == 1
