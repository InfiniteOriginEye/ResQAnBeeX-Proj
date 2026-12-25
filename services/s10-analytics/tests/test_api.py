"""Tests for S10 analytics GET endpoints, manual rollup refresh, and DLQ admin."""

import json
import uuid
from datetime import UTC, datetime, timedelta

from app.aggregation.event_handler import record_consumer_dlq, record_raw_event
from app.aggregation.rollups import rebuild_rollups
from app.models import IncidentRollupHourly
from tests.conftest import TEST_API_KEY, ApiBundle


async def test_all_analytics_endpoints_on_empty_db(api_bundle: ApiBundle) -> None:
    c = api_bundle.client
    summary = await c.get("/api/v1/analytics/summary")
    assert summary.status_code == 200
    assert summary.json()["totals"] == {"incidents": 0, "missions": 0, "bases": 0}

    timeline = await c.get("/api/v1/analytics/incidents/timeline")
    assert timeline.status_code == 200
    assert timeline.json()["items"] == []
    assert timeline.json()["truncated"] is False

    missions = await c.get("/api/v1/analytics/missions/by-status")
    assert missions.status_code == 200
    assert missions.json() == {"items": [], "total": 0}

    triage = await c.get("/api/v1/analytics/triage/agreement")
    assert triage.status_code == 200
    assert triage.json() == {"items": [], "agreement_rate": 0.0, "total": 0}

    sla = await c.get("/api/v1/analytics/sla")
    assert sla.status_code == 200
    assert sla.json() == {"metrics": []}

    util = await c.get("/api/v1/analytics/bases/utilization")
    assert util.status_code == 200
    bases = util.json()["bases"]
    assert len(bases) == 2
    delhi = next(b for b in bases if b["base_id"] == "base-delhi-01")
    assert delhi["utilization_pct"]["drone:quadcopter"] == 50.0


async def test_analytics_endpoints_populated_with_filters(api_bundle: ApiBundle) -> None:
    now = datetime.now(UTC)
    recent = now - timedelta(hours=2)
    async with api_bundle.session_factory() as session:
        await record_raw_event(
            session,
            event_type="incidents.created",
            event_id=uuid.uuid4(),
            payload={"source": "112", "severity": "critical", "ingested_at": recent.isoformat()},
        )
        await record_raw_event(
            session,
            event_type="incidents.created",
            event_id=uuid.uuid4(),
            payload={"source": "iot", "severity": "low", "ingested_at": recent.isoformat()},
        )
        await record_raw_event(
            session,
            event_type="triage.completed",
            event_id=uuid.uuid4(),
            payload={
                "triage_method": "hybrid",
                "triage_level": "CRITICAL",
                "triaged_at": recent.isoformat(),
            },
        )
        await record_raw_event(
            session,
            event_type="triage.completed",
            event_id=uuid.uuid4(),
            payload={
                "triage_method": "rules",
                "triage_level": "LOW",
                "triaged_at": recent.isoformat(),
            },
        )
        await record_raw_event(
            session,
            event_type="mission.assigned",
            event_id=uuid.uuid4(),
            payload={
                "nearest_base": "base-delhi-01",
                "status": "assigned",
                "assigned_at": recent.isoformat(),
            },
        )
        await record_raw_event(
            session,
            event_type="mission.completed",
            event_id=uuid.uuid4(),
            payload={
                "nearest_base": "base-mumbai-01",
                "status": "completed",
                "completed_at": recent.isoformat(),
            },
        )

    await rebuild_rollups(api_bundle.session_factory, lookback_days=30, now=now)
    c = api_bundle.client

    s_json = (await c.get("/api/v1/analytics/summary")).json()
    assert s_json["totals"] == {"incidents": 2, "missions": 2, "bases": 2}
    assert s_json["last_24h"]["incidents"] == 2
    assert s_json["last_24h"]["missions_assigned"] == 1
    assert s_json["last_24h"]["missions_completed"] == 1

    tl = (await c.get("/api/v1/analytics/incidents/timeline?source=112&severity=critical")).json()
    assert tl["total"] == 1
    assert tl["items"][0]["source"] == "112"

    ms = (await c.get("/api/v1/analytics/missions/by-status?base_id=base-delhi-01")).json()
    assert ms["total"] == 1
    assert ms["items"][0]["status"] == "assigned"

    ta = (await c.get("/api/v1/analytics/triage/agreement")).json()
    assert ta["total"] == 2
    assert ta["agreement_rate"] == 0.5

    util = (await c.get("/api/v1/analytics/bases/utilization")).json()
    delhi = next(b for b in util["bases"] if b["base_id"] == "base-delhi-01")
    assert delhi["missions_24h"] == 1
    assert delhi["missions_7d"] == 1


async def test_timeline_500_row_cap_sets_truncated(api_bundle: ApiBundle) -> None:
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    async with api_bundle.session_factory() as session:
        for i in range(505):
            session.add(
                IncidentRollupHourly(
                    id=uuid.uuid4(),
                    hour_bucket=now - timedelta(hours=i),
                    source="112",
                    severity="medium",
                    incident_count=1,
                )
            )
        await session.commit()

    since = (now - timedelta(hours=600)).isoformat()
    until = (now + timedelta(hours=1)).isoformat()
    resp = await api_bundle.client.get(
        "/api/v1/analytics/incidents/timeline", params={"since": since, "until": until}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 500
    assert len(body["items"]) == 500
    assert body["truncated"] is True


async def test_bases_utilization_returns_503_when_s3_down(api_bundle: ApiBundle) -> None:
    api_bundle.s3_client.raise_on_fetch = True
    resp = await api_bundle.client.get("/api/v1/analytics/bases/utilization")
    assert resp.status_code == 503
    assert resp.json()["detail"] == "S3 unavailable"


async def test_rollup_refresh_requires_api_key(api_bundle: ApiBundle) -> None:
    no_key = await api_bundle.client.post("/api/v1/admin/rollup/refresh")
    assert no_key.status_code == 401

    bad_key = await api_bundle.client.post(
        "/api/v1/admin/rollup/refresh", headers={"X-API-Key": "wrong"}
    )
    assert bad_key.status_code == 401

    ok = await api_bundle.client.post(
        "/api/v1/admin/rollup/refresh", headers={"X-API-Key": TEST_API_KEY}
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["refreshed"] is True
    assert isinstance(body["rows_rebuilt"], int)


async def test_dlq_admin_list_inspect_replay_and_delete(api_bundle: ApiBundle) -> None:
    headers = {"X-API-Key": TEST_API_KEY}
    ev_id = uuid.uuid4()
    valid_raw = json.dumps(
        {
            "id": str(ev_id),
            "source": "112",
            "severity": "high",
            "ingested_at": datetime.now(UTC).isoformat(),
        }
    ).encode("utf-8")

    async with api_bundle.session_factory() as session:
        await record_consumer_dlq(
            session,
            bus="kafka",
            topic="incidents.created",
            raw_bytes=b"bad-json",
            error="invalid_json",
        )
        await record_consumer_dlq(
            session, bus="nats", topic="incidents.created", raw_bytes=valid_raw, error="transient"
        )

    assert (await api_bundle.client.get("/api/v1/admin/dlq")).status_code == 401

    listed = await api_bundle.client.get("/api/v1/admin/dlq", headers=headers)
    assert listed.status_code == 200
    items = listed.json()["items"]
    assert listed.json()["total"] == 2
    assert listed.json()["summary"] == {"outbox_count": 0, "consumer_count": 2}

    bad_entry = next(i for i in items if i["source_bus"] == "kafka")
    good_entry = next(i for i in items if i["source_bus"] == "nats")

    inspected = await api_bundle.client.get(f"/api/v1/admin/dlq/{bad_entry['id']}", headers=headers)
    assert inspected.status_code == 200
    assert inspected.json()["last_error"] == "invalid_json"

    fail_replay = await api_bundle.client.post(
        f"/api/v1/admin/dlq/{bad_entry['id']}/replay", headers=headers
    )
    assert fail_replay.status_code == 200
    assert fail_replay.json()["replayed"] is False
    assert fail_replay.json()["outcome"] == "failed"

    ok_replay = await api_bundle.client.post(
        f"/api/v1/admin/dlq/{good_entry['id']}/replay", headers=headers
    )
    assert ok_replay.status_code == 200
    assert ok_replay.json()["replayed"] is True
    assert ok_replay.json()["outcome"] == "reprocessed"

    deleted = await api_bundle.client.delete(
        f"/api/v1/admin/dlq/{bad_entry['id']}", headers=headers
    )
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True

    after = await api_bundle.client.get("/api/v1/admin/dlq", headers=headers)
    assert after.json()["total"] == 0
