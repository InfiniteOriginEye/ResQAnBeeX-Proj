"""SLA auto-approval and concurrent race tests for S2."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from app.models import ReviewAction, ReviewOutbox, ReviewRequest
from app.service import approve_review, auto_approve_expired_sla, process_triage_completed
from tests.conftest import make_triage


@pytest.mark.asyncio
async def test_sla_sweep_auto_approves_expired_only(db_sf):
    t_old = make_triage(age_seconds=5)
    t_old2 = make_triage(age_seconds=5)
    t_fresh = make_triage(age_seconds=5)
    async with db_sf() as s:
        await process_triage_completed(t_old, s, sla_seconds=120)
        await process_triage_completed(t_old2, s, sla_seconds=120)
        await process_triage_completed(t_fresh, s, sla_seconds=120)
        past = datetime.now(UTC) - timedelta(seconds=10)
        await s.execute(
            update(ReviewRequest)
            .where(ReviewRequest.incident_id.in_([t_old.incident_id, t_old2.incident_id]))
            .values(sla_deadline_at=past)
        )
        await s.commit()

        cnt = await auto_approve_expired_sla(s)
        assert cnt == 2

        r1 = await s.scalar(
            select(ReviewRequest).where(ReviewRequest.incident_id == t_old.incident_id)
        )
        r3 = await s.scalar(
            select(ReviewRequest).where(ReviewRequest.incident_id == t_fresh.incident_id)
        )
        assert r1 is not None and r1.status == "auto_approved"
        assert r1.approved_by_role == "system_sla"
        assert r3 is not None and r3.status == "pending"

        sla_actions = await s.scalar(
            select(func.count(ReviewAction.id)).where(ReviewAction.actor_role == "system_sla")
        )
        assert sla_actions == 2
        assert (await s.scalar(select(func.count(ReviewOutbox.id)))) == 2


@pytest.mark.asyncio
async def test_concurrent_sla_and_manual_approve_one_outbox(db_sf):
    t = make_triage(age_seconds=5)
    async with db_sf() as s:
        await process_triage_completed(t, s, sla_seconds=120)
        await s.execute(
            update(ReviewRequest)
            .where(ReviewRequest.incident_id == t.incident_id)
            .values(sla_deadline_at=datetime.now(UTC) - timedelta(seconds=5))
        )
        await s.commit()

    async def _do_sla():
        async with db_sf() as s:
            await auto_approve_expired_sla(s)

    async def _do_manual():
        async with db_sf() as s:
            await approve_review(t.incident_id, s, actor_role="SEOC-MISSN")

    await asyncio.gather(_do_sla(), _do_manual())
    async with db_sf() as s:
        assert (await s.scalar(select(func.count(ReviewOutbox.id)))) == 1
