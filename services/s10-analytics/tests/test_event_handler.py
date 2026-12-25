"""Tests for S10 event decoding, occurred_at extraction, DLQ routing, and metrics."""

import json
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.aggregation.event_handler import record_consumer_dlq, record_raw_event
from app.consumers.base import handle_raw_pipeline_event
from app.metrics import EVENTS_CONSUMED_TOTAL, RAW_EVENTS_WRITTEN_TOTAL
from app.models import ConsumerDlq, RawEvent


def _counter_val(counter, **labels) -> float:
    return counter.labels(**labels)._value.get() if labels else counter._value.get()


@pytest.mark.parametrize(
    ("event_type", "ts_field", "ts_value"),
    [
        ("incidents.created", "ingested_at", "2026-12-01T10:11:12Z"),
        ("triage.completed", "triaged_at", "2026-12-01T10:12:12Z"),
        ("dispatch.ready", "decided_at", "2026-12-01T10:13:12Z"),
        ("dispatch.blocked", "decided_at", "2026-12-01T10:14:12Z"),
        ("mission.assigned", "assigned_at", "2026-12-01T10:15:12Z"),
        ("mission.started", "in_progress_at", "2026-12-01T10:16:12Z"),
        ("mission.completed", "completed_at", "2026-12-01T10:17:12Z"),
        ("mission.aborted", "aborted_at", "2026-12-01T10:18:12Z"),
        ("mission.rejected", "rejected_at", "2026-12-01T10:19:12Z"),
    ],
)
async def test_all_nine_event_types_inserted_with_correct_occurred_at(
    db_session_factory: async_sessionmaker[AsyncSession],
    event_type: str,
    ts_field: str,
    ts_value: str,
) -> None:
    ev_id = uuid.uuid4()
    payload = {"id": str(ev_id), ts_field: ts_value, "extra": "ok"}

    before_consumed = _counter_val(EVENTS_CONSUMED_TOTAL, bus="kafka", event_type=event_type)
    before_written = _counter_val(RAW_EVENTS_WRITTEN_TOTAL)

    async with db_session_factory() as session:
        inserted = await record_raw_event(
            session,
            event_type=event_type,
            event_id=ev_id,
            payload=payload,
            bus="kafka",
        )

    assert inserted is True
    assert _counter_val(EVENTS_CONSUMED_TOTAL, bus="kafka", event_type=event_type) == (
        before_consumed + 1
    )
    assert _counter_val(RAW_EVENTS_WRITTEN_TOTAL) == before_written + 1

    async with db_session_factory() as session:
        row = (
            await session.scalars(
                select(RawEvent).where(
                    RawEvent.event_type == event_type, RawEvent.event_id == ev_id
                )
            )
        ).one()
    expected = datetime.fromisoformat(ts_value.replace("Z", "+00:00")).replace(tzinfo=None)
    assert row.occurred_at.replace(tzinfo=None) == expected


async def test_event_type_derived_from_topic_ignoring_spoofed_payload(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    ev_id = uuid.uuid4()
    raw = json.dumps(
        {
            "id": str(ev_id),
            "event_type": "spoofed.fake.event",
            "source": "112",
            "severity": "high",
            "ingested_at": datetime.now(UTC).isoformat(),
        }
    ).encode("utf-8")

    async def _on_event(ev_type, parsed_id, payload, bus):
        async with db_session_factory() as session:
            await record_raw_event(
                session, event_type=ev_type, event_id=parsed_id, payload=payload, bus=bus
            )

    await handle_raw_pipeline_event(
        raw,
        event_type="incidents.created",
        bus="nats",
        on_event=_on_event,
    )

    async with db_session_factory() as session:
        row = (await session.scalars(select(RawEvent).where(RawEvent.event_id == ev_id))).one()
    assert row.event_type == "incidents.created"


@pytest.mark.parametrize(
    "raw_bytes",
    [
        b"not-valid-json",
        b'["a", "list", "not", "object"]',
        json.dumps({"no_id": True}).encode("utf-8"),
        json.dumps({"id": "not-a-uuid"}).encode("utf-8"),
    ],
)
async def test_malformed_events_routed_to_consumer_dlq(
    db_session_factory: async_sessionmaker[AsyncSession],
    raw_bytes: bytes,
) -> None:
    called = False

    async def _on_event(*_args):
        nonlocal called
        called = True

    async def _dlq_sink(bus: str, topic: str, data: bytes, err: str) -> None:
        async with db_session_factory() as session:
            await record_consumer_dlq(session, bus=bus, topic=topic, raw_bytes=data, error=err)

    acked = await handle_raw_pipeline_event(
        raw_bytes,
        event_type="incidents.created",
        bus="kafka",
        on_event=_on_event,
        dlq_sink=_dlq_sink,
    )

    assert acked is True
    assert called is False
    async with db_session_factory() as session:
        rows = list((await session.scalars(select(ConsumerDlq))).all())
    assert len(rows) == 1
    assert rows[0].source_bus == "kafka"
    assert rows[0].source_topic == "incidents.created"
    assert rows[0].last_error is not None
