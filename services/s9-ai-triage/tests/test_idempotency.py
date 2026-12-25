"""Tests for idempotent triage persistence and concurrent race handling."""

import asyncio
import uuid
from pathlib import Path

from sqlalchemy import func, select

from app.metrics import INCIDENTS_DUPLICATE_TOTAL
from app.models import TriageOutbox, TriageResult
from app.service import process_incident
from app.triage.engine import TriageEngine
from app.triage.rules import load_triage_rules


async def test_duplicate_delivery_creates_single_result_and_outbox(
    db_session_factory, rules_path: Path
):
    _, factory = db_session_factory
    engine = TriageEngine(load_triage_rules(rules_path))
    inc_id = str(uuid.uuid4())
    incident = {
        "id": inc_id,
        "source": "manual",
        "incident_type": "flood",
        "severity": "low",
        "is_recent": True,
        "metadata_json": {},
    }

    before_dup = INCIDENTS_DUPLICATE_TOTAL.labels(bus="kafka")._value.get()

    async with factory() as s1:
        r1 = await process_incident(incident, s1, engine, bus="kafka")
    async with factory() as s2:
        r2 = await process_incident(incident, s2, engine, bus="kafka")

    assert r1 is not None and r2 is not None
    assert r1.id == r2.id
    assert INCIDENTS_DUPLICATE_TOTAL.labels(bus="kafka")._value.get() == before_dup + 1

    async with factory() as s3:
        res_count = await s3.scalar(select(func.count(TriageResult.id)))
        outbox_row = await s3.scalar(select(TriageOutbox))
        outbox_count = await s3.scalar(select(func.count(TriageOutbox.id)))

    assert res_count == 1
    assert outbox_count == 1
    # Verify outgoing outbox payload is FLAT (no {event, data} wrapper) and has both ids
    assert outbox_row is not None
    assert "event" not in outbox_row.payload
    assert outbox_row.payload["id"] == str(r1.id)
    assert outbox_row.payload["incident_id"] == inc_id


async def test_concurrent_race_creates_exactly_one_triage_result(
    db_session_factory, rules_path: Path
):
    _, factory = db_session_factory
    engine = TriageEngine(load_triage_rules(rules_path))
    inc_id = str(uuid.uuid4())
    incident = {
        "id": inc_id,
        "source": "manual",
        "incident_type": "earthquake",
        "severity": "high",
        "is_recent": True,
        "metadata_json": {},
    }

    async def _worker(bus_name: str):
        async with factory() as session:
            return await process_incident(incident, session, engine, bus=bus_name)

    await asyncio.gather(_worker("kafka"), _worker("nats"))

    async with factory() as session:
        res_count = await session.scalar(select(func.count(TriageResult.id)))
        outbox_count = await session.scalar(select(func.count(TriageOutbox.id)))

    assert res_count == 1
    assert outbox_count == 1
