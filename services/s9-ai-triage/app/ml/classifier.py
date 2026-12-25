"""Online serving wrapper around the trained scikit-learn triage classifier."""

import json
import time
from pathlib import Path
from typing import Any

import joblib
import pandas as pd
import structlog

from app.metrics import (
    ML_CONFIDENCE_HISTOGRAM,
    ML_FALLBACK_TOTAL,
    ML_INFERENCE_LATENCY_SECONDS,
    ML_PREDICTIONS_TOTAL,
)
from app.ml.features import KEYWORD_VOCABULARY, expand_keyword_columns, extract_features

logger = structlog.get_logger(__name__)


class RealClassifier:
    """Loads a joblib scikit-learn pipeline and predicts triage_level with confidence gating."""

    model_loaded: bool = True

    def __init__(
        self,
        model_path: str | Path,
        meta: dict[str, Any] | None = None,
        confidence_threshold: float = 0.6,
        pipeline: Any | None = None,
    ) -> None:
        self.model_path = Path(model_path)
        self.confidence_threshold = float(confidence_threshold)

        if pipeline is None:
            if not self.model_path.is_file():
                raise FileNotFoundError(f"ML model artifact not found: {self.model_path}")
            self.pipeline = joblib.load(self.model_path)
        else:
            self.pipeline = pipeline

        if meta is None:
            meta_path = self.model_path.with_name("model_meta.json")
            if meta_path.is_file():
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            else:
                meta = {}

        self.meta: dict[str, Any] = meta
        self.model_version: str = str(meta.get("version") or "unknown")
        metrics = meta.get("metrics") if isinstance(meta.get("metrics"), dict) else {}
        raw_acc = metrics.get("accuracy")
        self.model_accuracy: float | None = float(raw_acc) if raw_acc is not None else None
        raw_vocab = meta.get("keyword_vocabulary")
        self.keyword_vocabulary: list[str] = (
            list(raw_vocab)
            if isinstance(raw_vocab, list) and raw_vocab
            else list(KEYWORD_VOCABULARY)
        )

    async def classify(self, incident: dict[str, Any]) -> dict[str, Any] | None:
        """Return ML prediction dict when confidence >= threshold, else None."""
        start = time.perf_counter()
        try:
            feats = extract_features(incident, self.meta)
            df = pd.DataFrame([feats])
            x_row = expand_keyword_columns(df, self.keyword_vocabulary)
            probs = self.pipeline.predict_proba(x_row)[0]
            classes = [str(c).upper() for c in self.pipeline.classes_]
            best_idx = int(probs.argmax())
            max_prob = float(probs[best_idx])
            pred_label = classes[best_idx]
        except Exception as exc:
            elapsed = time.perf_counter() - start
            ML_INFERENCE_LATENCY_SECONDS.observe(elapsed)
            ML_FALLBACK_TOTAL.labels(reason="inference_error").inc()
            logger.warning(
                "s9.ml.inference_error",
                incident_id=str(incident.get("id", "")),
                error=str(exc),
            )
            return None

        elapsed = time.perf_counter() - start
        ML_INFERENCE_LATENCY_SECONDS.observe(elapsed)
        ML_CONFIDENCE_HISTOGRAM.observe(max_prob)

        if max_prob < self.confidence_threshold:
            ML_FALLBACK_TOTAL.labels(reason="low_confidence").inc()
            logger.debug(
                "s9.ml.low_confidence",
                incident_id=str(incident.get("id", "")),
                predicted_level=pred_label,
                confidence=round(max_prob, 4),
                threshold=self.confidence_threshold,
            )
            return None

        ML_PREDICTIONS_TOTAL.labels(triage_level=pred_label).inc()
        return {
            "triage_level": pred_label,
            "confidence": round(max_prob, 4),
            "probabilities": {
                cls: round(float(p), 4) for cls, p in zip(classes, probs, strict=True)
            },
            "model_version": self.model_version,
        }
