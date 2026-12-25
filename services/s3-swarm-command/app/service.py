"""Core S3 orchestration: idempotency -> S1 fetch -> reserve -> plan -> atomic commit."""

import uuid
from contextlib import AsyncExitStack
from datetime import UTC, datetime

import structlog
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.s1_client import IncidentNotFound, S1Client
from app.consumers.base import MalformedDispatchError, ReservationRaceError
from app.events import record_event
from app.fleet.registry import FleetRegistry
from app.fleet.reservation import (
    FleetExhausted,
    get_reservation_lock,
    parse_allocations,
)
from app.fleet.spillover import allocate_with_spillover
from app.fleet.state_builder import build_fleet_state_event
from app.metrics import (
    ACTIVE_MISSIONS_GAUGE,
    ACTIVE_RESERVATIONS_GAUGE,
    DISPATCH_CONSUMED_TOTAL,
    DISPATCH_DUPLICATE_TOTAL,
    FLEET_STATE_OUTBOX_ROWS_CREATED_TOTAL,
    MISSION_CREATED_TOTAL,
    MISSION_REJECTED_REASON_TOTAL,
    MISSIONS_WITH_SPILLOVER_TOTAL,
    OUTBOX_PENDING_GAUGE,
    RESERVATION_CREATED_TOTAL,
    RESERVATIONS_SPILLOVER_TOTAL,
)
from app.models import DroneReservation, Mission, SwarmOutbox
from app.planner.planner import MissionPlanner
from app.schemas import DispatchReadyIn, build_assigned_event, build_rejected_event

logger = structlog.get_logger(__name__)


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


async def _create_rejected_mission(
    dispatch: DispatchReadyIn,
    session: AsyncSession,
    err: FleetExhausted,
    *,
    rejected_topic: str = "mission.rejected",
) -> Mission | None:
    now = datetime.now(UTC)
    mission = Mission(
        id=uuid.uuid4(),
        dispatch_decision_id=dispatch.id,
        incident_id=dispatch.incident_id,
        triage_result_id=dispatch.triage_result_id,
        status="rejected",
        outcome_reason="insufficient_fleet_capacity",
        rejected_at=now,
        created_at=now,
    )
    outbox = SwarmOutbox(
        id=uuid.uuid4(),
        mission_id=mission.id,
        incident_id=dispatch.incident_id,
        topic=rejected_topic,
        partition_key=str(dispatch.incident_id),
        payload=build_rejected_event(mission, err.detail),
        attempts=0,
        created_at=now,
    )
    session.add_all([mission, outbox])
    await record_event(
        session,
        mission.id,
        "rejected",
        "pipeline",
        dispatch_decision_id=str(dispatch.id),
        outcome_reason="insufficient_fleet_capacity",
    )
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        return None

    await session.refresh(mission)
    MISSION_CREATED_TOTAL.labels(status="rejected").inc()
    MISSION_REJECTED_REASON_TOTAL.labels(reason="insufficient_fleet_capacity").inc()
    OUTBOX_PENDING_GAUGE.inc()
    logger.warning(
        "s3.mission.rejected",
        id=str(mission.id),
        incident_id=str(mission.incident_id),
        dispatch_decision_id=str(dispatch.id),
        detail=err.detail,
    )
    return mission


async def process_dispatch_ready(
    dispatch: DispatchReadyIn,
    session: AsyncSession,
    *,
    s1_client: S1Client,
    registry: FleetRegistry,
    planner: MissionPlanner,
    primary_drone_subtype: str = "quadcopter",
    primary_personnel_subtype: str = "medic",
    spillover_enabled: bool = True,
    spillover_chains: dict[str, list[str]] | None = None,
    max_unit_index: int = 1000,
    assigned_topic: str = "mission.assigned",
    rejected_topic: str = "mission.rejected",
    fleet_state_topic: str = "fleet.state",
    bus: str = "unknown",
) -> Mission | None:
    DISPATCH_CONSUMED_TOTAL.labels(bus=bus).inc()

    existing = await session.scalar(
        select(Mission).where(Mission.dispatch_decision_id == dispatch.id)
    )
    if existing is not None:
        DISPATCH_DUPLICATE_TOTAL.labels(bus=bus).inc()
        logger.info("s3.consume.duplicate", bus=bus, dispatch_decision_id=str(dispatch.id))
        return existing

    try:
        incident = await s1_client.fetch_incident(dispatch.incident_id)
    except IncidentNotFound as exc:
        raise MalformedDispatchError("s1_incident_not_found", str(exc)) from exc

    base = registry.get(dispatch.nearest_base)
    if base is None:
        raise MalformedDispatchError("unknown_base", f"unknown base {dispatch.nearest_base}")

    allocations = parse_allocations(
        base.id,
        dispatch.recommended_assets,
        primary_drone_subtype=primary_drone_subtype,
        primary_personnel_subtype=primary_personnel_subtype,
        spillover_chains=spillover_chains if spillover_enabled else None,
    )

    mission_id = uuid.uuid4()
    reservations: list[DroneReservation] = []
    allocation_summary: list[dict[str, object]] = []
    spillover_counts: list[tuple[str, str, int]] = []
    used_spillover = False
    # Acquire per-subtype locks for every subtype in every active chain in deterministic
    # sorted order to prevent deadlocks and hold them across commit.
    lock_keys = sorted(
        {
            (a.base_id, a.unit_type, sub)
            for a in allocations
            for sub in (a.effective_chain if spillover_enabled else (a.effective_chain[0],))
        }
    )
    async with AsyncExitStack() as lock_stack:
        for key in lock_keys:
            await lock_stack.enter_async_context(get_reservation_lock(*key))
        try:
            for alloc in allocations:
                active_chain = (
                    alloc.effective_chain if spillover_enabled else (alloc.effective_chain[0],)
                )
                rows, summary = await allocate_with_spillover(
                    session=session,
                    registry=registry,
                    mission_id=mission_id,
                    base_id=alloc.base_id,
                    unit_type=alloc.unit_type,
                    required_count=alloc.count,
                    chain=active_chain,
                    max_unit_index=max_unit_index,
                    record_metrics=False,
                )
                reservations.extend(rows)
                allocation_summary.extend(summary)
                spill_units = sum(
                    item["count"] for item in summary if item["unit_subtype"] != active_chain[0]
                )
                if spill_units > 0:
                    used_spillover = True
                    spillover_counts.append((alloc.unit_type, active_chain[0], spill_units))
        except FleetExhausted as exc:
            await session.rollback()
            return await _create_rejected_mission(
                dispatch, session, exc, rejected_topic=rejected_topic
            )
        except IntegrityError as exc:
            await session.rollback()
            raise ReservationRaceError(str(exc)) from exc

        plan = planner.compute(dispatch, incident, base, reservations)
        now = datetime.now(UTC)
        mission = Mission(
            id=mission_id,
            dispatch_decision_id=dispatch.id,
            incident_id=dispatch.incident_id,
            triage_result_id=dispatch.triage_result_id,
            status="assigned",
            nearest_base=base.id,
            waypoints=plan["waypoints"],
            assignments=plan["assignments"],
            estimated_arrival_seconds=plan["estimated_arrival_seconds"],
            assigned_at=now,
            created_at=now,
        )
        # reserve_units() flushes new DroneReservation rows, so build_fleet_state_event()
        # sees the exact post-reservation snapshot within this same transaction.
        fleet_state_payload = await build_fleet_state_event(
            base_id=base.id,
            session=session,
            registry=registry,
            mission_id=mission.id,
            assigned_at=now,
            reason="mission_assigned",
        )
        outbox = SwarmOutbox(
            id=uuid.uuid4(),
            mission_id=mission.id,
            incident_id=dispatch.incident_id,
            topic=assigned_topic,
            partition_key=str(dispatch.incident_id),
            payload=build_assigned_event(mission),
            attempts=0,
            created_at=now,
        )
        fleet_outbox = SwarmOutbox(
            id=uuid.uuid4(),
            mission_id=mission.id,
            incident_id=dispatch.incident_id,
            topic=fleet_state_topic,
            partition_key=base.id,
            payload=fleet_state_payload,
            attempts=0,
            created_at=now,
        )
        session.add_all([mission, outbox, fleet_outbox])
        event_kwargs: dict[str, object] = {
            "dispatch_decision_id": str(dispatch.id),
            "nearest_base": base.id,
        }
        if used_spillover:
            event_kwargs["spillover"] = True
            event_kwargs["allocation_summary"] = allocation_summary
        await record_event(
            session,
            mission.id,
            "assigned",
            "pipeline",
            **event_kwargs,
        )
        try:
            await session.commit()
        except IntegrityError as exc:
            await session.rollback()
            err_text = str(exc).lower()
            if "uq_reserved_unit" in err_text or "drone_reservations" in err_text:
                raise ReservationRaceError(str(exc)) from exc
            DISPATCH_DUPLICATE_TOTAL.labels(bus=bus).inc()
            return None

    await session.refresh(mission)
    MISSION_CREATED_TOTAL.labels(status="assigned").inc()
    if used_spillover:
        MISSIONS_WITH_SPILLOVER_TOTAL.inc()
        for utype, primary, count in spillover_counts:
            RESERVATIONS_SPILLOVER_TOTAL.labels(
                unit_type=utype,
                primary_subtype=primary,
            ).inc(count)
    for res in reservations:
        RESERVATION_CREATED_TOTAL.labels(
            unit_type=res.unit_type, unit_subtype=res.unit_subtype
        ).inc()
    OUTBOX_PENDING_GAUGE.inc(2)
    FLEET_STATE_OUTBOX_ROWS_CREATED_TOTAL.inc()
    await _refresh_gauges(session)

    logger.info(
        "s3.mission.assigned",
        id=str(mission.id),
        incident_id=str(mission.incident_id),
        dispatch_decision_id=str(dispatch.id),
        nearest_base=base.id,
        units=len(reservations),
    )
    return mission


async def get_mission_by_id(session: AsyncSession, mission_id: uuid.UUID) -> Mission | None:
    return await session.scalar(select(Mission).where(Mission.id == mission_id))


async def get_mission_by_dispatch_id(
    session: AsyncSession, dispatch_decision_id: uuid.UUID
) -> Mission | None:
    return await session.scalar(
        select(Mission).where(Mission.dispatch_decision_id == dispatch_decision_id)
    )


async def list_missions(
    session: AsyncSession,
    *,
    status_filter: str | None = None,
    incident_id: uuid.UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Mission], int]:
    conditions = []
    if status_filter:
        conditions.append(Mission.status == status_filter.strip().lower())
    if incident_id is not None:
        conditions.append(Mission.incident_id == incident_id)

    count_stmt = select(func.count(Mission.id))
    items_stmt = select(Mission).order_by(Mission.created_at.desc()).offset(offset).limit(limit)
    if conditions:
        count_stmt = count_stmt.where(*conditions)
        items_stmt = items_stmt.where(*conditions)

    total = int((await session.scalar(count_stmt)) or 0)
    rows = list((await session.scalars(items_stmt)).all())
    return rows, total
