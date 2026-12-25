"""Service-layer enrichment test for S2."""

import pytest

from app.schemas import IncidentEnrichment
from app.service import process_triage_completed
from tests.conftest import FakeS1Client, make_triage


@pytest.mark.asyncio
async def test_process_triage_enriches_from_s1(db_sf):
    triage = make_triage(age_seconds=10)
    s1 = FakeS1Client(
        {
            str(triage.incident_id): IncidentEnrichment(
                id=triage.incident_id,
                title="Yamuna Bank Breach",
                description="Severe flooding near ghat",
                incident_type="flood",
                severity="high",
                metadata_json={"city": "delhi"},
            )
        }
    )
    async with db_sf() as s:
        row, created = await process_triage_completed(triage, s, s1_client=s1, bus="kafka")
        assert created is True
        assert row is not None
        assert row.incident_title == "Yamuna Bank Breach"
        assert row.incident_description == "Severe flooding near ghat"
        assert row.city == "delhi"
        assert row.severity == "high"
