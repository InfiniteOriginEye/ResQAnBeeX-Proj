"""HTTP clients for S1 Incident enrichment and S9 historical triage backfill."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import structlog

from app.schemas import IncidentEnrichment

logger = structlog.get_logger(__name__)


class S1Client:
    """Fetch incident title/description/city from S1 (best-effort; never blocks review)."""

    def __init__(
        self,
        base_url: str,
        http_client: httpx.AsyncClient,
        timeout_seconds: float = 5.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._client = http_client
        self.timeout_seconds = timeout_seconds

    async def fetch_incident(self, incident_id: uuid.UUID) -> IncidentEnrichment | None:
        try:
            resp = await self._client.get(
                f"{self.base_url}/api/v1/incidents/{incident_id}",
                timeout=self.timeout_seconds,
            )
            if resp.status_code != 200:
                logger.warning(
                    "s2.s1_fetch.non_200",
                    incident_id=str(incident_id),
                    status=resp.status_code,
                )
                return None
            return IncidentEnrichment.model_validate(resp.json())
        except Exception as exc:
            logger.warning("s2.s1_fetch.failed", incident_id=str(incident_id), error=str(exc))
            return None


class S9Client:
    """Fetch historical triage results from S9 for backfill scans."""

    def __init__(
        self,
        base_url: str,
        http_client: httpx.AsyncClient,
        timeout_seconds: float = 5.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._client = http_client
        self.timeout_seconds = timeout_seconds

    async def list_triage_results(self, limit: int = 200) -> list[dict[str, Any]]:
        try:
            resp = await self._client.get(
                f"{self.base_url}/api/v1/triage",
                params={"limit": limit, "offset": 0},
                timeout=self.timeout_seconds,
            )
            if resp.status_code != 200:
                logger.warning("s2.s9_fetch.non_200", status=resp.status_code)
                return []
            body = resp.json()
            return list(body.get("items", []))
        except Exception as exc:
            logger.warning("s2.s9_fetch.failed", error=str(exc))
            return []
