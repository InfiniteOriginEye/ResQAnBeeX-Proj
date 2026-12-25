"""Tests for S8 subscription CRUD API, validation, auth, max limit, and delete behavior."""

import uuid

from sqlalchemy import select

from app.models import NotificationDelivery
from tests.conftest import AUTH_HEADERS, make_mission_payload


async def test_subscriptions_crud_validation_and_delete(api_bundle):
    c = api_bundle["client"]
    sf = api_bundle["sf"]

    assert (
        await c.post("/api/v1/subscriptions", json={"name": "a", "url": "http://x"})
    ).status_code == 401
    bad_url = await c.post(
        "/api/v1/subscriptions",
        json={"name": "a", "url": "ftp://bad"},
        headers=AUTH_HEADERS,
    )
    assert bad_url.status_code == 422

    bad_ev = await c.post(
        "/api/v1/subscriptions",
        json={"name": "a", "url": "http://ok/hook", "event_types": ["nope.event"]},
        headers=AUTH_HEADERS,
    )
    assert bad_ev.status_code == 422

    r1 = await c.post(
        "/api/v1/subscriptions",
        json={
            "name": "Slack",
            "url": "https://hooks.example.com/1",
            "event_types": ["mission.assigned"],
        },
        headers=AUTH_HEADERS,
    )
    assert r1.status_code == 201
    sub1 = r1.json()
    assert len(sub1["secret"]) >= 16

    r2 = await c.post(
        "/api/v1/subscriptions",
        json={"name": "PD", "url": "http://pd.local/hook", "secret": "explicit-sec"},
        headers=AUTH_HEADERS,
    )
    assert r2.status_code == 201 and r2.json()["secret"] == "explicit-sec"

    lst = await c.get("/api/v1/subscriptions", headers=AUTH_HEADERS)
    assert lst.status_code == 200 and lst.json()["total"] == 2
    assert lst.json()["items"][0]["id"] == r2.json()["id"]

    got = await c.get(f"/api/v1/subscriptions/{sub1['id']}", headers=AUTH_HEADERS)
    assert got.status_code == 200 and got.json()["name"] == "Slack"
    assert (
        await c.get(f"/api/v1/subscriptions/{uuid.uuid4()}", headers=AUTH_HEADERS)
    ).status_code == 404

    patched = await c.patch(
        f"/api/v1/subscriptions/{sub1['id']}",
        json={"enabled": False},
        headers=AUTH_HEADERS,
    )
    assert patched.status_code == 200 and patched.json()["enabled"] is False

    # Seed pending delivery then delete subscription -> delivery kept and marked failed
    async with sf() as s:
        s.add(
            NotificationDelivery(
                id=uuid.uuid4(),
                subscription_id=uuid.UUID(sub1["id"]),
                event_id=uuid.uuid4(),
                event_type="mission.assigned",
                payload=make_mission_payload(),
                payload_raw="{}",
                url=sub1["url"],
                status="pending",
            )
        )
        await s.commit()

    dl = await c.delete(f"/api/v1/subscriptions/{sub1['id']}", headers=AUTH_HEADERS)
    assert dl.status_code == 200 and dl.json()["deleted"] is True
    assert (
        await c.delete(f"/api/v1/subscriptions/{sub1['id']}", headers=AUTH_HEADERS)
    ).status_code == 404

    async with sf() as s:
        d = await s.scalar(
            select(NotificationDelivery).where(
                NotificationDelivery.subscription_id == uuid.UUID(sub1["id"])
            )
        )
        assert d is not None and d.status == "failed" and d.last_error == "subscription deleted"


async def test_subscriptions_max_limit(api_bundle):
    c = api_bundle["client"]
    api_bundle["settings"].max_subscriptions = 1
    r1 = await c.post(
        "/api/v1/subscriptions",
        json={"name": "one", "url": "http://one/hook"},
        headers=AUTH_HEADERS,
    )
    assert r1.status_code == 201
    r2 = await c.post(
        "/api/v1/subscriptions",
        json={"name": "two", "url": "http://two/hook"},
        headers=AUTH_HEADERS,
    )
    assert r2.status_code == 409
