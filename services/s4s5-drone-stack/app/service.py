"""Service orchestration routing consumed bus events to S5 handlers + DLQ."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.command.dispatcher import handle_mission_started
from app.command.progress import handle_drone_telemetry_event
from app.metrics import EVENTS_CONSUMED_TOTAL
from app.models import ConsumerDlq


async def record_consumer_dlq(
    session: AsyncSession,
    *,
    bus: str,
    topic: str,
    raw_bytes: bytes,
    error: str,
) -> None:
    now = datetime.now(UTC)
    session.add(
        ConsumerDlq(
            id=uuid.uuid4(),
            source_bus=bus,
            source_topic=topic,
            raw_message=raw_bytes.decode("utf-8", errors="replace"),
            last_error=error,
            attempts=1,
            created_at=now,
            failed_at=now,
        )
    )
    await session.commit()


async def process_bus_event(
    event_type: str,
    payload: dict[str, Any],
    session: AsyncSession,
    *,
    bus: str = "unknown",
    publisher: Any | None = None,
    s3_client: Any | None = None,
    progress_topic: str = "mission.progress",
    auto_complete_on_arrival: bool = True,
    throttle_seconds: float = 10.0,
) -> None:
    EVENTS_CONSUMED_TOTAL.labels(bus=bus, event_type=event_type).inc()
    if event_type == "mission.started":
        await handle_mission_started(
            payload,
            session,
            publisher=publisher,
            progress_topic=progress_topic,
        )
    elif event_type == "drone.telemetry":
        await handle_drone_telemetry_event(
            payload,
            session,
            publisher=publisher,
            s3_client=s3_client,
            progress_topic=progress_topic,
            auto_complete_on_arrival=auto_complete_on_arrival,
            throttle_seconds=throttle_seconds,
        )
