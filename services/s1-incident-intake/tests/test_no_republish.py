"""Test guaranteeing duplicate POSTs never create a second outbox row or re-publish."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.models import IncidentOutbox
from app.outbox import sweep_outbox_once
from tests.conftest import TEST_API_KEY

AUTH_HEADERS = {"X-API-Key": TEST_API_KEY}


async def test_duplicate_post_keeps_publish_count_at_one_across_sweeps(
    s1_app_bundle, fake_nats, fake_kafka
):
    client = s1_app_bundle["client"]
    sf = s1_app_bundle["session_factory"]
    pub = s1_app_bundle["publisher"]

    payload = {
        "source": "sachet",
        "source_event_id": "NOREPUB-001",
        "channel": "sachet",
        "incident_type": "flood",
        "severity": "low",
        "title": "SACHET heavy rain alert",
        "description": "Duplicate check",
        "latitude": 11.528,
        "longitude": 76.1685,
        "occurred_at": (datetime.now(UTC) - timedelta(minutes=2)).isoformat(),
    }

    r1 = await client.post("/api/v1/incidents", json=payload, headers=AUTH_HEADERS)
    assert r1.status_code == 201
    await sweep_outbox_once(sf, pub)
    assert len(fake_nats.events) == 1
    assert len(fake_kafka.events) == 1

    r2 = await client.post("/api/v1/incidents", json=payload, headers=AUTH_HEADERS)
    assert r2.status_code == 409

    # Confirm no second outbox row was created
    async with sf() as session:
        assert (await session.scalar(select(func.count(IncidentOutbox.id)))) == 1

    # Sweep twice more — publish count stays 1
    await sweep_outbox_once(sf, pub)
    await sweep_outbox_once(sf, pub)
    assert len(fake_nats.events) == 1
    assert len(fake_kafka.events) == 1
