"""Bus-agnostic Consumer protocol and flat DispatchReadyIn decode/DLQ/retry handling."""

import json
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

import structlog
from pydantic import ValidationError

from app.clients.s1_client import FetchFailed
from app.metrics import DISPATCH_MALFORMED_TOTAL, RESERVATION_RACE_RETRIES_TOTAL
from app.schemas import DispatchReadyIn

logger = structlog.get_logger(__name__)

DispatchHandler = Callable[[DispatchReadyIn, str], Awaitable[Any]]
DlqPublisher = Callable[[dict[str, Any]], Awaitable[None]]


class MalformedDispatchError(Exception):
    """Raised when a dispatch references an unresolvable incident or unknown base."""

    def __init__(self, reason: str, detail: str) -> None:
        self.reason = reason
        self.detail = detail
        super().__init__(f"{reason}: {detail}")


class ReservationRaceError(Exception):
    """Raised on cross-process IntegrityError against uq_reserved_unit."""


class Consumer(Protocol):
    name: str
    is_running: bool

    def status(self) -> str: ...

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def run(self, on_dispatch: DispatchHandler) -> None: ...


def decode_dispatch_message(raw_bytes: bytes) -> tuple[DispatchReadyIn | None, str | None]:
    try:
        raw = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"invalid_json: {exc}"

    if not isinstance(raw, dict):
        return None, "payload_must_be_object"

    try:
        model = DispatchReadyIn.model_validate(raw)
    except ValidationError as exc:
        return None, f"dispatch_schema_invalid: {exc.errors()}"

    return model, None


async def _send_dlq(
    dlq_publish: DlqPublisher | None,
    bus: str,
    raw_text: str,
    reason: str,
    detail: str,
) -> None:
    if dlq_publish is None:
        return
    try:
        await dlq_publish({"bus": bus, "raw": raw_text, "reason": reason, "error": detail})
    except Exception as dlq_exc:
        logger.error("s3.consume.dlq_publish_failed", bus=bus, error=str(dlq_exc))


async def handle_raw_dispatch_message(
    raw_bytes: bytes,
    bus: str,
    on_dispatch: DispatchHandler,
    dlq_publish: DlqPublisher | None = None,
    *,
    reservation_retries: int = 3,
) -> bool:
    """Decode and handle one raw `dispatch.ready` message with reservation race retries."""
    raw_text = raw_bytes.decode("utf-8", errors="replace")
    dispatch, err = decode_dispatch_message(raw_bytes)
    if err is not None or dispatch is None:
        DISPATCH_MALFORMED_TOTAL.labels(bus=bus).inc()
        logger.warning("s3.consume.malformed", bus=bus, reason="dispatch_schema_invalid", error=err)
        await _send_dlq(dlq_publish, bus, raw_text, "dispatch_schema_invalid", err or "invalid")
        return True

    attempts = max(1, reservation_retries)
    for attempt in range(1, attempts + 1):
        try:
            await on_dispatch(dispatch, bus)
            return True
        except ReservationRaceError as exc:
            RESERVATION_RACE_RETRIES_TOTAL.inc()
            if attempt >= attempts:
                DISPATCH_MALFORMED_TOTAL.labels(bus=bus).inc()
                logger.error(
                    "s3.consume.dlq",
                    bus=bus,
                    reason="reservation_race_persistent",
                    error=str(exc),
                )
                await _send_dlq(
                    dlq_publish,
                    bus,
                    raw_text,
                    "reservation_race_persistent",
                    str(exc),
                )
                return True
        except MalformedDispatchError as exc:
            DISPATCH_MALFORMED_TOTAL.labels(bus=bus).inc()
            logger.warning("s3.consume.dlq", bus=bus, reason=exc.reason, error=exc.detail)
            await _send_dlq(dlq_publish, bus, raw_text, exc.reason, exc.detail)
            return True
        except FetchFailed as exc:
            DISPATCH_MALFORMED_TOTAL.labels(bus=bus).inc()
            logger.warning("s3.consume.dlq", bus=bus, reason="s1_unreachable", error=str(exc))
            await _send_dlq(dlq_publish, bus, raw_text, "s1_unreachable", str(exc))
            return True

    return False
