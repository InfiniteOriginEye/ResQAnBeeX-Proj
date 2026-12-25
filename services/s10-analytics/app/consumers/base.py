"""Shared decode and DLQ routing for S10 9-topic consumers."""

import json
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import structlog

logger = structlog.get_logger(__name__)

# (event_type, event_id, payload, bus) -> bool
EventHandler = Callable[[str, uuid.UUID, dict[str, Any], str], Awaitable[Any]]
DlqSink = Callable[[str, str, bytes, str], Awaitable[None]]


def decode_pipeline_event(
    raw_bytes: bytes,
) -> tuple[uuid.UUID | None, dict[str, Any] | None, str | None]:
    """Decode flat pipeline event JSON and validate presence of UUID 'id'."""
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


async def handle_raw_pipeline_event(
    raw_bytes: bytes,
    *,
    event_type: str,
    bus: str,
    on_event: EventHandler,
    dlq_sink: DlqSink | None = None,
) -> bool:
    """Process one message deriving event_type strictly from topic/subject name."""
    event_id, payload, err = decode_pipeline_event(raw_bytes)
    if err is not None or event_id is None or payload is None:
        logger.warning("s10.consume.malformed", bus=bus, event_type=event_type, error=err)
        if dlq_sink is not None:
            try:
                await dlq_sink(bus, event_type, raw_bytes, err or "malformed")
            except Exception as exc:
                logger.error("s10.consume.dlq_sink_failed", bus=bus, error=str(exc))
        return True

    await on_event(event_type, event_id, payload, bus)
    return True
