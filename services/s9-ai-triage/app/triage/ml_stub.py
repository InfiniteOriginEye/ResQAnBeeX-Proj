"""Pluggable ML triage hook interface (Phase 15 keeps MLTriageHook for backward compat)."""

from app.ml.null_classifier import NullClassifier


class MLTriageHook(NullClassifier):
    """Backward-compatible null hook; Phase 15 injects RealClassifier via TriageEngine."""


__all__ = ["MLTriageHook"]
