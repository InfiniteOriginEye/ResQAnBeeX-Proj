"""Outbox sweeper tests for flat `incidents.approved`, partition key, retry, and DLQ."""

import pytest
from sqlalchemy import func, select

from app.models import ReviewDlq, ReviewOutbox
from app.outbox import sweep_outbox_once
from app.publishers import CompositePublisher
from app.service import approve_review, process_triage_completed
from tests.conftest import FakePublisher, make_triage


@pytest.mark.asyncio
async def test_outbox_publishes_flat_payload_with_incident_partition_key(db_sf):
    pub = FakePublisher()
    t = make_triage(age_seconds=5)
    async with db_sf() as s:
        await process_triage_completed(t, s)
        await approve_review(t.incident_id, s, actor_role="SEOC-MISSN", notes="deploy")

    sent = await sweep_outbox_once(db_sf, CompositePublisher([pub]))
    assert sent == 1
    assert len(pub.events) == 1
    topic, pkey, payload = pub.events[0]
    assert topic == "incidents.approved"
    assert pkey == str(t.incident_id)
    assert payload["incident_id"] == str(t.incident_id)
    assert payload["triage_result_id"] == str(t.id)
    assert payload["approved_by_role"] == "SEOC-MISSN"
    assert payload["approval_method"] == "manual"
    assert payload["notes"] == "deploy"
    assert isinstance(payload["triage_snapshot"], dict)
    assert "event" not in payload  # flat, no wrapper


@pytest.mark.asyncio
async def test_outbox_retries_and_moves_to_dlq(db_sf):
    pub = FakePublisher(fail_times=5)
    t = make_triage(age_seconds=5)
    async with db_sf() as s:
        await process_triage_completed(t, s)
        await approve_review(t.incident_id, s, actor_role="SEOC-MISSN")

    comp = CompositePublisher([pub])
    await sweep_outbox_once(db_sf, comp, max_attempts=2)
    await sweep_outbox_once(db_sf, comp, max_attempts=2)
    async with db_sf() as s:
        assert (await s.scalar(select(func.count(ReviewOutbox.id)))) == 0
        assert (await s.scalar(select(func.count(ReviewDlq.id)))) == 1
