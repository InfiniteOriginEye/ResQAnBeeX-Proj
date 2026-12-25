"""Tests for raw_events idempotency on (event_type, event_id)."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.aggregation.event_handler import record_raw_event
from app.metrics import RAW_EVENTS_WRITTEN_TOTAL
from app.models import RawEvent


async def test_duplicate_event_type_and_id_is_skipped(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    ev_id = uuid.uuid4()
    payload = {
        "id": str(ev_id),
        "source": "112",
        "severity": "critical",
        "ingested_at": datetime.now(UTC).isoformat(),
    }

    before_written = RAW_EVENTS_WRITTEN_TOTAL._value.get()
    async with db_session_factory() as session:
        first = await record_raw_event(
            session, event_type="incidents.created", event_id=ev_id, payload=payload, bus="kafka"
        )
    async with db_session_factory() as session:
        second = await record_raw_event(
            session, event_type="incidents.created", event_id=ev_id, payload=payload, bus="nats"
        )

    assert first is True
    assert second is False
    assert RAW_EVENTS_WRITTEN_TOTAL._value.get() == before_written + 1

    async with db_session_factory() as session:
        count = await session.scalar(select(func.count(RawEvent.id)))
    assert count == 1


async def test_same_event_id_different_event_type_both_stored(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    shared_id = uuid.uuid4()
    now = datetime.now(UTC).isoformat()

    async with db_session_factory() as session:
        a = await record_raw_event(
            session,
            event_type="mission.assigned",
            event_id=shared_id,
            payload={"id": str(shared_id), "assigned_at": now, "nearest_base": "base-delhi-01"},
            bus="kafka",
        )
    async with db_session_factory() as session:
        b = await record_raw_event(
            session,
            event_type="mission.completed",
            event_id=shared_id,
            payload={"id": str(shared_id), "completed_at": now, "nearest_base": "base-delhi-01"},
            bus="kafka",
        )

    assert a is True
    assert b is True
    async with db_session_factory() as session:
        count = await session.scalar(select(func.count(RawEvent.id)))
    assert count == 2
