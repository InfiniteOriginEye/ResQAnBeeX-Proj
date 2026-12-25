"""Tests for hybrid merge policy: agree, raise, lower-rejected, skipped, logs, metrics."""

import uuid
from pathlib import Path

from app.metrics import ML_RULES_AGREEMENT_TOTAL
from app.triage.engine import TriageEngine
from app.triage.rules import load_triage_rules


class _StaticHook:
    def __init__(self, payload: dict | None) -> None:
        self._payload = payload

    async def classify(self, _incident: dict) -> dict | None:
        return self._payload


def _val(result: str) -> float:
    return ML_RULES_AGREEMENT_TOTAL.labels(result=result)._value.get()


def _base_incident(incident_type: str = "medical_emergency", severity: str = "medium") -> dict:
    return {
        "id": str(uuid.uuid4()),
        "incident_type": incident_type,
        "severity": severity,
        "is_recent": False,
        "metadata_json": {},
    }


async def test_hybrid_merge_ml_agrees_uses_rules_method(rules_path: Path):
    rules = load_triage_rules(rules_path)
    before = _val("agree")
    engine = TriageEngine(rules, ml_hook=_StaticHook({"triage_level": "MEDIUM", "confidence": 0.9}))
    out = await engine.run(_base_incident("medical_emergency", "medium"))
    assert out["triage_level"] == "MEDIUM"
    assert out["triage_method"] == "rules"
    assert _val("agree") == before + 1


async def test_hybrid_merge_ml_raises_level_logs_and_uses_hybrid(rules_path: Path, monkeypatch):
    import app.triage.engine as engine_mod

    recorded: list[tuple[str, str, dict]] = []

    class _CaptureLogger:
        def info(self, event: str, **kwargs) -> None:
            recorded.append(("info", event, kwargs))

        def debug(self, event: str, **kwargs) -> None:
            recorded.append(("debug", event, kwargs))

    monkeypatch.setattr(engine_mod, "logger", _CaptureLogger())
    rules = load_triage_rules(rules_path)
    before = _val("ml_higher")
    engine = TriageEngine(
        rules, ml_hook=_StaticHook({"triage_level": "CRITICAL", "confidence": 0.88})
    )
    out = await engine.run(_base_incident("medical_emergency", "medium"))
    assert out["triage_level"] == "CRITICAL"
    assert out["triage_method"] == "hybrid"
    assert _val("ml_higher") == before + 1
    assert any(
        level == "info" and event == "s9.ml.raised_triage_level" for level, event, _ in recorded
    )


async def test_hybrid_merge_ml_lower_rejected_keeps_rules(rules_path: Path, monkeypatch):
    import app.triage.engine as engine_mod

    recorded: list[tuple[str, str, dict]] = []

    class _CaptureLogger:
        def info(self, event: str, **kwargs) -> None:
            recorded.append(("info", event, kwargs))

        def debug(self, event: str, **kwargs) -> None:
            recorded.append(("debug", event, kwargs))

    # Earlier tests call configure_logging() with cache_logger_on_first_use=True
    # and INFO filtering, so patch the module logger directly to inspect DEBUG output.
    monkeypatch.setattr(engine_mod, "logger", _CaptureLogger())

    rules = load_triage_rules(rules_path)
    before = _val("ml_lower")
    engine = TriageEngine(rules, ml_hook=_StaticHook({"triage_level": "LOW", "confidence": 0.92}))
    out = await engine.run(_base_incident("flood", "low"))
    assert out["triage_level"] == "HIGH"
    assert out["triage_method"] == "rules"
    assert _val("ml_lower") == before + 1
    assert any(level == "debug" and event == "s9.ml.lower_rejected" for level, event, _ in recorded)


async def test_hybrid_merge_ml_none_counts_skipped(rules_path: Path):
    rules = load_triage_rules(rules_path)
    before = _val("ml_skipped")
    engine = TriageEngine(rules, ml_hook=_StaticHook(None))
    out = await engine.run(_base_incident("flood", "low"))
    assert out["triage_level"] == "HIGH"
    assert out["triage_method"] == "rules"
    assert _val("ml_skipped") == before + 1
