"""Null ML classifier returning None (used when ML is disabled or model fails to load)."""

from typing import Any


class NullClassifier:
    """No-op ML hook keeping TriageEngine strictly on deterministic rules."""

    model_loaded: bool = False
    model_version: str | None = None
    model_accuracy: float | None = None

    def __init__(self, confidence_threshold: float | None = None) -> None:
        self.confidence_threshold = confidence_threshold

    async def classify(self, incident: dict[str, Any]) -> dict[str, Any] | None:
        return None
