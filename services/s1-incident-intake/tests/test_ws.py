"""Tests for WebSocket /ws/incidents multi-client broadcast and dead-connection cleanup."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Base
from app.main import create_app
from app.publishers.composite import CompositePublisher
from app.rate_limit import limiter
from tests.conftest import TEST_API_KEY, FakeKafkaPublisher, FakeNatsPublisher


def _incident_body(event_id: str) -> dict:
    return {
        "source": "erss_112",
        "source_event_id": event_id,
        "channel": "112",
        "incident_type": "flood",
        "severity": "low",
        "title": "WS broadcast flood test",
        "description": "Verifying live WS push",
        "latitude": 11.528,
        "longitude": 76.1685,
        "occurred_at": (datetime.now(UTC) - timedelta(minutes=1)).isoformat(),
    }


def test_ws_two_clients_receive_exact_event_and_dead_client_dropped(
    tmp_path: Path, rules_path: Path
):
    db_file = tmp_path / "test_ws.db"
    settings = Settings(
        S1_DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        S1_API_KEY=TEST_API_KEY,
        S1_ENRICHMENT_RULES_PATH=str(rules_path),
        S1_OUTBOX_ENABLED=False,
    )
    limiter.reset()
    pub = CompositePublisher([FakeNatsPublisher(), FakeKafkaPublisher()])
    app = create_app(settings_override=settings, publisher_override=pub, start_sweeper=False)

    class DeadWebSocket:
        async def send_json(self, _data: dict) -> None:
            raise RuntimeError("socket closed mid-broadcast")

    with TestClient(app) as tc:

        async def _init_schema() -> None:
            async with app.state.engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)

        asyncio.run(_init_schema())

        with (
            tc.websocket_connect("/ws/incidents") as ws1,
            tc.websocket_connect("/ws/incidents") as ws2,
        ):
            # Inject a dead socket to ensure broadcast does not break healthy clients
            app.state.ws_manager._connections.append(DeadWebSocket())
            assert app.state.ws_manager.active_count == 3

            resp = tc.post(
                "/api/v1/incidents",
                json=_incident_body("WS-BOTH-1"),
                headers={"X-API-Key": TEST_API_KEY},
            )
            assert resp.status_code == 201
            expected_id = resp.json()["id"]

            msg1 = ws1.receive_json()
            msg2 = ws2.receive_json()
            assert msg1["event"] == "incident.ingested"
            assert msg2["event"] == "incident.ingested"
            assert msg1["data"]["id"] == expected_id
            assert msg2["data"]["id"] == expected_id
            # Dead socket cleaned up automatically
            assert app.state.ws_manager.active_count == 2

        assert app.state.ws_manager.active_count == 0
