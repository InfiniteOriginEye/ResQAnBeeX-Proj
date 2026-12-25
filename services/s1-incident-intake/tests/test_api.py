"""API tests for S1 REST endpoints, idempotency, auth, body limit, and health."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.db import Base
from app.main import create_app
from app.outbox import sweep_outbox_once
from app.publishers.composite import CompositePublisher
from app.rate_limit import limiter
from tests.conftest import TEST_API_KEY, FakeKafkaPublisher, FakeNatsPublisher

AUTH_HEADERS = {"X-API-Key": TEST_API_KEY}


def _sample_incident(**overrides):
    base = {
        "source": "erss_112",
        "source_event_id": "ERSS-2026-0001",
        "channel": "112",
        "incident_type": "flood",
        "severity": "low",
        "title": "Flash flood near Chooralmala bridge",
        "description": "Water rising rapidly above danger mark",
        "latitude": 11.528,
        "longitude": 76.1685,
        "occurred_at": (datetime.now(UTC) - timedelta(minutes=5)).isoformat(),
        "metadata_json": {"caller_district": "Wayanad"},
    }
    base.update(overrides)
    return base


async def test_post_incident_creates_and_enriches_flood(s1_app_bundle, fake_nats, fake_kafka):
    client = s1_app_bundle["client"]
    resp = await client.post("/api/v1/incidents", json=_sample_incident(), headers=AUTH_HEADERS)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["id"]
    assert body["severity"] == "high"
    assert body["original_severity"] == "low"
    assert len(body["geohash"]) == 7
    assert body["is_recent"] is True

    # Outbox sweeper publishes to both enabled buses
    await sweep_outbox_once(
        s1_app_bundle["session_factory"],
        s1_app_bundle["publisher"],
    )
    assert len(fake_nats.events) == 1
    assert len(fake_kafka.events) == 1


async def test_duplicate_incident_returns_409_without_republish(
    s1_app_bundle, fake_nats, fake_kafka
):
    client = s1_app_bundle["client"]
    payload = _sample_incident(source_event_id="DUP-001")

    first = await client.post("/api/v1/incidents", json=payload, headers=AUTH_HEADERS)
    assert first.status_code == 201

    second = await client.post("/api/v1/incidents", json=payload, headers=AUTH_HEADERS)
    assert second.status_code == 409

    await sweep_outbox_once(
        s1_app_bundle["session_factory"],
        s1_app_bundle["publisher"],
    )
    assert len(fake_nats.events) == 1
    assert len(fake_kafka.events) == 1


async def test_future_occurred_at_returns_422(s1_app_bundle, fake_kafka):
    client = s1_app_bundle["client"]
    payload = _sample_incident(
        source_event_id="FUT-001",
        occurred_at=(datetime.now(UTC) + timedelta(hours=2)).isoformat(),
    )
    resp = await client.post("/api/v1/incidents", json=payload, headers=AUTH_HEADERS)
    assert resp.status_code == 422
    await sweep_outbox_once(s1_app_bundle["session_factory"], s1_app_bundle["publisher"])
    assert len(fake_kafka.events) == 0


async def test_lat_lon_out_of_bounds_returns_422(client_and_publisher):
    client, _ = client_and_publisher
    resp_lat = await client.post(
        "/api/v1/incidents", json=_sample_incident(latitude=95.0), headers=AUTH_HEADERS
    )
    resp_lon = await client.post(
        "/api/v1/incidents",
        json=_sample_incident(longitude=-185.0),
        headers=AUTH_HEADERS,
    )
    assert resp_lat.status_code == 422
    assert resp_lon.status_code == 422


async def test_missing_or_wrong_api_key_returns_401(s1_app_bundle, fake_kafka):
    client = s1_app_bundle["client"]
    no_key = await client.post("/api/v1/incidents", json=_sample_incident(source_event_id="AK-1"))
    bad_key = await client.post(
        "/api/v1/incidents",
        json=_sample_incident(source_event_id="AK-2"),
        headers={"X-API-Key": "wrong-key"},
    )
    assert no_key.status_code == 401
    assert bad_key.status_code == 401
    await sweep_outbox_once(s1_app_bundle["session_factory"], s1_app_bundle["publisher"])
    assert len(fake_kafka.events) == 0


async def test_oversized_body_returns_413(client_and_publisher):
    client, _ = client_and_publisher
    huge_desc = "x" * 270_000
    resp = await client.post(
        "/api/v1/incidents",
        json=_sample_incident(source_event_id="BIG-001", description=huge_desc),
        headers=AUTH_HEADERS,
    )
    assert resp.status_code == 413


async def test_list_incidents_filters_and_pagination(client_and_publisher):
    client, _ = client_and_publisher
    await client.post(
        "/api/v1/incidents",
        json=_sample_incident(source="erss_112", source_event_id="L-1", incident_type="flood"),
        headers=AUTH_HEADERS,
    )
    await client.post(
        "/api/v1/incidents",
        json=_sample_incident(
            source="iot_sensor",
            channel="iot",
            source_event_id="L-2",
            incident_type="gas_leak",
            severity="low",
        ),
        headers=AUTH_HEADERS,
    )

    all_resp = await client.get("/api/v1/incidents?limit=1&offset=0")
    assert all_resp.status_code == 200
    all_body = all_resp.json()
    assert all_body["total"] == 2
    assert len(all_body["items"]) == 1

    crit_resp = await client.get("/api/v1/incidents?severity=critical&source=iot_sensor")
    assert crit_resp.status_code == 200
    crit_body = crit_resp.json()
    assert crit_body["total"] == 1
    assert crit_body["items"][0]["incident_type"] == "gas_leak"


async def test_health_endpoint_ok(client_and_publisher):
    client, _ = client_and_publisher
    resp = await client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["db"] == "ok"
    assert body["event_bus_mode"] == "both"
    assert body["buses"] == {"nats": "ok", "kafka": "ok"}


async def test_rate_limiting_returns_429(tmp_path: Path, rules_path: Path):
    db_file = tmp_path / "test_rl.db"
    settings = Settings(
        S1_DATABASE_URL=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        S1_API_KEY=TEST_API_KEY,
        S1_ENRICHMENT_RULES_PATH=str(rules_path),
        S1_RATE_LIMIT_INGEST="2/minute",
        S1_OUTBOX_ENABLED=False,
    )
    limiter.reset()
    pub = CompositePublisher([FakeNatsPublisher(), FakeKafkaPublisher()])
    app = create_app(settings_override=settings, publisher_override=pub, start_sweeper=False)
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            r1 = await client.post(
                "/api/v1/incidents",
                json=_sample_incident(source_event_id="RL-1"),
                headers=AUTH_HEADERS,
            )
            r2 = await client.post(
                "/api/v1/incidents",
                json=_sample_incident(source_event_id="RL-2"),
                headers=AUTH_HEADERS,
            )
            r3 = await client.post(
                "/api/v1/incidents",
                json=_sample_incident(source_event_id="RL-3"),
                headers=AUTH_HEADERS,
            )
            assert r1.status_code == 201
            assert r2.status_code == 201
            assert r3.status_code == 429


async def test_get_incident_by_id_returns_200(client_and_publisher):
    client, _ = client_and_publisher
    create_resp = await client.post(
        "/api/v1/incidents",
        json=_sample_incident(source_event_id="GET-BY-ID-1"),
        headers=AUTH_HEADERS,
    )
    assert create_resp.status_code == 201
    created = create_resp.json()

    resp = await client.get(f"/api/v1/incidents/{created['id']}")
    assert resp.status_code == 200
    body = resp.json()
    for field in (
        "id",
        "source",
        "source_event_id",
        "incident_type",
        "severity",
        "latitude",
        "longitude",
        "occurred_at",
        "ingested_at",
    ):
        assert field in body
    assert body["id"] == created["id"]
    assert body["source_event_id"] == "GET-BY-ID-1"


async def test_get_incident_by_id_unknown_returns_404(client_and_publisher):
    import uuid

    client, _ = client_and_publisher
    resp = await client.get(f"/api/v1/incidents/{uuid.uuid4()}")
    assert resp.status_code == 404
