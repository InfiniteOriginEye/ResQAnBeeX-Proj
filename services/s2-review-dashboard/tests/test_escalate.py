"""Escalation tier validation tests matching Phase 28 confirmation matrix."""

import pytest
from auth_guard import RoleCode

from app.service import (
    InvalidEscalationTarget,
    InvalidTransition,
    approve_review,
    escalate_review,
    process_triage_completed,
)
from tests.conftest import make_triage


@pytest.mark.asyncio
async def test_seoc_duty_to_seoc_missn_valid_and_target_can_approve(db_sf):
    t = make_triage(age_seconds=5)
    async with db_sf() as s:
        await process_triage_completed(t, s)
        esc = await escalate_review(
            t.incident_id,
            s,
            actor_role=RoleCode.SEOC_DUTY,
            target_role_raw="SEOC-MISSN",
            reason="needs approval decision",
        )
        assert esc.status == "escalated"
        assert esc.escalation_target == "SEOC-MISSN"
        app_row = await approve_review(t.incident_id, s, actor_role="SEOC-MISSN", notes="approved")
        assert app_row.status == "approved"
        assert app_row.approved_by_role == "SEOC-MISSN"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("source", "target"),
    [
        (RoleCode.SEOC_MISSN, "SEOC-DUTY"),  # target lacks M3 F
        (RoleCode.SEOC_MISSN, "NDMA-MON"),  # target lacks M3 F
        (RoleCode.NDMA_APEX, "SDMA-COM"),  # target tier 2 < source tier 3
        (RoleCode.SEOC_DUTY, "SEOC-DUTY"),  # self
        (RoleCode.SEOC_DUTY, "NOT-A-ROLE"),  # invalid role
    ],
)
async def test_escalation_rejections(db_sf, source, target):
    t = make_triage(age_seconds=5)
    async with db_sf() as s:
        await process_triage_completed(t, s)
        with pytest.raises(InvalidEscalationTarget):
            await escalate_review(
                t.incident_id,
                s,
                actor_role=source,
                target_role_raw=target,
                reason="invalid escalation",
            )


@pytest.mark.asyncio
async def test_cannot_escalate_after_approve(db_sf):
    t = make_triage(age_seconds=5)
    async with db_sf() as s:
        await process_triage_completed(t, s)
        await approve_review(t.incident_id, s, actor_role="SEOC-MISSN")
        with pytest.raises(InvalidTransition):
            await escalate_review(
                t.incident_id,
                s,
                actor_role=RoleCode.SEOC_DUTY,
                target_role_raw="NDMA-APEX",
                reason="too late",
            )
