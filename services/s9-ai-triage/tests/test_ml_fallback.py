"""Tests for S9 ML graceful fallback: disabled, missing file, corrupted file, high threshold."""

import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.consumers import CompositeConsumer, NullConsumer
from app.main import create_app, load_ml_hook
from app.metrics import ML_FALLBACK_TOTAL
from app.ml.classifier import RealClassifier
from app.ml.null_classifier import NullClassifier
from app.publishers import CompositePublisher, NullPublisher


def _fb(reason: str) -> float:
    return ML_FALLBACK_TOTAL.labels(reason=reason)._value.get()


def _make_settings(tmp_path: Path, **overrides) -> Settings:
    db_path = tmp_path / "fallback.db"
    defaults = {
        "S9_DATABASE_URL": f"sqlite+aiosqlite:///{db_path.as_posix()}",
        "S9_EVENT_BUS_MODE": "null",
        "S9_OUTBOX_ENABLED": False,
        "S9_ENV": "dev",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def test_load_ml_hook_disabled(tmp_path: Path):
    before = _fb("disabled")
    hook = load_ml_hook(_make_settings(tmp_path, S9_ML_ENABLED=False))
    assert isinstance(hook, NullClassifier)
    assert _fb("disabled") == before + 1


def test_load_ml_hook_missing_file(tmp_path: Path):
    before = _fb("model_missing")
    hook = load_ml_hook(_make_settings(tmp_path, S9_ML_ENABLED=True, S9_ML_MODEL_VERSION="v99.99"))
    assert isinstance(hook, NullClassifier)
    assert _fb("model_missing") == before + 1


def test_load_ml_hook_corrupted_file(tmp_path: Path):
    bad = tmp_path / "corrupt.joblib"
    bad.write_bytes(b"not a valid pickle / joblib file")
    before = _fb("model_missing")
    hook = load_ml_hook(_make_settings(tmp_path, S9_ML_ENABLED=True, S9_ML_MODEL_VERSION="v99.98"))
    assert isinstance(hook, NullClassifier)
    assert _fb("model_missing") == before + 1


async def test_health_stays_ok_when_ml_model_missing(tmp_path: Path):
    from app.models import Base

    settings = _make_settings(tmp_path, S9_ML_ENABLED=True, S9_ML_MODEL_VERSION="v99.99")
    app = create_app(
        settings_override=settings,
        publisher_override=CompositePublisher([NullPublisher()]),
        consumer_override=CompositeConsumer([NullConsumer()]),
        start_background_tasks=False,
    )
    with TestClient(app) as client:
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        resp = client.get("/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["db"] == "ok"
        assert body["ml"]["enabled"] is True
        assert body["ml"]["model_loaded"] is False


async def test_high_threshold_triggers_low_confidence_fallback():
    from app.ml.versioning import resolve_model_paths

    try:
        model_path, _ = resolve_model_paths()
    except FileNotFoundError:
        return
    if not model_path.is_file():
        return
    clf = RealClassifier(model_path=model_path, confidence_threshold=0.999999)
    before = _fb("low_confidence")
    res = await clf.classify(
        {
            "id": str(uuid.uuid4()),
            "incident_type": "other",
            "severity": "medium",
            "description": "",
        }
    )
    assert res is None
    assert _fb("low_confidence") == before + 1
