"""Health degradation tests for S2 Review Dashboard."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.models import ReviewDlq, ReviewOutbox
from app.service import process_triage_completed
from app.sla import set_last_sla_sweep_at
from tests.conftest import make_triage


@pytest.mark.asyncio
async def test_health_ok_and_pending_queue_remains_ok(api_bundle):
    set_last_sla_sweep_at(datetime.now(UTC))
    t = make_triage(age_seconds=5)
    async with api_bundle.sf() as s:
        await process_triage_completed(t, s)
    body = (await api_bundle.client.get("/health")).json()
    assert body["status"] == "ok"
    assert body["pending_reviews"] == 1


@pytest.mark.asyncio
async def test_health_degraded_on_stale_sweeper_outbox_and_dlq(api_bundle):
    # Stale sweeper
    set_last_sla_sweep_at(datetime.now(UTC) - timedelta(seconds=60))
    assert (await api_bundle.client.get("/health")).json()["status"] == "degraded"

    # Reset sweeper; stale outbox
    set_last_sla_sweep_at(datetime.now(UTC))
    async with api_bundle.sf() as s:
        s.add(
            ReviewOutbox(
                id=uuid.uuid4(),
                review_request_id=uuid.uuid4(),
                incident_id=uuid.uuid4(),
                topic="incidents.approved",
                payload={"x": 1},
                attempts=0,
                created_at=datetime.now(UTC) - timedelta(seconds=120),
            )
        )
        await s.commit()
    assert (await api_bundle.client.get("/health")).json()["status"] == "degraded"

    # Recent DLQ
    async with api_bundle.sf() as s:
        s.add(
            ReviewDlq(
                id=uuid.uuid4(),
                review_request_id=uuid.uuid4(),
                incident_id=uuid.uuid4(),
                topic="incidents.approved",
                payload={"x": 1},
                attempts=10,
                last_error="boom",
                created_at=datetime.now(UTC),
                failed_at=datetime.now(UTC),
            )
        )
        await s.commit()
    body = (await api_bundle.client.get("/health")).json()
    assert body["status"] == "degraded"
    assert body["dlq_recent"] == 1
