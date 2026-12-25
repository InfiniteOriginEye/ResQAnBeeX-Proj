"""Tests for RealClassifier prediction, confidence gating, error handling, and metrics."""

import uuid
from pathlib import Path

import numpy as np
import pytest

from app.metrics import (
    ML_CONFIDENCE_HISTOGRAM,
    ML_FALLBACK_TOTAL,
    ML_INFERENCE_LATENCY_SECONDS,
    ML_PREDICTIONS_TOTAL,
)
from app.ml.classifier import RealClassifier


class _FakePipeline:
    classes_ = np.array(["CRITICAL", "HIGH", "LOW", "MEDIUM"])

    def __init__(self, probs: list[float] | None = None, raise_exc: Exception | None = None):
        self._probs = np.array(probs if probs is not None else [0.85, 0.10, 0.02, 0.03])
        self._raise_exc = raise_exc

    def predict_proba(self, _x):
        if self._raise_exc is not None:
            raise self._raise_exc
        return np.array([self._probs])


def _counter_val(counter, **labels) -> float:
    return counter.labels(**labels)._value.get()


def _hist_count(hist) -> float:
    return hist._sum.get(), sum(b.get() for b in hist._buckets)


async def test_classifier_predicts_above_threshold_and_records_metrics():
    clf = RealClassifier(
        model_path=Path("unused.joblib"),
        meta={"version": "1.0", "metrics": {"accuracy": 0.91}},
        confidence_threshold=0.6,
        pipeline=_FakePipeline([0.85, 0.10, 0.02, 0.03]),
    )
    before_pred = _counter_val(ML_PREDICTIONS_TOTAL, triage_level="CRITICAL")
    _, before_lat = _hist_count(ML_INFERENCE_LATENCY_SECONDS)
    _, before_conf = _hist_count(ML_CONFIDENCE_HISTOGRAM)

    res = await clf.classify(
        {
            "id": str(uuid.uuid4()),
            "incident_type": "medical_emergency",
            "severity": "medium",
            "description": "night multiple casualty crowded",
            "latitude": 28.6,
            "longitude": 77.2,
        }
    )
    assert res is not None
    assert res["triage_level"] == "CRITICAL"
    assert res["confidence"] == pytest.approx(0.85, abs=1e-4)
    assert res["model_version"] == "1.0"
    assert _counter_val(ML_PREDICTIONS_TOTAL, triage_level="CRITICAL") == before_pred + 1
    assert _hist_count(ML_INFERENCE_LATENCY_SECONDS)[1] > before_lat
    assert _hist_count(ML_CONFIDENCE_HISTOGRAM)[1] > before_conf


async def test_classifier_below_threshold_returns_none_and_increments_fallback():
    clf = RealClassifier(
        model_path=Path("unused.joblib"),
        meta={"version": "1.0"},
        confidence_threshold=0.6,
        pipeline=_FakePipeline([0.35, 0.30, 0.20, 0.15]),
    )
    before_fb = _counter_val(ML_FALLBACK_TOTAL, reason="low_confidence")
    res = await clf.classify({"id": str(uuid.uuid4()), "incident_type": "other", "severity": "low"})
    assert res is None
    assert _counter_val(ML_FALLBACK_TOTAL, reason="low_confidence") == before_fb + 1


async def test_classifier_inference_exception_returns_none_and_records_metric():
    clf = RealClassifier(
        model_path=Path("unused.joblib"),
        meta={"version": "1.0"},
        confidence_threshold=0.6,
        pipeline=_FakePipeline(raise_exc=RuntimeError("boom")),
    )
    before_err = _counter_val(ML_FALLBACK_TOTAL, reason="inference_error")
    res = await clf.classify({"id": str(uuid.uuid4()), "incident_type": "flood", "severity": "low"})
    assert res is None
    assert _counter_val(ML_FALLBACK_TOTAL, reason="inference_error") == before_err + 1


def test_classifier_missing_file_raises_file_not_found(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        RealClassifier(model_path=tmp_path / "missing.joblib")
