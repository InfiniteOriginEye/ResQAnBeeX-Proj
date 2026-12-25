"""Backfill tests for historical triage.completed -> auto_approved (system_backfill)."""

import pytest
from sqlalchemy import select

from app.models import ReviewRequest
from app.service import process_triage_completed
from tests.conftest import make_triage


@pytest.mark.asyncio
async def test_historical_vs_fresh_backfill_classification(db_sf):
    t_hist = make_triage(age_seconds=900)
    t_fresh = make_triage(age_seconds=10)
    async with db_sf() as s:
        r_hist, c1 = await process_triage_completed(t_hist, s, historical_cutoff_seconds=300)
        r_fresh, c2 = await process_triage_completed(t_fresh, s, historical_cutoff_seconds=300)
        assert c1 is True and c2 is True
        assert r_hist is not None and r_hist.status == "auto_approved"
        assert r_hist.approved_by_role == "system_backfill"
        assert r_fresh is not None and r_fresh.status == "pending"


@pytest.mark.asyncio
async def test_backfill_admin_endpoint_scans_and_is_idempotent(api_bundle, role_headers):
    t1 = make_triage(age_seconds=600)
    t2 = make_triage(age_seconds=1200)
    api_bundle.s9.items = [t1.model_dump(mode="json"), t2.model_dump(mode="json")]

    r1 = await api_bundle.client.post(
        "/api/v1/admin/review/backfill", headers=role_headers("CDAC-ADMIN")
    )
    assert r1.status_code == 200
    assert r1.json() == {"scanned": 2, "inserted": 2, "skipped": 0}

    r2 = await api_bundle.client.post(
        "/api/v1/admin/review/backfill", headers=role_headers("CDAC-ADMIN")
    )
    assert r2.status_code == 200
    assert r2.json() == {"scanned": 2, "inserted": 0, "skipped": 2}

    async with api_bundle.sf() as s:
        rows = list((await s.scalars(select(ReviewRequest))).all())
        assert len(rows) == 2
        assert all(r.approved_by_role == "system_backfill" for r in rows)
