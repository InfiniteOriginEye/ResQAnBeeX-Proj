"""Idempotency tests across triage ingest, manual approve, and SLA sweep."""

import pytest
from sqlalchemy import func, select

from app.models import ReviewOutbox, ReviewRequest
from app.service import approve_review, process_triage_completed
from tests.conftest import make_triage


@pytest.mark.asyncio
async def test_duplicate_triage_and_double_approve_single_outbox(db_sf):
    t = make_triage(age_seconds=5)
    async with db_sf() as s:
        await process_triage_completed(t, s)
        await process_triage_completed(t, s)
        await approve_review(t.incident_id, s, actor_role="SEOC-MISSN")
        await approve_review(t.incident_id, s, actor_role="SDMA-COM")
        assert (await s.scalar(select(func.count(ReviewRequest.id)))) == 1
        assert (await s.scalar(select(func.count(ReviewOutbox.id)))) == 1
