"""HMAC-SHA256 verified ERSS webhook ingestion endpoint."""

import hashlib
import hmac
import json

import structlog
from auth_guard import AccessLevel, ModuleCode, authorize
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import ValidationError
from slowapi import Limiter

from app.metrics import WEBHOOK_AUTH_FAILURES_TOTAL
from app.schemas import ChannelEnum, IncidentCreate, IncidentOut
from app.service import DuplicateIncidentError, ingest_incident

logger = structlog.get_logger(__name__)


def _verify_hmac_signature(raw_body: bytes, signature_header: str | None, secret: str) -> bool:
    if not signature_header:
        return False
    provided = signature_header.strip()
    if provided.lower().startswith("sha256="):
        provided = provided[7:].strip()
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(provided.lower(), expected.lower())


def create_webhooks_router(limiter: Limiter, rate_limit: str = "60/minute") -> APIRouter:
    """Build webhook router bound to the application's rate limiter instance."""
    router = APIRouter()

    @router.post(
        "/webhooks/erss",
        response_model=IncidentOut,
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(authorize(ModuleCode.M1_INTAKE, AccessLevel.WRITE))],
    )
    @limiter.limit(rate_limit)
    async def ingest_erss_webhook(request: Request) -> IncidentOut:
        settings = request.app.state.settings
        if not settings.erss_webhook_secret:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="ERSS webhook HMAC secret is not configured",
            )

        raw_body = await request.body()
        sig_header = request.headers.get("X-ERSS-Signature")

        if not _verify_hmac_signature(raw_body, sig_header, settings.erss_webhook_secret):
            reason = "missing_signature" if not sig_header else "invalid_signature"
            WEBHOOK_AUTH_FAILURES_TOTAL.labels(path=request.url.path).inc()
            logger.warning("webhook.auth.failed", path=request.url.path, reason=reason)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing X-ERSS-Signature",
            )

        try:
            raw_dict = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Malformed JSON payload: {exc}",
            ) from exc

        if isinstance(raw_dict, dict):
            raw_dict.setdefault("source", "112_ERSS")
            raw_dict.setdefault("channel", ChannelEnum.ERSS_112.value)

        try:
            payload = IncidentCreate.model_validate(raw_dict)
        except ValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=exc.errors(),
            ) from exc

        async with request.app.state.session_factory() as session:
            try:
                incident = await ingest_incident(
                    session=session,
                    payload=payload,
                    rules=request.app.state.enrichment_rules,
                    ws_manager=request.app.state.ws_manager,
                    geohash_precision=settings.geohash_precision,
                    recency_window_seconds=settings.recency_window_seconds,
                )
            except DuplicateIncidentError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=str(exc),
                ) from exc

        return IncidentOut.model_validate(incident)

    return router
