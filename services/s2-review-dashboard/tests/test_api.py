"""REST API tests for S2 queue filters, pagination, detail, history, /me, and sla-stats."""

import pytest

from app.schemas import IncidentEnrichment
from app.service import approve_review, process_triage_completed
from tests.conftest import make_triage


@pytest.mark.asyncio
async def test_queue_filters_pagination_and_history(api_bundle, role_headers):
    t1 = make_triage(triage_level="CRITICAL", triage_method="hybrid", age_seconds=5)
    t2 = make_triage(triage_level="LOW", triage_method="rules", age_seconds=5)
    api_bundle.s1.incidents[str(t1.incident_id)] = IncidentEnrichment(
        id=t1.incident_id,
        title="Collapse",
        incident_type="building_collapse",
        severity="high",
        metadata_json={"city": "delhi"},
    )
    api_bundle.s1.incidents[str(t2.incident_id)] = IncidentEnrichment(
        id=t2.incident_id,
        title="Traffic",
        incident_type="traffic_incident",
        severity="low",
        metadata_json={"city": "bengaluru"},
    )
    async with api_bundle.sf() as s:
        await process_triage_completed(t1, s, s1_client=api_bundle.s1)
        await process_triage_completed(t2, s, s1_client=api_bundle.s1)
        await approve_review(t1.incident_id, s, actor_role="SEOC-MISSN", notes="urgent")

    hdrs = role_headers("SEOC-MISSN")
    q = (await api_bundle.client.get("/api/v1/review/queue?limit=1&offset=0", headers=hdrs)).json()
    assert q["total"] == 2 and len(q["items"]) == 1
    assert q["summary"]["pending"] == 1 and q["summary"]["approved"] == 1

    qf = (
        await api_bundle.client.get(
            "/api/v1/review/queue?city=delhi&severity=high&triage_method=hybrid", headers=hdrs
        )
    ).json()
    assert qf["total"] == 1 and qf["items"][0]["incident_id"] == str(t1.incident_id)

    detail = (await api_bundle.client.get(f"/api/v1/review/{t1.incident_id}", headers=hdrs)).json()
    assert detail["status"] == "approved" and detail["notes"] == "urgent"

    hist = (
        await api_bundle.client.get(f"/api/v1/review/{t1.incident_id}/history", headers=hdrs)
    ).json()
    assert hist["total"] == 2
    assert [i["action"] for i in hist["items"]] == ["received", "approved"]

    stats = (
        await api_bundle.client.get(
            "/api/v1/admin/review/sla-stats", headers=role_headers("CDAC-ADMIN")
        )
    ).json()
    assert stats["total_reviews"] == 2
    assert stats["approved_manual"] == 1
    assert stats["pending"] == 1


@pytest.mark.asyncio
async def test_review_me_capabilities_per_role(api_bundle, role_headers):
    m_missn = (
        await api_bundle.client.get("/api/v1/review/me", headers=role_headers("SEOC-MISSN"))
    ).json()
    assert m_missn["can_approve"] is True
    assert m_missn["can_escalate_to"] == ["SDMA-COM", "NDMA-APEX"]

    m_duty = (
        await api_bundle.client.get("/api/v1/review/me", headers=role_headers("SEOC-DUTY"))
    ).json()
    assert m_duty["can_view_queue"] is True
    assert m_duty["can_approve"] is False
    assert m_duty["can_escalate"] is True
    assert m_duty["can_escalate_to"] == ["SEOC-MISSN", "SDMA-COM", "NDMA-APEX"]

    m_swarm = (
        await api_bundle.client.get("/api/v1/review/me", headers=role_headers("BC-SWARM"))
    ).json()
    assert m_swarm["can_approve"] is False
    assert m_swarm["can_escalate"] is True
    assert m_swarm["can_escalate_to"] == ["SEOC-MISSN", "SDMA-COM", "NDMA-APEX"]
