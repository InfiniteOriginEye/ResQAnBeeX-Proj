"""Approve transition tests for S2."""

import uuid

import pytest
from auth_guard import RoleCode
from sqlalchemy import func, select

from app.models import ReviewOutbox
from app.service import (
    InvalidTransition,
    ReviewNotFound,
    approve_review,
    escalate_review,
    process_triage_completed,
    reject_review,
)
from tests.conftest import make_triage


@pytest.mark.asyncio
async def test_approve_pending_and_idempotent(db_sf):
    t = make_triage(age_seconds=5)
    async with db_sf() as s:
        await process_triage_completed(t, s)
        r1 = await approve_review(t.incident_id, s, actor_role="SEOC-MISSN", notes="go")
        r2 = await approve_review(t.incident_id, s, actor_role="SEOC-MISSN", notes="again")
        assert r1.status == "approved"
        assert r2.status == "approved"
        assert r1.approved_by_role == "SEOC-MISSN"
        assert (await s.scalar(select(func.count(ReviewOutbox.id)))) == 1


@pytest.mark.asyncio
async def test_approve_rejected_and_escalated_and_missing(db_sf):
    t1 = make_triage(age_seconds=5)
    t2 = make_triage(age_seconds=5)
    async with db_sf() as s:
        await process_triage_completed(t1, s)
        await reject_review(t1.incident_id, s, actor_role="SEOC-MISSN", reason="false alarm")
        with pytest.raises(InvalidTransition):
            await approve_review(t1.incident_id, s, actor_role="SEOC-MISSN")

        await process_triage_completed(t2, s)
        await escalate_review(
            t2.incident_id,
            s,
            actor_role=RoleCode.SEOC_DUTY,
            target_role_raw="NDMA-APEX",
            reason="national scale",
        )
        with pytest.raises(InvalidTransition):
            await approve_review(t2.incident_id, s, actor_role="SEOC-MISSN")

        with pytest.raises(ReviewNotFound):
            await approve_review(uuid.uuid4(), s, actor_role="SEOC-MISSN")
