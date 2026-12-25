"""Bus-agnostic Consumer protocol and shared decode/DLQ handling."""

import json
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

import structlog
from pydantic import ValidationError

from app.metrics import INCIDENTS_MALFORMED_TOTAL
from app.schemas import IncidentIn

logger = structlog.get_logger(__name__)

IncidentHandler = Callable[[dict[str, Any], str], Awaitable[Any]]
DlqPublisher = Callable[[dict[str, Any]], Awaitable[None]]


class Consumer(Protocol):
    name: str
    is_running: bool

    def status(self) -> str: ...

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def run(self, on_incident: IncidentHandler) -> None: ...


def decode_incident_message(raw_bytes: bytes, bus: str) -> tuple[dict[str, Any] | None, str | None]:
    """Decode raw bus bytes into a validated IncidentIn dict.

    Matches S1's flat bus contract directly and defensively unwraps
    `{"event": ..., "data": {...}}` wrappers if encountered.
    """
    try:
        raw = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"invalid_json: {exc}"

    if not isinstance(raw, dict):
        return None, "payload_must_be_object"

    if "event" in raw and isinstance(raw.get("data"), dict):
        logger.debug("s9.consume.unwrapped", bus=bus, envelope_event=raw.get("event"))
        candidate = raw["data"]
    else:
        candidate = raw

    try:
        model = IncidentIn.model_validate(candidate)
    except ValidationError as exc:
        return None, f"validation_error: {exc.errors()}"

    return model.model_dump(mode="python"), None


async def handle_raw_message(
    raw_bytes: bytes,
    bus: str,
    on_incident: IncidentHandler,
    dlq_publish: DlqPublisher | None = None,
) -> bool:
    """Process one raw bus message.

    Returns True when the broker offset/ack should be committed (success OR malformed routed
    to DLQ), False when a transient processing error occurred and the message should retry.
    """
    incident, err = decode_incident_message(raw_bytes, bus=bus)
    if err is not None or incident is None:
        raw_text = raw_bytes.decode("utf-8", errors="replace")
        INCIDENTS_MALFORMED_TOTAL.labels(bus=bus).inc()
        logger.warning("s9.consume.malformed", bus=bus, error=err)
        if dlq_publish is not None:
            try:
                await dlq_publish({"bus": bus, "raw": raw_text, "error": err})
            except Exception as dlq_exc:
                logger.error("s9.consume.dlq_publish_failed", bus=bus, error=str(dlq_exc))
        return True

    await on_incident(incident, bus)
    return True
