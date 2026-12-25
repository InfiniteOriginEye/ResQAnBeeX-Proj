"""Mission lifecycle transitions (assigned -> completed | aborted) with atomic release."""

import uuid
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.events import record_event
from app.fleet.registry import FleetRegistry
from app.fleet.reservation import get_reservation_lock
from app.fleet.state_builder import build_fleet_state_event
from app.fleet.unit_ids import synthesize_unit_id
from app.metrics import (
    ACTIVE_MISSIONS_GAUGE,
    ACTIVE_RESERVATIONS_GAUGE,
    FLEET_STATE_OUTBOX_ROWS_CREATED_TOTAL,
    MISSION_ABORTED_REASON_TOTAL,
    MISSION_ABORTED_TOTAL,
    MISSION_COMPLETED_REASON_TOTAL,
    MISSION_COMPLETED_TOTAL,
    MISSION_STARTED_EVENTS_PUBLISHED_TOTAL,
    MISSIONS_EXTENDED_TOTAL,
    MISSIONS_IN_PROGRESS_TOTAL,
    MISSIONS_TOUCHED_TOTAL,
    OUTBOX_PENDING_GAUGE,
    RESERVATION_RELEASED_TOTAL,
    TIMEOUT_OVERRIDE_MINUTES_TOTAL,
)
from app.models import DroneReservation, Mission, SwarmOutbox
from app.schemas import build_aborted_event, build_completed_event, build_started_event

logger = structlog.get_logger(__name__)


class MissionNotFound(Exception):
    """Raised when the requested mission_id does not exist."""


class InvalidTransition(Exception):
    """Raised when transitioning from a terminal/incompatible mission state."""

    def __init__(self, from_status: str, to_status: str) -> None:
        self.from_status = from_status
        self.to_status = to_status
        super().__init__(f"Invalid mission transition: {from_status} -> {to_status}")


class LifecycleConflict(Exception):
    """Raised on concurrent state modification conflict."""


async def _refresh_gauges(session: AsyncSession) -> None:
    active_missions = await session.scalar(
        select(func.count(Mission.id)).where(Mission.status == "assigned")
    )
    ACTIVE_MISSIONS_GAUGE.set(int(active_missions or 0))
    for utype in ("drone", "personnel", "equipment"):
        cnt = await session.scalar(
            select(func.count(DroneReservation.id)).where(
                DroneReservation.status == "reserved",
                DroneReservation.unit_type == utype,
            )
        )
        ACTIVE_RESERVATIONS_GAUGE.labels(unit_type=utype).set(int(cnt or 0))


async def _transition_mission(
    mission_id: uuid.UUID,
    session: AsyncSession,
    registry: FleetRegistry,
    *,
    target_status: str,
    reason: str,
    event_topic: str,
    fleet_state_topic: str = "fleet.state",
    actor: str = "operator",
) -> tuple[Mission, bool]:
    """Atomically transition an assigned mission to completed/aborted and release units.

    Returns (mission, transitioned_now). When idempotently repeating the same terminal state,
    transitioned_now is False and no new outbox rows are created.
    """
    now = datetime.now(UTC)
    update_values = (
        {
            "status": "completed",
            "completed_at": now,
            "completion_reason": reason,
        }
        if target_status == "completed"
        else {
            "status": "aborted",
            "aborted_at": now,
            "abort_reason": reason,
        }
    )

    # Read reservation lock keys first so snapshot building serializes with assignments
    # at the same base/subtype without deadlocking.
    pre_rows = list(
        (
            await session.scalars(
                select(DroneReservation).where(
                    DroneReservation.mission_id == mission_id,
                    DroneReservation.status == "reserved",
                )
            )
        ).all()
    )
    lock_keys = sorted({(r.base_id, r.unit_type, r.unit_subtype) for r in pre_rows})

    async with AsyncExitStack() as lock_stack:
        for key in lock_keys:
            await lock_stack.enter_async_context(get_reservation_lock(*key))

        result = await session.execute(
            update(Mission)
            .where(
                Mission.id == mission_id,
                Mission.status.in_(["assigned", "in_progress"]),
            )
            .values(**update_values)
            .returning(Mission)
        )
        mission = result.scalar_one_or_none()

        if mission is None:
            existing = await session.get(Mission, mission_id)
            if existing is None:
                raise MissionNotFound(f"Mission {mission_id} not found")
            if existing.status == target_status:
                return existing, False
            raise InvalidTransition(existing.status, target_status)

        # Fetch reserved rows inside lock before updating so released_units is exact.
        reserved_rows = list(
            (
                await session.scalars(
                    select(DroneReservation).where(
                        DroneReservation.mission_id == mission_id,
                        DroneReservation.status == "reserved",
                    )
                )
            ).all()
        )
        released_units = [
            {
                "unit_id": synthesize_unit_id(r.base_id, r.unit_type, r.unit_subtype, r.unit_index),
                "unit_type": r.unit_type,
                "unit_subtype": r.unit_subtype,
                "unit_index": r.unit_index,
            }
            for r in sorted(
                reserved_rows, key=lambda x: (x.unit_type, x.unit_subtype, x.unit_index)
            )
        ]

        await session.execute(
            update(DroneReservation)
            .where(
                DroneReservation.mission_id == mission_id,
                DroneReservation.status == "reserved",
            )
            .values(status="released", released_at=now)
        )
        # Flush release update so build_fleet_state_event() sees the decremented counts.
        await session.flush()

        base_id = mission.nearest_base or ""
        fleet_payload = await build_fleet_state_event(
            base_id=base_id,
            session=session,
            registry=registry,
            mission_id=mission.id,
            timestamp_override=now,
            reason=f"mission_{target_status}",
        )
        lifecycle_payload = (
            build_completed_event(mission, released_units)
            if target_status == "completed"
            else build_aborted_event(mission, released_units)
        )

        outbox_lifecycle = SwarmOutbox(
            id=uuid.uuid4(),
            mission_id=mission.id,
            incident_id=mission.incident_id,
            topic=event_topic,
            partition_key=str(mission.incident_id),
            payload=lifecycle_payload,
            attempts=0,
            created_at=now,
        )
        outbox_fleet = SwarmOutbox(
            id=uuid.uuid4(),
            mission_id=mission.id,
            incident_id=mission.incident_id,
            topic=fleet_state_topic,
            partition_key=base_id,
            payload=fleet_payload,
            attempts=0,
            created_at=now,
        )
        session.add_all([outbox_lifecycle, outbox_fleet])
        if target_status == "completed":
            await record_event(session, mission.id, "completed", actor, completion_reason=reason)
        else:
            await record_event(session, mission.id, "aborted", actor, abort_reason=reason)

        try:
            await session.commit()
        except IntegrityError as exc:
            await session.rollback()
            raise LifecycleConflict(f"Concurrent modification on mission {mission_id}") from exc

    await session.refresh(mission)
    if target_status == "completed":
        MISSION_COMPLETED_TOTAL.inc()
        MISSION_COMPLETED_REASON_TOTAL.labels(reason=reason).inc()
    else:
        MISSION_ABORTED_TOTAL.inc()
        MISSION_ABORTED_REASON_TOTAL.labels(reason=reason).inc()

    for r in reserved_rows:
        RESERVATION_RELEASED_TOTAL.labels(unit_type=r.unit_type, unit_subtype=r.unit_subtype).inc()

    OUTBOX_PENDING_GAUGE.inc(2)
    FLEET_STATE_OUTBOX_ROWS_CREATED_TOTAL.inc()
    await _refresh_gauges(session)
    logger.info(
        f"s3.mission.{target_status}",
        id=str(mission.id),
        incident_id=str(mission.incident_id),
        reason=reason,
        released_count=len(released_units),
    )
    return mission, True


async def complete_mission(
    mission_id: uuid.UUID,
    reason: str,
    session: AsyncSession,
    registry: FleetRegistry,
    *,
    completed_topic: str = "mission.completed",
    fleet_state_topic: str = "fleet.state",
    actor: str = "operator",
) -> Mission:
    mission, _ = await _transition_mission(
        mission_id=mission_id,
        session=session,
        registry=registry,
        target_status="completed",
        reason=reason,
        event_topic=completed_topic,
        fleet_state_topic=fleet_state_topic,
        actor=actor,
    )
    return mission


async def abort_mission(
    mission_id: uuid.UUID,
    reason: str,
    session: AsyncSession,
    registry: FleetRegistry,
    *,
    aborted_topic: str = "mission.aborted",
    fleet_state_topic: str = "fleet.state",
    actor: str = "operator",
) -> Mission:
    mission, _ = await _transition_mission(
        mission_id=mission_id,
        session=session,
        registry=registry,
        target_status="aborted",
        reason=reason,
        event_topic=aborted_topic,
        fleet_state_topic=fleet_state_topic,
        actor=actor,
    )
    return mission


async def start_in_progress(
    mission_id: uuid.UUID,
    session: AsyncSession,
    note: str | None = None,
    *,
    started_topic: str = "mission.started",
) -> Mission:
    """Atomically transition assigned -> in_progress (idempotent if already in_progress)."""
    _ = note  # Accepted for forward compatibility; not persisted on mission row in Phase 12+.
    now = datetime.now(UTC)
    result = await session.execute(
        update(Mission)
        .where(Mission.id == mission_id, Mission.status == "assigned")
        .values(status="in_progress", in_progress_at=now, last_touched_at=now)
        .returning(Mission)
    )
    mission = result.scalar_one_or_none()
    if mission is None:
        existing = await session.get(Mission, mission_id)
        if existing is None:
            raise MissionNotFound(f"Mission {mission_id} not found")
        if existing.status == "in_progress":
            return existing
        if existing.status in ("completed", "aborted", "rejected"):
            raise InvalidTransition(existing.status, "in_progress")
        raise LifecycleConflict(f"Mission {mission_id} state changed concurrently")

    outbox_started = SwarmOutbox(
        id=uuid.uuid4(),
        mission_id=mission.id,
        incident_id=mission.incident_id,
        topic=started_topic,
        partition_key=str(mission.incident_id),
        payload=build_started_event(mission),
        attempts=0,
        created_at=now,
    )
    session.add(outbox_started)
    await record_event(session, mission.id, "in_progress", "operator", note=note)
    await session.commit()
    await session.refresh(mission)
    OUTBOX_PENDING_GAUGE.inc()
    MISSION_STARTED_EVENTS_PUBLISHED_TOTAL.inc()
    MISSIONS_IN_PROGRESS_TOTAL.inc()
    logger.info("s3.mission.in_progress", id=str(mission.id), incident_id=str(mission.incident_id))
    return mission


async def touch_mission(
    mission_id: uuid.UUID,
    session: AsyncSession,
    note: str | None = None,
) -> Mission:
    """Reset timeout clock for an assigned or in_progress mission without changing status."""
    _ = note  # Accepted for forward compatibility; not persisted in Phase 12.
    now = datetime.now(UTC)
    result = await session.execute(
        update(Mission)
        .where(Mission.id == mission_id, Mission.status.in_(["assigned", "in_progress"]))
        .values(last_touched_at=now)
        .returning(Mission)
    )
    mission = result.scalar_one_or_none()
    if mission is None:
        existing = await session.get(Mission, mission_id)
        if existing is None:
            raise MissionNotFound(f"Mission {mission_id} not found")
        if existing.status in ("completed", "aborted", "rejected"):
            raise InvalidTransition(existing.status, "touch")
        raise LifecycleConflict(f"Mission {mission_id} state changed concurrently")

    await record_event(session, mission.id, "touched", "operator", note=note)
    await session.commit()
    await session.refresh(mission)
    MISSIONS_TOUCHED_TOTAL.inc()
    logger.info(
        "s3.mission.touched",
        id=str(mission.id),
        incident_id=str(mission.incident_id),
        status=mission.status,
    )
    return mission


async def extend_mission(
    mission_id: uuid.UUID,
    extra_minutes: int,
    reason: str | None,
    session: AsyncSession,
    *,
    max_extend_minutes: int = 1440,
    actor: str = "operator",
) -> Mission:
    """Set timeout_override_at = now + extra_minutes for assigned or in_progress missions."""
    if not isinstance(extra_minutes, int) or isinstance(extra_minutes, bool):
        raise ValueError("extra_minutes must be an integer")
    if extra_minutes < 1 or extra_minutes > max_extend_minutes:
        raise ValueError(f"extra_minutes must be between 1 and {max_extend_minutes}")

    now = datetime.now(UTC)
    new_override = now + timedelta(minutes=extra_minutes)
    result = await session.execute(
        update(Mission)
        .where(Mission.id == mission_id, Mission.status.in_(["assigned", "in_progress"]))
        .values(timeout_override_at=new_override)
        .returning(Mission)
    )
    mission = result.scalar_one_or_none()
    if mission is None:
        existing = await session.get(Mission, mission_id)
        if existing is None:
            raise MissionNotFound(f"Mission {mission_id} not found")
        if existing.status in ("completed", "aborted", "rejected"):
            raise InvalidTransition(existing.status, "extend")
        raise LifecycleConflict(f"Mission {mission_id} state changed concurrently")

    await record_event(
        session,
        mission.id,
        "extended",
        actor,
        extra_minutes=extra_minutes,
        reason=reason,
        new_override_at=new_override.isoformat(),
    )
    await session.commit()
    await session.refresh(mission)
    MISSIONS_EXTENDED_TOTAL.inc()
    TIMEOUT_OVERRIDE_MINUTES_TOTAL.observe(extra_minutes)
    logger.info(
        "s3.mission.extended",
        id=str(mission.id),
        extra_minutes=extra_minutes,
        new_override_at=new_override.isoformat(),
    )
    return mission
