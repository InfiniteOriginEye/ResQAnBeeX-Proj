"""Bus-agnostic Consumer protocol and shared flat TriageIn decode/DLQ routing."""

import json
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

import structlog
from pydantic import ValidationError

from app.clients.s1_client import FetchFailed
from app.metrics import TRIAGE_MALFORMED_TOTAL
from app.schemas import TriageIn

logger = structlog.get_logger(__name__)

TriageHandler = Callable[[TriageIn, str], Awaitable[Any]]
DlqPublisher = Callable[[dict[str, Any]], Awaitable[None]]


class MalformedTriageError(Exception):
    """Raised when a triage message references an unresolvable incident (e.g. S1 404)."""

    def __init__(self, reason: str, detail: str) -> None:
        self.reason = reason
        self.detail = detail
        super().__init__(f"{reason}: {detail}")


class Consumer(Protocol):
    name: str
    is_running: bool

    def status(self) -> str: ...

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def run(self, on_triage: TriageHandler) -> None: ...


def decode_triage_message(
    raw_bytes: bytes,
    *,
    approval_required: bool = False,
) -> tuple[TriageIn | None, str | None]:
    """Decode `incidents.approved` (`triage_snapshot`) or flat `triage.completed` into TriageIn."""
    try:
        raw = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"invalid_json: {exc}"

    if not isinstance(raw, dict):
        return None, "payload_must_be_object"

    payload: Any = raw
    if approval_required:
        snap = raw.get("triage_snapshot")
        if not isinstance(snap, dict):
            return None, "approval_schema_invalid: missing triage_snapshot"
        payload = snap

    try:
        model = TriageIn.model_validate(payload)
    except ValidationError as exc:
        return None, f"triage_schema_invalid: {exc.errors()}"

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
        logger.error("s6.consume.dlq_publish_failed", bus=bus, error=str(dlq_exc))


async def handle_raw_triage_message(
    raw_bytes: bytes,
    bus: str,
    on_triage: TriageHandler,
    dlq_publish: DlqPublisher | None = None,
    *,
    approval_required: bool = False,
) -> bool:
    """Handle one raw `incidents.approved` (or legacy `triage.completed`) message.

    Returns True when offset/ack should commit (success or DLQ'd permanently).
    """
    raw_text = raw_bytes.decode("utf-8", errors="replace")
    triage, err = decode_triage_message(raw_bytes, approval_required=approval_required)
    if err is not None or triage is None:
        TRIAGE_MALFORMED_TOTAL.labels(bus=bus).inc()
        logger.warning("s6.consume.malformed", bus=bus, reason="triage_schema_invalid", error=err)
        await _send_dlq(dlq_publish, bus, raw_text, "triage_schema_invalid", err or "invalid")
        return True

    try:
        await on_triage(triage, bus)
        return True
    except MalformedTriageError as exc:
        TRIAGE_MALFORMED_TOTAL.labels(bus=bus).inc()
        logger.warning("s6.consume.dlq", bus=bus, reason=exc.reason, error=exc.detail)
        await _send_dlq(dlq_publish, bus, raw_text, exc.reason, exc.detail)
        return True
    except FetchFailed as exc:
        TRIAGE_MALFORMED_TOTAL.labels(bus=bus).inc()
        logger.warning("s6.consume.dlq", bus=bus, reason="s1_unreachable", error=str(exc))
        await _send_dlq(dlq_publish, bus, raw_text, "s1_unreachable", str(exc))
        return True
