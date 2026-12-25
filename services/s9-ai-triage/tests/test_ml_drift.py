"""Tests for S9 periodic ML drift detection."""

import uuid
from datetime import UTC, datetime
from pathlib import Path

from app.config import Settings
from app.db import Base, create_engine_and_sessionmaker
from app.metrics import ML_DRIFT_DETECTED
from app.ml.drift import check_drift, normalize_label_distribution, reset_drift_state
from app.models import TriageResult

BASELINE_META = {
    "label_distribution": {"LOW": 25, "MEDIUM": 25, "HIGH": 40, "CRITICAL": 10},
    "metrics": {"avg_confidence": 0.75},
}


async def _make_sf(tmp_path: Path):
    engine, sf = create_engine_and_sessionmaker(
        f"sqlite+aiosqlite:///{(tmp_path / 'd.db').as_posix()}"
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return engine, sf


async def _seed_rows(
    sf, levels: list[str], confs: list[float | None], methods: list[str] | None = None
):
    now = datetime.now(UTC)
    async with sf() as session:
        for i, level in enumerate(levels):
            method = methods[i] if methods else ("hybrid" if confs[i] is not None else "rules")
            session.add(
                TriageResult(
                    id=uuid.uuid4(),
                    incident_id=uuid.uuid4(),
                    triage_level=level,
                    response_tier="district",
                    priority_score=50,
                    estimated_response_minutes=30,
                    resource_requirements={"drones": 1, "personnel": 2, "equipment": []},
                    suggested_assets=[],
                    triage_method=method,
                    rule_matched="default",
                    ml_confidence=confs[i],
                    triaged_at=now,
                )
            )
        await session.commit()


def test_normalize_integer_label_distribution() -> None:
    norm = normalize_label_distribution(
        {"label_distribution": {"LOW": 25, "MEDIUM": 25, "HIGH": 40, "CRITICAL": 10}}
    )
    assert norm == {"LOW": 0.25, "MEDIUM": 0.25, "HIGH": 0.40, "CRITICAL": 0.10}


async def test_drift_skipped_when_insufficient_samples(tmp_path: Path) -> None:
    reset_drift_state()
    engine, sf = await _make_sf(tmp_path)
    try:
        await _seed_rows(sf, ["LOW"] * 5, [0.8] * 5)
        res = await check_drift(
            sf, Settings(S9_ML_DRIFT_MIN_SAMPLES=20), meta_override=BASELINE_META
        )
        assert res["skipped"] is True and res["drifted"] is False
    finally:
        await engine.dispose()


async def test_drift_ok_when_matches_baseline_and_exact_thresholds(tmp_path: Path) -> None:
    reset_drift_state()
    engine, sf = await _make_sf(tmp_path)
    try:
        # Exact match: LOW=25%, MEDIUM=25%, HIGH=40%, CRITICAL=10% (20 rows)
        levels = ["LOW"] * 5 + ["MEDIUM"] * 5 + ["HIGH"] * 8 + ["CRITICAL"] * 2
        await _seed_rows(sf, levels, [0.75] * 20)
        res = await check_drift(
            sf, Settings(S9_ML_DRIFT_MIN_SAMPLES=20), meta_override=BASELINE_META
        )
        assert res["drifted"] is False
        assert ML_DRIFT_DETECTED._value.get() == 0
    finally:
        await engine.dispose()


async def test_drift_exact_20pt_shift_and_15pct_drop_not_drifted(tmp_path: Path) -> None:
    reset_drift_state()
    engine, sf = await _make_sf(tmp_path)
    try:
        # Shift HIGH from 0.40 -> 0.20 (exact 0.20), LOW 0.25 -> 0.45 (exact 0.20)
        # Drop confidence from 0.75 -> 0.6375 (exact 15.0%)
        levels = ["LOW"] * 9 + ["MEDIUM"] * 5 + ["HIGH"] * 4 + ["CRITICAL"] * 2
        await _seed_rows(sf, levels, [0.6375] * 20)
        res = await check_drift(
            sf, Settings(S9_ML_DRIFT_MIN_SAMPLES=20), meta_override=BASELINE_META
        )
        assert res["drifted"] is False
    finally:
        await engine.dispose()


async def test_drift_detected_for_distribution_and_confidence(tmp_path: Path) -> None:
    reset_drift_state()
    engine, sf = await _make_sf(tmp_path)
    try:
        # Huge shift (all LOW) + confidence drop (0.75 -> 0.60 = 20% drop)
        # Include 2 defensive 'rules' rows with fake 0.01 confidence -> must be excluded
        levels = ["LOW"] * 20 + ["LOW"] * 2
        confs: list[float | None] = [0.60] * 18 + [None, None] + [0.01, 0.01]
        methods = ["hybrid"] * 18 + ["rules", "rules", "rules", "rules"]
        await _seed_rows(sf, levels, confs, methods=methods)
        res = await check_drift(
            sf, Settings(S9_ML_DRIFT_MIN_SAMPLES=20), meta_override=BASELINE_META
        )
        assert res["drifted"] is True
        assert ML_DRIFT_DETECTED._value.get() == 1
        assert any("distribution_shift_HIGH" in r for r in res["reasons"])
        assert any("confidence_drop" in r for r in res["reasons"])
        assert abs(res["confidence_mean"] - 0.60) < 1e-6
    finally:
        await engine.dispose()
