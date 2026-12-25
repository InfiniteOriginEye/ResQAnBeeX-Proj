"""Async HTTP client calling S3 Swarm Command for mission checks and auto-complete."""

import asyncio
import time
import uuid
from collections.abc import Callable
from typing import Any

import httpx
import structlog

logger = structlog.get_logger(__name__)


class S3Client:
    def __init__(
        self,
        base_url: str,
        http_client: httpx.AsyncClient,
        *,
        api_key: str = "dev-key-change-me",
        timeout_seconds: float = 5.0,
        retries: int = 3,
        backoff_seconds: list[float] | None = None,
        sleep_fn: Callable[[float], Any] = asyncio.sleep,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._http = http_client
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.retries = max(1, retries)
        self.backoff_seconds = backoff_seconds if backoff_seconds is not None else [1.0, 2.0, 4.0]
        self._sleep = sleep_fn

    async def complete_mission(self, mission_id: uuid.UUID | str, reason: str) -> bool:
        """POST /api/v1/missions/{id}/complete. Returns True only on HTTP 200."""
        url = f"{self.base_url}/api/v1/missions/{mission_id}/complete"
        headers = {"X-API-Key": self.api_key}
        body = {"completion_reason": reason}

        for attempt in range(1, self.retries + 1):
            t0 = time.perf_counter()
            status_code: int | str = "error"
            try:
                resp = await self._http.post(
                    url, headers=headers, json=body, timeout=self.timeout_seconds
                )
                status_code = resp.status_code
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                logger.info(
                    "s45.fetch.s3.complete",
                    mission_id=str(mission_id),
                    attempt=attempt,
                    status=status_code,
                    latency_ms=latency_ms,
                )
                if resp.status_code == 200:
                    return True
                if resp.status_code in (404, 409):
                    logger.warning(
                        "s45.fetch.s3.complete",
                        mission_id=str(mission_id),
                        status=status_code,
                        detail="mission missing or already terminal",
                    )
                    return False
                if resp.status_code >= 500:
                    pass  # retry below
                else:
                    return False
            except (httpx.TimeoutException, httpx.HTTPError) as exc:
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                logger.warning(
                    "s45.fetch.s3.complete",
                    mission_id=str(mission_id),
                    attempt=attempt,
                    status=status_code,
                    latency_ms=latency_ms,
                    error=f"{type(exc).__name__}: {exc}",
                )

            if attempt < self.retries:
                delay = self.backoff_seconds[min(attempt - 1, len(self.backoff_seconds) - 1)]
                await self._sleep(delay)

        logger.error("s45.fetch.s3.complete.exhausted", mission_id=str(mission_id))
        return False

    async def mission_exists(self, mission_id: uuid.UUID | str) -> bool | None:
        """Check GET /api/v1/missions/{id}. Returns True/False, or None if S3 unreachable."""
        try:
            resp = await self._http.get(
                f"{self.base_url}/api/v1/missions/{mission_id}",
                timeout=self.timeout_seconds,
            )
            if resp.status_code == 200:
                return True
            if resp.status_code == 404:
                return False
            return None
        except httpx.HTTPError:
            return None

    async def probe_health(self, timeout_seconds: float = 2.0) -> bool:
        try:
            resp = await self._http.get(f"{self.base_url}/health", timeout=timeout_seconds)
            return resp.status_code == 200
        except Exception:
            return False
