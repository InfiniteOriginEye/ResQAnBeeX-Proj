"""Shared JSON decode and DLQ routing for S4/S5 consumers."""

import json
from collections.abc import Awaitable, Callable
from typing import Any

import structlog

logger = structlog.get_logger(__name__)

# (event_type, payload, bus) -> Any
EventHandler = Callable[[str, dict[str, Any], str], Awaitable[Any]]
DlqSink = Callable[[str, str, bytes, str], Awaitable[None]]


def decode_event(raw_bytes: bytes) -> tuple[dict[str, Any] | None, str | None]:
    try:
        raw = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"invalid_json: {exc}"
    if not isinstance(raw, dict):
        return None, "payload_must_be_object"
    return raw, None


async def handle_raw_event(
    raw_bytes: bytes,
    *,
    event_type: str,
    bus: str,
    on_event: EventHandler,
    dlq_sink: DlqSink | None = None,
) -> bool:
    payload, err = decode_event(raw_bytes)
    if err is not None or payload is None:
        logger.warning("s45.consume.malformed", bus=bus, event_type=event_type, error=err)
        if dlq_sink is not None:
            try:
                await dlq_sink(bus, event_type, raw_bytes, err or "malformed")
            except Exception as exc:
                logger.error("s45.consume.dlq_sink_failed", bus=bus, error=str(exc))
        return True

    await on_event(event_type, payload, bus)
    return True
