"""Tests for S5 progress tracking, throttling, battery loss, and auto-complete."""

import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.command.dispatcher import create_dispatch_order
from app.command.progress import handle_drone_telemetry_event
from app.models import DispatchOrder, Drone
from tests.conftest import ApiBundle, FakePublisher, FakeS3Client


async def test_progress_tracks_flying_arrived_duplicate_lost_and_autocomplete(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    mission_id = uuid.uuid4()
    pub = FakePublisher()
    s3 = FakeS3Client(complete_result=True)
    drones = ["D-1", "D-2"]

    async with db_session_factory() as session:
        await create_dispatch_order(
            session, mission_id=mission_id, drone_ids=drones, base_id="base-delhi-01", publisher=pub
        )
    pub.events.clear()

    # 1. Flying telemetry within throttle window -> no extra progress event
    async with db_session_factory() as session:
        prog = await handle_drone_telemetry_event(
            {
                "drone_id": "D-1",
                "mission_id": str(mission_id),
                "status": "flying",
                "battery_pct": 85.0,
            },
            session,
            publisher=pub,
            s3_client=s3,
            throttle_seconds=10.0,
        )
        assert prog is not None and prog.drones_arrived == 0 and prog.pct_complete == 0.0
    assert pub.events == []

    # 2. Second flying telemetry inside 10s throttle window -> still throttled
    async with db_session_factory() as session:
        await handle_drone_telemetry_event(
            {
                "drone_id": "D-2",
                "mission_id": str(mission_id),
                "status": "flying",
                "battery_pct": 80.0,
            },
            session,
            publisher=pub,
            s3_client=s3,
            throttle_seconds=10.0,
        )
    assert pub.events == []

    # 3. Low battery (<10) twice for D-1 -> drones_lost incremented ONLY once
    for _ in range(2):
        async with db_session_factory() as session:
            prog = await handle_drone_telemetry_event(
                {
                    "drone_id": "D-1",
                    "mission_id": str(mission_id),
                    "status": "flying",
                    "battery_pct": 5.0,
                },
                session,
                publisher=pub,
                s3_client=s3,
                throttle_seconds=10.0,
            )
    assert prog is not None and prog.drones_lost == 1

    # 4. D-1 arrives twice -> drones_arrived == 1 (idempotent), pct == 50.0
    for _ in range(2):
        async with db_session_factory() as session:
            prog = await handle_drone_telemetry_event(
                {
                    "drone_id": "D-1",
                    "mission_id": str(mission_id),
                    "status": "arrived",
                    "battery_pct": 4.0,
                },
                session,
                publisher=pub,
                s3_client=s3,
                throttle_seconds=10.0,
            )
    assert prog is not None and prog.drones_arrived == 1 and prog.pct_complete == 50.0
    assert s3.complete_calls == []

    # 5. D-2 arrives -> all arrived -> auto-complete fires on S3 + final pct=100 published
    pub.events.clear()
    async with db_session_factory() as session:
        prog = await handle_drone_telemetry_event(
            {
                "drone_id": "D-2",
                "mission_id": str(mission_id),
                "status": "arrived",
                "battery_pct": 62.0,
            },
            session,
            publisher=pub,
            s3_client=s3,
            throttle_seconds=10.0,
        )
    assert prog is not None and prog.drones_arrived == 2 and prog.pct_complete == 100.0
    assert s3.complete_calls == [(str(mission_id), "drones_arrived")]
    assert len(pub.events) == 1
    assert pub.events[0][1]["pct_complete"] == 100.0

    async with db_session_factory() as session:
        order = await session.get(DispatchOrder, prog.dispatch_order_id)
    assert order is not None and order.status == "completed"


async def test_telemetry_with_null_mission_updates_last_seen_only(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    now = datetime.now(UTC)
    async with db_session_factory() as session:
        session.add(
            Drone(
                id="D-IDLE",
                model="quad",
                base_id="base-delhi-01",
                capabilities={},
                status="idle",
                registered_at=now,
            )
        )
        await session.commit()

    async with db_session_factory() as session:
        res = await handle_drone_telemetry_event(
            {"drone_id": "D-IDLE", "mission_id": None, "status": "idle", "battery_pct": 99.0},
            session,
        )
        drone = await session.get(Drone, "D-IDLE")
    assert res is None
    assert drone is not None and drone.last_seen_at is not None


async def test_get_progress_endpoint_200_and_404(api_bundle: ApiBundle) -> None:
    missing = await api_bundle.client.get(f"/api/v1/command/progress/{uuid.uuid4()}")
    assert missing.status_code == 404

    mission_id = uuid.uuid4()
    async with api_bundle.session_factory() as session:
        await create_dispatch_order(
            session, mission_id=mission_id, drone_ids=["D-A", "D-B"], base_id="base-delhi-01"
        )
    resp = await api_bundle.client.get(f"/api/v1/command/progress/{mission_id}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["drones_expected"] == 2
    assert body["drones_arrived"] == 0
    assert len(body["drone_states"]) == 2
    assert isinstance(body["drone_states"][0]["drone_id"], str)
