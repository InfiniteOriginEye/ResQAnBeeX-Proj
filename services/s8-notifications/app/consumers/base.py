"""Shared decode and DLQ routing for S8 multi-topic mission.* consumers."""

import json
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import structlog

logger = structlog.get_logger(__name__)

# (event_type, event_id, payload, bus) -> int
EventHandler = Callable[[str, uuid.UUID, dict[str, Any], str], Awaitable[Any]]
DlqPublisher = Callable[[dict[str, Any]], Awaitable[None]]


def decode_mission_event(
    raw_bytes: bytes,
) -> tuple[uuid.UUID | None, dict[str, Any] | None, str | None]:
    """Decode flat mission.* JSON and validate presence of UUID 'id'."""
    try:
        raw = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, None, f"invalid_json: {exc}"
    if not isinstance(raw, dict):
        return None, None, "payload_must_be_object"
    raw_id = raw.get("id")
    if not raw_id:
        return None, None, "missing_required_field: id"
    try:
        event_id = uuid.UUID(str(raw_id))
    except ValueError as exc:
        return None, None, f"invalid_event_id: {exc}"
    return event_id, raw, None


async def handle_raw_mission_event(
    raw_bytes: bytes,
    *,
    event_type: str,
    bus: str,
    on_event: EventHandler,
    dlq_publish: DlqPublisher | None = None,
) -> bool:
    """Process one message; event_type MUST come from topic/subject, never payload.

    Returns True when offset/ack should commit (success or malformed routed to DLQ),
    False on transient handler error so broker redelivers.
    """
    event_id, payload, err = decode_mission_event(raw_bytes)
    if err is not None or event_id is None or payload is None:
        logger.warning("s8.consume.malformed", bus=bus, event_type=event_type, error=err)
        if dlq_publish is not None:
            try:
                await dlq_publish(
                    {
                        "bus": bus,
                        "event_type": event_type,
                        "raw": raw_bytes.decode("utf-8", errors="replace"),
                        "error": err,
                    }
                )
            except Exception as dlq_exc:
                logger.error("s8.consume.dlq_publish_failed", bus=bus, error=str(dlq_exc))
        return True

    await on_event(event_type, event_id, payload, bus)
    return True
