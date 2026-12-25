"""Tests for GET /api/v1/missions/{mission_id}/events (Phase 14)."""

import uuid
from datetime import UTC, datetime

from app.metrics import MISSION_EVENTS_QUERIED_TOTAL
from app.models import MissionEvent
from tests.conftest import make_stuck_mission

AUTH = {"X-API-Key": "dev-key-change-me"}


async def test_events_api_chronological_filters_pagination_and_summary(api_client):
    app = api_client._transport.app
    async with app.state.session_factory() as session:
        m = await make_stuck_mission(session, minutes_ago=60, reservations=1, unit_index_offset=0)
        session.add(
            MissionEvent(
                id=uuid.uuid4(),
                mission_id=m.id,
                event_type="assigned",
                actor="pipeline",
                event_data={"dispatch_decision_id": str(m.dispatch_decision_id)},
                created_at=m.assigned_at,
            )
        )
        await session.commit()

    # Drive lifecycle events through API
    assert (
        await api_client.post(f"/api/v1/missions/{m.id}/in-progress", headers=AUTH)
    ).status_code == 200
    assert (
        await api_client.post(f"/api/v1/missions/{m.id}/touch", headers=AUTH)
    ).status_code == 200
    assert (
        await api_client.post(f"/api/v1/missions/{m.id}/touch", headers=AUTH)
    ).status_code == 200
    assert (
        await api_client.post(
            f"/api/v1/missions/{m.id}/extend", json={"extra_minutes": 60}, headers=AUTH
        )
    ).status_code == 200
    assert (
        await api_client.post(
            f"/api/v1/missions/{m.id}/complete",
            json={"completion_reason": "done"},
            headers=AUTH,
        )
    ).status_code == 200

    before_q = MISSION_EVENTS_QUERIED_TOTAL._value.get()
    resp = await api_client.get(f"/api/v1/missions/{m.id}/events")
    assert resp.status_code == 200
    body = resp.json()
    assert body["mission_id"] == str(m.id)
    assert body["total"] == 6
    assert body["limit"] == 200
    assert body["offset"] == 0
    assert [i["event_type"] for i in body["items"]] == [
        "assigned",
        "in_progress",
        "touched",
        "touched",
        "extended",
        "completed",
    ]
    assert body["summary"]["event_count"] == 6
    assert body["summary"]["actors_seen"] == ["operator", "pipeline"]
    assert MISSION_EVENTS_QUERIED_TOTAL._value.get() == before_q + 1

    # Pagination
    p = (await api_client.get(f"/api/v1/missions/{m.id}/events?limit=2&offset=1")).json()
    assert p["total"] == 6 and len(p["items"]) == 2
    assert [i["event_type"] for i in p["items"]] == ["in_progress", "touched"]

    # event_type single + comma-separated
    t_only = (await api_client.get(f"/api/v1/missions/{m.id}/events?event_type=touched")).json()
    assert t_only["total"] == 2
    t_multi = (
        await api_client.get(f"/api/v1/missions/{m.id}/events?event_type=touched,extended")
    ).json()
    assert t_multi["total"] == 3

    # actor filter + combined intersection
    op_only = (await api_client.get(f"/api/v1/missions/{m.id}/events?actor=operator")).json()
    assert op_only["total"] == 5
    combo = (
        await api_client.get(
            f"/api/v1/missions/{m.id}/events?event_type=assigned,completed&actor=pipeline"
        )
    ).json()
    assert combo["total"] == 1 and combo["items"][0]["event_type"] == "assigned"
    a_multi = (
        await api_client.get(f"/api/v1/missions/{m.id}/events?actor=pipeline,sweeper")
    ).json()
    assert a_multi["total"] == 1


async def test_events_api_errors_empty_and_same_timestamp_tie_break(api_client):
    assert (await api_client.get(f"/api/v1/missions/{uuid.uuid4()}/events")).status_code == 404

    app = api_client._transport.app
    async with app.state.session_factory() as session:
        m = await make_stuck_mission(session, minutes_ago=5, reservations=0, unit_index_offset=10)

    assert (await api_client.get(f"/api/v1/missions/{m.id}/events?limit=501")).status_code == 422
    assert (await api_client.get(f"/api/v1/missions/{m.id}/events?offset=-1")).status_code == 422

    # Empty mission events defensively returns []
    empty = (await api_client.get(f"/api/v1/missions/{m.id}/events")).json()
    assert empty["total"] == 0 and empty["items"] == []

    # Same-timestamp events tie-break deterministically by id ASC
    same_ts = datetime.now(UTC)
    id_a = uuid.UUID("00000000-0000-0000-0000-000000000001")
    id_b = uuid.UUID("00000000-0000-0000-0000-000000000002")
    async with app.state.session_factory() as session:
        session.add_all(
            [
                MissionEvent(
                    id=id_b,
                    mission_id=m.id,
                    event_type="touched",
                    actor="operator",
                    event_data={"seq": 2},
                    created_at=same_ts,
                ),
                MissionEvent(
                    id=id_a,
                    mission_id=m.id,
                    event_type="touched",
                    actor="operator",
                    event_data={"seq": 1},
                    created_at=same_ts,
                ),
            ]
        )
        await session.commit()

    tied = (await api_client.get(f"/api/v1/missions/{m.id}/events")).json()
    assert [i["id"] for i in tied["items"]] == [str(id_a), str(id_b)]
