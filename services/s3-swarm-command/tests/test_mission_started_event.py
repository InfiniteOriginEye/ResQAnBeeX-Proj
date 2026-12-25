"""Tests for mission.started outbox event publishing on assigned -> in_progress (Phase 14)."""

import uuid

import pytest
from sqlalchemy import select

from app.lifecycle import InvalidTransition, MissionNotFound, start_in_progress
from app.metrics import MISSION_STARTED_EVENTS_PUBLISHED_TOTAL
from app.models import MissionEvent, SwarmOutbox
from app.outbox import sweep_outbox_once
from app.publishers.composite import CompositePublisher
from tests.conftest import FakeKafkaPublisher, FakeNatsPublisher, make_stuck_mission


async def test_start_in_progress_creates_single_started_outbox_and_event(db_session_factory):
    _, factory = db_session_factory
    async with factory() as session:
        m = await make_stuck_mission(session, minutes_ago=5, reservations=2)

    before = MISSION_STARTED_EVENTS_PUBLISHED_TOTAL._value.get()
    async with factory() as session:
        started = await start_in_progress(m.id, session, note="launching")
    assert started.status == "in_progress"
    assert MISSION_STARTED_EVENTS_PUBLISHED_TOTAL._value.get() == before + 1

    # Idempotent repeat creates no second outbox row or mission_events row
    async with factory() as session:
        await start_in_progress(m.id, session)
    assert MISSION_STARTED_EVENTS_PUBLISHED_TOTAL._value.get() == before + 1

    async with factory() as session:
        out_rows = list(
            (await session.scalars(select(SwarmOutbox).where(SwarmOutbox.mission_id == m.id))).all()
        )
        ev_rows = list(
            (
                await session.scalars(select(MissionEvent).where(MissionEvent.mission_id == m.id))
            ).all()
        )

    assert len(out_rows) == 1
    assert len(ev_rows) == 1
    assert ev_rows[0].event_type == "in_progress"
    row = out_rows[0]
    assert row.topic == "mission.started"
    assert row.partition_key == str(m.incident_id)
    payload = row.payload
    assert set(payload.keys()) == {
        "id",
        "dispatch_decision_id",
        "incident_id",
        "triage_result_id",
        "status",
        "in_progress_at",
        "nearest_base",
        "waypoints",
        "assignments",
        "estimated_arrival_seconds",
    }
    assert payload["id"] == str(m.id)
    assert payload["incident_id"] == str(m.incident_id)
    assert payload["status"] == "in_progress"

    # Sweep outbox and verify Kafka partition key is incident_id
    kafka_pub = FakeKafkaPublisher()
    nats_pub = FakeNatsPublisher()
    await sweep_outbox_once(factory, CompositePublisher([nats_pub, kafka_pub]))
    assert kafka_pub.partition_keys == [("mission.started", str(m.incident_id))]


async def test_failed_start_in_progress_creates_no_outbox_or_event(db_session_factory):
    _, factory = db_session_factory
    async with factory() as session:
        done = await make_stuck_mission(session, minutes_ago=5, reservations=0, status="completed")

    async with factory() as session:
        with pytest.raises(InvalidTransition):
            await start_in_progress(done.id, session)
    async with factory() as session:
        with pytest.raises(MissionNotFound):
            await start_in_progress(uuid.uuid4(), session)

    async with factory() as session:
        out_rows = list((await session.scalars(select(SwarmOutbox))).all())
        ev_rows = list((await session.scalars(select(MissionEvent))).all())
    assert out_rows == []
    assert ev_rows == []
