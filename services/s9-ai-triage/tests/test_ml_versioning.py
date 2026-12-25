"""Tests for S9 ML model versioning pointer resolution and startup integration."""

import json
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.consumers.composite import CompositeConsumer
from app.db import Base
from app.main import create_app, load_ml_hook
from app.ml.null_classifier import NullClassifier
from app.ml.versioning import (
    list_available_versions,
    read_current_version,
    resolve_model_paths,
    set_current_version,
)
from app.publishers.composite import CompositePublisher
from tests.conftest import FakeConsumer, FakeKafkaPublisher, FakeNatsPublisher


def test_read_and_resolve_real_v10() -> None:
    assert read_current_version() == "v1.0"
    model_path, meta_path = resolve_model_paths()
    assert model_path.is_file() and meta_path.is_file()
    assert resolve_model_paths("v1.0") == (model_path, meta_path)


def test_read_current_version_missing_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        read_current_version(tmp_path / "missing.txt")


def test_resolve_unknown_version_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        resolve_model_paths("v9.9", versions_dir=tmp_path)


def test_list_available_versions_sorted_desc_and_empty(tmp_path: Path) -> None:
    assert list_available_versions(tmp_path) == []
    for ver in ("v1.0", "v1.1", "v2.0"):
        vdir = tmp_path / ver
        vdir.mkdir(parents=True)
        (vdir / "model_meta.json").write_text(json.dumps({"version": ver}), encoding="utf-8")
        (vdir / "model.joblib").write_bytes(b"fake")
    listed = list_available_versions(tmp_path)
    assert [v["version"] for v in listed] == ["v2.0", "v1.1", "v1.0"]
    assert all(v["has_model"] for v in listed)


def test_set_current_version_valid_and_missing(tmp_path: Path) -> None:
    vdir = tmp_path / "versions"
    (vdir / "v1.0").mkdir(parents=True)
    (vdir / "v1.0" / "model.joblib").write_bytes(b"x")
    vf = tmp_path / "current_version.txt"

    set_current_version("v1.0", versions_dir=vdir, version_file=vf)
    assert vf.read_text(encoding="utf-8").strip() == "v1.0"

    with pytest.raises(FileNotFoundError):
        set_current_version("v9.9", versions_dir=vdir, version_file=vf)


def test_startup_env_override_and_fallback(tmp_path: Path) -> None:
    s_override = Settings(
        S9_DATABASE_URL=f"sqlite+aiosqlite:///{(tmp_path / 'a.db').as_posix()}",
        S9_ML_ENABLED=True,
        S9_ML_MODEL_VERSION="v1.0",
    )
    hook = load_ml_hook(s_override)
    assert hook.model_loaded is True
    assert hook.model_version == "v1.0"

    s_missing = Settings(
        S9_DATABASE_URL=f"sqlite+aiosqlite:///{(tmp_path / 'b.db').as_posix()}",
        S9_ML_ENABLED=True,
        S9_ML_MODEL_VERSION="v99.0",
    )
    assert isinstance(load_ml_hook(s_missing), NullClassifier)


async def test_health_includes_version_and_count(tmp_path: Path, rules_path: Path) -> None:
    settings = Settings(
        S9_DATABASE_URL=f"sqlite+aiosqlite:///{(tmp_path / 'h.db').as_posix()}",
        S9_TRIAGE_RULES_PATH=str(rules_path),
        S9_EVENT_BUS_MODE="null",
        S9_OUTBOX_ENABLED=False,
        S9_ML_ENABLED=True,
        S9_ML_MODEL_VERSION="v1.0",
    )
    app = create_app(
        settings_override=settings,
        publisher_override=CompositePublisher([FakeNatsPublisher(), FakeKafkaPublisher()]),
        consumer_override=CompositeConsumer([FakeConsumer("kafka", "running")]),
        start_background_tasks=False,
    )
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            body = (await c.get("/health")).json()
    assert body["ml"]["model_version"] == "v1.0"
    assert body["ml"]["versions_available"] >= 1
