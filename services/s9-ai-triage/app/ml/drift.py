"""Periodic ML prediction drift detection (distribution shift + confidence drop)."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.metrics import (
    ML_BASELINE_DISTRIBUTION,
    ML_CONFIDENCE_MEAN_24H,
    ML_CONFIDENCE_MEAN_BASELINE,
    ML_DRIFT_DETECTED,
    ML_PREDICTION_DISTRIBUTION,
)
from app.ml.versioning import resolve_model_paths
from app.models import TriageResult

logger = structlog.get_logger(__name__)

LEVELS = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
DEFAULT_BASELINE_CONFIDENCE = 0.75

_last_run_at: datetime | None = None
_last_run_result: str | None = None
_current_drift_detected: bool = False
_first_drift_detected_at: datetime | None = None
_current_distribution: dict[str, float] = {}
_current_confidence_mean: float | None = None
_baseline_distribution: dict[str, float] = {}
_baseline_confidence_mean: float | None = None


def reset_drift_state() -> None:
    global _last_run_at, _last_run_result, _current_drift_detected, _first_drift_detected_at
    global _current_distribution, _current_confidence_mean
    global _baseline_distribution, _baseline_confidence_mean
    _last_run_at = None
    _last_run_result = None
    _current_drift_detected = False
    _first_drift_detected_at = None
    _current_distribution = {}
    _current_confidence_mean = None
    _baseline_distribution = {}
    _baseline_confidence_mean = None


def set_drift_state_for_test(
    *,
    drifted: bool,
    first_drift_detected_at: datetime | None = None,
    last_run_at: datetime | None = None,
    last_run_result: str | None = None,
) -> None:
    global _current_drift_detected, _first_drift_detected_at, _last_run_at, _last_run_result
    _current_drift_detected = drifted
    _first_drift_detected_at = first_drift_detected_at
    if last_run_at is not None:
        _last_run_at = last_run_at
    if last_run_result is not None:
        _last_run_result = last_run_result


def normalize_label_distribution(meta: dict[str, Any]) -> dict[str, float]:
    """Extract and normalize label distribution to 0..1 fractions.

    Handles both top-level integer counts (`meta['label_distribution']`, Phase 15 format)
    and normalized dicts under `meta['metrics']['label_distribution']`.
    """
    raw = meta.get("label_distribution")
    if not isinstance(raw, dict) or not raw:
        metrics = meta.get("metrics") if isinstance(meta.get("metrics"), dict) else {}
        raw = metrics.get("label_distribution") if isinstance(metrics, dict) else {}
    if not isinstance(raw, dict) or not raw:
        return {}

    numeric = {str(k).upper(): float(v) for k, v in raw.items() if v is not None}
    total = sum(numeric.values())
    if total <= 0:
        return {}
    return {level: numeric.get(level, 0.0) / total for level in LEVELS}


def get_drift_health(
    settings: Settings, now: datetime | None = None
) -> tuple[dict[str, Any], bool]:
    """Return (drift_health_dict, is_degraded)."""
    ref = now or datetime.now(UTC)
    is_degraded = False
    if settings.ml_drift_enabled and _current_drift_detected and _first_drift_detected_at:
        elapsed = (ref - _first_drift_detected_at).total_seconds()
        if elapsed > 2 * settings.ml_drift_interval_seconds:
            is_degraded = True
    return (
        {
            "enabled": bool(settings.ml_drift_enabled),
            "last_checked_at": _last_run_at.isoformat() if _last_run_at else None,
            "last_check_result": _last_run_result,
            "drifted": bool(_current_drift_detected),
            "distribution": dict(_current_distribution),
            "confidence_mean": _current_confidence_mean,
            "baseline_distribution": dict(_baseline_distribution),
            "baseline_confidence_mean": _baseline_confidence_mean,
        },
        is_degraded,
    )


async def check_drift(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    meta_override: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Compare recent triage_results against training baseline and update metrics/state."""
    global _last_run_at, _last_run_result, _current_drift_detected, _first_drift_detected_at
    global _current_distribution, _current_confidence_mean
    global _baseline_distribution, _baseline_confidence_mean

    ref = now or datetime.now(UTC)
    _last_run_at = ref
    window_start = ref - timedelta(hours=settings.ml_drift_window_hours)

    try:
        async with session_factory() as session:
            rows = list(
                (
                    await session.scalars(
                        select(TriageResult).where(TriageResult.triaged_at >= window_start)
                    )
                ).all()
            )

        if len(rows) < settings.ml_drift_min_samples:
            _last_run_result = "ok"
            logger.debug("s9.ml.drift.skipped_insufficient_samples", count=len(rows))
            return {"drifted": False, "skipped": True, "reason": "insufficient_samples"}

        total = len(rows)
        dist = {
            level: sum(1 for r in rows if str(r.triage_level).upper() == level) / total
            for level in LEVELS
        }
        _current_distribution = dist

        # Only include rows with non-null ml_confidence and ml/hybrid method
        ml_rows = [
            r
            for r in rows
            if r.ml_confidence is not None and str(r.triage_method).lower() in ("ml", "hybrid")
        ]
        conf_mean = sum(float(r.ml_confidence) for r in ml_rows) / len(ml_rows) if ml_rows else None
        _current_confidence_mean = conf_mean

        if meta_override is not None:
            meta = meta_override
        else:
            version = settings.ml_model_version or None
            _, meta_path = resolve_model_paths(version)
            meta = json.loads(meta_path.read_text(encoding="utf-8"))

        baseline_dist = normalize_label_distribution(meta)
        metrics_dict = meta.get("metrics") if isinstance(meta.get("metrics"), dict) else {}
        raw_base_conf = metrics_dict.get("avg_confidence", DEFAULT_BASELINE_CONFIDENCE)
        baseline_conf = (
            float(raw_base_conf) if raw_base_conf is not None else DEFAULT_BASELINE_CONFIDENCE
        )
        _baseline_distribution = baseline_dist
        _baseline_confidence_mean = baseline_conf

        drift_reasons: list[str] = []
        for level in LEVELS:
            base_pct = baseline_dist.get(level, 0.0)
            curr_pct = dist[level]
            shift = abs(curr_pct - base_pct)
            if shift > settings.ml_drift_distribution_threshold + 1e-9:
                drift_reasons.append(
                    f"distribution_shift_{level}: {base_pct:.2f} -> {curr_pct:.2f}"
                )

        if conf_mean is not None and baseline_conf > 0:
            drop_pct = (baseline_conf - conf_mean) / baseline_conf * 100.0
            if drop_pct > settings.ml_drift_confidence_drop_pct + 1e-9:
                drift_reasons.append(
                    f"confidence_drop: {baseline_conf:.3f} -> {conf_mean:.3f} ({drop_pct:.1f}%)"
                )

        drifted = bool(drift_reasons)
        _current_drift_detected = drifted
        _last_run_result = "drift" if drifted else "ok"
        if drifted:
            if _first_drift_detected_at is None:
                _first_drift_detected_at = ref
        else:
            _first_drift_detected_at = None

        for level, pct in dist.items():
            ML_PREDICTION_DISTRIBUTION.labels(triage_level=level).set(pct)
        for level, pct in baseline_dist.items():
            ML_BASELINE_DISTRIBUTION.labels(triage_level=level).set(pct)
        if conf_mean is not None:
            ML_CONFIDENCE_MEAN_24H.set(conf_mean)
        ML_CONFIDENCE_MEAN_BASELINE.set(baseline_conf)
        ML_DRIFT_DETECTED.set(1 if drifted else 0)

        if drifted:
            logger.warning(
                "s9.ml.drift.detected",
                reasons=drift_reasons,
                sample_size=total,
                distribution=dist,
                confidence_mean=conf_mean,
            )
        else:
            logger.debug("s9.ml.drift.ok", sample_size=total)

        return {
            "drifted": drifted,
            "reasons": drift_reasons,
            "sample_size": total,
            "distribution": dist,
            "confidence_mean": conf_mean,
            "baseline_distribution": baseline_dist,
            "baseline_confidence_mean": baseline_conf,
            "checked_at": ref.isoformat(),
        }
    except Exception as exc:
        _last_run_result = "error"
        logger.error("s9.ml.drift.check_failed", error=str(exc))
        return {"drifted": False, "error": str(exc)}


async def drift_loop(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    stop_event: asyncio.Event | None = None,
    initial_delay_seconds: float = 30.0,
) -> None:
    if not settings.ml_drift_enabled:
        logger.info("s9.ml.drift.disabled")
        return
    try:
        if stop_event is not None:
            with_cancel = asyncio.wait_for(stop_event.wait(), timeout=initial_delay_seconds)
            try:
                await with_cancel
                return
            except TimeoutError:
                pass
        else:
            await asyncio.sleep(initial_delay_seconds)

        while stop_event is None or not stop_event.is_set():
            await check_drift(session_factory, settings)
            if stop_event is not None:
                try:
                    await asyncio.wait_for(
                        stop_event.wait(), timeout=settings.ml_drift_interval_seconds
                    )
                    return
                except TimeoutError:
                    pass
            else:
                await asyncio.sleep(settings.ml_drift_interval_seconds)
    except asyncio.CancelledError:
        raise
