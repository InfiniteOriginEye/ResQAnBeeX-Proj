"""Consumer tests for S2 triage.completed ingestion."""

import json

import pytest
from sqlalchemy import func, select

from app.consumers import handle_raw_triage_message
from app.models import ConsumerDlq, ReviewAction, ReviewOutbox, ReviewRequest
from app.service import process_triage_completed
from tests.conftest import make_triage


@pytest.mark.asyncio
async def test_valid_fresh_triage_creates_pending_no_outbox(db_sf):
    triage = make_triage(age_seconds=5)

    async def _on(t, bus):
        async with db_sf() as s:
            await process_triage_completed(t, s, bus=bus)

    ok = await handle_raw_triage_message(
        triage.model_dump_json().encode(),
        bus="kafka",
        topic="triage.completed",
        on_triage=_on,
        session_factory=db_sf,
    )
    assert ok is True
    async with db_sf() as s:
        row = await s.scalar(select(ReviewRequest))
        assert row is not None and row.status == "pending"
        assert (await s.scalar(select(func.count(ReviewAction.id)))) == 1
        assert (await s.scalar(select(func.count(ReviewOutbox.id)))) == 0


@pytest.mark.asyncio
async def test_malformed_json_routes_to_consumer_dlq(db_sf):
    async def _on(t, bus):
        raise AssertionError("should not run")

    ok = await handle_raw_triage_message(
        b"{not valid json",
        bus="kafka",
        topic="triage.completed",
        on_triage=_on,
        session_factory=db_sf,
    )
    assert ok is True
    async with db_sf() as s:
        assert (await s.scalar(select(func.count(ConsumerDlq.id)))) == 1


@pytest.mark.asyncio
async def test_duplicate_triage_skipped(db_sf):
    triage = make_triage(age_seconds=5)
    async with db_sf() as s:
        _, c1 = await process_triage_completed(triage, s, bus="kafka")
        _, c2 = await process_triage_completed(triage, s, bus="nats")
        assert c1 is True and c2 is False
        assert (await s.scalar(select(func.count(ReviewRequest.id)))) == 1


@pytest.mark.asyncio
async def test_historical_triage_auto_approved_with_outbox(db_sf):
    triage = make_triage(age_seconds=600)
    raw = json.dumps(triage.model_dump(mode="json")).encode()

    async def _on(t, bus):
        async with db_sf() as s:
            await process_triage_completed(t, s, bus=bus)

    await handle_raw_triage_message(
        raw, bus="kafka", topic="triage.completed", on_triage=_on, session_factory=db_sf
    )
    async with db_sf() as s:
        row = await s.scalar(select(ReviewRequest))
        assert row is not None
        assert row.status == "auto_approved"
        assert row.approved_by_role == "system_backfill"
        assert (await s.scalar(select(func.count(ReviewOutbox.id)))) == 1
