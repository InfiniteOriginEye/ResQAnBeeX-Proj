"""Periodic static capacity drift detection comparing S3 bases.yaml vs S6 resource_inventory."""

import asyncio
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.s3_client import S3Client
from app.config import Settings
from app.metrics import (
    CONFIG_DRIFT_CHECKS_TOTAL,
    CONFIG_DRIFT_DETECTED_GAUGE,
    CONFIG_DRIFT_ITEMS_BY_TYPE_GAUGE,
    CONFIG_DRIFT_ITEMS_GAUGE,
)
from app.models import Resource
from app.schemas import ConfigDriftFirstDetected, ConfigDriftItem, ConfigDriftReport

logger = structlog.get_logger(__name__)

DRIFT_TYPES = ("missing_in_s3", "missing_in_s6", "quantity_mismatch")

_last_checked_at: datetime | None = None
_last_check_result: str | None = None
_current_drift_items: list[ConfigDriftItem] = []
_first_detected_at: dict[tuple[str, str, str], datetime] = {}


def reset_config_drift_state() -> None:
    """Reset module-level drift tracking state (used at startup and in unit tests)."""
    global _last_checked_at, _last_check_result, _current_drift_items, _first_detected_at
    _last_checked_at = None
    _last_check_result = None
    _current_drift_items = []
    _first_detected_at = {}


def set_config_drift_state_for_test(
    *,
    last_checked_at: datetime | None = None,
    last_check_result: str | None = None,
    items: list[ConfigDriftItem] | None = None,
    first_detected_at: dict[tuple[str, str, str], datetime] | None = None,
) -> None:
    global _last_checked_at, _last_check_result, _current_drift_items, _first_detected_at
    _last_checked_at = last_checked_at
    _last_check_result = last_check_result
    _current_drift_items = list(items or [])
    _first_detected_at = dict(first_detected_at or {})


def _oldest_age_seconds(now: datetime | None = None) -> int | None:
    if not _first_detected_at or not _current_drift_items:
        return None
    ref = now or datetime.now(UTC)
    oldest = min(_first_detected_at.values())
    oldest_utc = oldest.replace(tzinfo=UTC) if oldest.tzinfo is None else oldest.astimezone(UTC)
    return int(max(0.0, (ref - oldest_utc).total_seconds()))


def _build_report(now: datetime | None = None) -> ConfigDriftReport:
    entries = [
        ConfigDriftFirstDetected(
            base_id=k[0],
            unit_type=k[1],
            unit_subtype=k[2],
            detected_at=ts,
        )
        for k, ts in sorted(_first_detected_at.items())
    ]
    return ConfigDriftReport(
        drifted=bool(_current_drift_items),
        items=list(_current_drift_items),
        last_checked_at=_last_checked_at,
        last_check_result=_last_check_result,
        first_detected_at=entries,
        oldest_drift_age_seconds=_oldest_age_seconds(now),
    )


def get_current_drift_report(now: datetime | None = None) -> ConfigDriftReport:
    return _build_report(now)


def get_config_drift_health(settings: Settings, now: datetime | None = None) -> dict[str, Any]:
    ref = now or datetime.now(UTC)
    drifted = bool(_current_drift_items)
    age = _oldest_age_seconds(ref) if drifted else None
    grace_exceeded = (age > settings.config_drift_grace_seconds) if age is not None else None
    return {
        "enabled": settings.config_drift_enabled,
        "last_checked_at": _last_checked_at.isoformat() if _last_checked_at else None,
        "last_check_result": _last_check_result,
        "drifted": drifted,
        "item_count": len(_current_drift_items),
        "oldest_drift_age_seconds": age,
        "grace_period_exceeded": grace_exceeded,
    }


def compare_quantities(
    s3_quantities: dict[tuple[str, str, str], int],
    s6_quantities: dict[tuple[str, str, str], int],
) -> list[ConfigDriftItem]:
    items: list[ConfigDriftItem] = []
    for key in sorted(set(s3_quantities.keys()) | set(s6_quantities.keys())):
        base_id, unit_type, unit_subtype = key
        s3_qty = s3_quantities.get(key)
        s6_qty = s6_quantities.get(key)
        if s3_qty is None and s6_qty is not None:
            items.append(
                ConfigDriftItem(
                    base_id=base_id,
                    unit_type=unit_type,
                    unit_subtype=unit_subtype,
                    s3_quantity=None,
                    s6_quantity=s6_qty,
                    drift_type="missing_in_s3",
                )
            )
        elif s3_qty is not None and s6_qty is None:
            items.append(
                ConfigDriftItem(
                    base_id=base_id,
                    unit_type=unit_type,
                    unit_subtype=unit_subtype,
                    s3_quantity=s3_qty,
                    s6_quantity=None,
                    drift_type="missing_in_s6",
                )
            )
        elif s3_qty != s6_qty:
            items.append(
                ConfigDriftItem(
                    base_id=base_id,
                    unit_type=unit_type,
                    unit_subtype=unit_subtype,
                    s3_quantity=s3_qty,
                    s6_quantity=s6_qty,
                    drift_type="quantity_mismatch",
                )
            )
    return items


async def check_config_drift(
    s3_client: S3Client,
    session_factory: async_sessionmaker[AsyncSession],
    *,
    now: datetime | None = None,
) -> ConfigDriftReport:
    """Fetch S3 static config, compare to S6 resource_inventory, and update module state."""
    global _last_checked_at, _last_check_result, _current_drift_items, _first_detected_at

    check_time = now or datetime.now(UTC)
    _last_checked_at = check_time

    try:
        s3_config = await s3_client.fetch_config()
    except Exception as exc:
        logger.warning("s6.config_drift.fetch_failed", error=str(exc))
        _last_check_result = "fetch_error"
        CONFIG_DRIFT_CHECKS_TOTAL.labels(result="fetch_error").inc()
        # Preserve previous _current_drift_items and _first_detected_at on transient failure.
        return _build_report(check_time)

    async with session_factory() as session:
        inventory_rows = list((await session.scalars(select(Resource))).all())

    s6_quantities: dict[tuple[str, str, str], int] = {}
    for row in inventory_rows:
        key = (row.base_id, row.resource_type, row.resource_subtype)
        s6_quantities[key] = s6_quantities.get(key, 0) + int(row.quantity)

    s3_quantities: dict[tuple[str, str, str], int] = {}
    for base in s3_config.bases:
        for unit_type, subtypes in base.fleet.items():
            for subtype, qty in subtypes.items():
                s3_quantities[(base.base_id, unit_type, subtype)] = int(qty)

    drift_items = compare_quantities(s3_quantities, s6_quantities)
    current_keys = {(i.base_id, i.unit_type, i.unit_subtype) for i in drift_items}
    for key in current_keys:
        if key not in _first_detected_at:
            _first_detected_at[key] = check_time
    for key in list(_first_detected_at.keys()):
        if key not in current_keys:
            del _first_detected_at[key]

    _current_drift_items = drift_items
    _last_check_result = "drift" if drift_items else "ok"

    CONFIG_DRIFT_CHECKS_TOTAL.labels(result=_last_check_result).inc()
    CONFIG_DRIFT_DETECTED_GAUGE.set(1 if drift_items else 0)
    CONFIG_DRIFT_ITEMS_GAUGE.set(len(drift_items))
    for dtype in DRIFT_TYPES:
        cnt = sum(1 for item in drift_items if item.drift_type == dtype)
        CONFIG_DRIFT_ITEMS_BY_TYPE_GAUGE.labels(drift_type=dtype).set(cnt)

    if drift_items:
        logger.warning("s6.config_drift.detected", item_count=len(drift_items))
    else:
        logger.info("s6.config_drift.ok")

    return _build_report(check_time)


async def config_drift_loop(
    s3_client: S3Client,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    initial_delay_seconds: float = 5.0,
) -> None:
    if not settings.config_drift_enabled:
        logger.info("s6.config_drift.disabled")
        return

    await asyncio.sleep(initial_delay_seconds)
    while True:
        try:
            await check_config_drift(s3_client, session_factory)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("s6.config_drift.check_failed", error=str(exc))
        await asyncio.sleep(settings.config_drift_interval_seconds)
