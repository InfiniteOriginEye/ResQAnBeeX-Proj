"""Tests for S9 /api/v1/admin/ml/* endpoints."""

from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.consumers.composite import CompositeConsumer
from app.db import Base
from app.main import create_app
from app.ml.versioning import VERSION_FILE
from app.publishers.composite import CompositePublisher
from tests.conftest import FakeConsumer, FakeKafkaPublisher, FakeNatsPublisher


def _make_app(tmp_path: Path, rules_path: Path, api_key: str = "test-ml-key"):
    settings = Settings(
        S9_DATABASE_URL=f"sqlite+aiosqlite:///{(tmp_path / 'ml_api.db').as_posix()}",
        S9_TRIAGE_RULES_PATH=str(rules_path),
        S9_API_KEY=api_key,
        S9_EVENT_BUS_MODE="null",
        S9_OUTBOX_ENABLED=False,
    )
    return create_app(
        settings_override=settings,
        publisher_override=CompositePublisher([FakeNatsPublisher(), FakeKafkaPublisher()]),
        consumer_override=CompositeConsumer([FakeConsumer("kafka", "running")]),
        start_background_tasks=False,
    )


async def test_admin_ml_versions_and_switch(tmp_path: Path, rules_path: Path) -> None:
    orig_pointer = VERSION_FILE.read_text(encoding="utf-8")
    headers = {"X-API-Key": "test-ml-key"}
    app = _make_app(tmp_path, rules_path)
    try:
        async with app.router.lifespan_context(app):
            async with app.state.engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
                # Auth required
                assert (await c.get("/api/v1/admin/ml/versions")).status_code == 401
                assert (await c.post("/api/v1/admin/ml/switch?version=v1.0")).status_code == 401

                # List versions
                listed = await c.get("/api/v1/admin/ml/versions", headers=headers)
                assert listed.status_code == 200
                body = listed.json()
                assert body["current_version"] == "v1.0"
                assert any(v["version"] == "v1.0" and v["is_current"] for v in body["versions"])

                # Switch validation
                assert (await c.post("/api/v1/admin/ml/switch", headers=headers)).status_code == 422
                assert (
                    await c.post("/api/v1/admin/ml/switch?version=unknown", headers=headers)
                ).status_code == 404

                # Valid switch writes pointer and returns restart note
                sw = await c.post("/api/v1/admin/ml/switch?version=v1.0", headers=headers)
                assert sw.status_code == 200
                sw_body = sw.json()
                assert sw_body["switched"] is True
                assert sw_body["version"] == "v1.0"
                assert "Restart S9" in sw_body["note"]
                assert VERSION_FILE.read_text(encoding="utf-8").strip() == "v1.0"
    finally:
        VERSION_FILE.write_text(orig_pointer, encoding="utf-8")
