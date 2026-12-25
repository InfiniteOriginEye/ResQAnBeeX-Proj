"""Reject transition tests for S2."""

import pytest
from sqlalchemy import func, select

from app.models import ReviewOutbox
from app.service import (
    InvalidTransition,
    approve_review,
    process_triage_completed,
    reject_review,
)
from tests.conftest import make_triage


@pytest.mark.asyncio
async def test_reject_pending_idempotent_no_outbox(db_sf):
    t = make_triage(age_seconds=5)
    async with db_sf() as s:
        await process_triage_completed(t, s)
        r1 = await reject_review(t.incident_id, s, actor_role="SEOC-MISSN", reason="false positive")
        r2 = await reject_review(t.incident_id, s, actor_role="SEOC-MISSN", reason="duplicate")
        assert r1.status == "rejected" and r2.status == "rejected"
        assert (await s.scalar(select(func.count(ReviewOutbox.id)))) == 0


@pytest.mark.asyncio
async def test_reject_validation_and_invalid_transition(api_bundle, role_headers):
    t = make_triage(age_seconds=5)
    async with api_bundle.sf() as s:
        await process_triage_completed(t, s)
    hdrs = role_headers("SEOC-MISSN")
    r_short = await api_bundle.client.post(
        f"/api/v1/review/{t.incident_id}/reject", json={"reason": "no"}, headers=hdrs
    )
    assert r_short.status_code == 422
    r_empty = await api_bundle.client.post(
        f"/api/v1/review/{t.incident_id}/reject", json={"reason": ""}, headers=hdrs
    )
    assert r_empty.status_code == 422

    async with api_bundle.sf() as s:
        await approve_review(t.incident_id, s, actor_role="SEOC-MISSN")
        with pytest.raises(InvalidTransition):
            await reject_review(t.incident_id, s, actor_role="SEOC-MISSN", reason="too late")
