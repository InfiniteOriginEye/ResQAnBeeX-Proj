"""FastAPI entrypoint for S1 Incident Intake & Triage (Phase 2)."""

import asyncio
import hmac
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from typing import Annotated

import structlog
from auth_guard import AccessLevel, ModuleCode, authorize
from fastapi import (
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import router as auth_router
from app.api.dlq_admin import create_dlq_admin_router
from app.api.health import router as health_router
from app.api.webhooks import create_webhooks_router
from app.config import Settings, get_settings
from app.db import create_engine_and_sessionmaker
from app.enrich import EnrichmentRules, load_enrichment_rules
from app.logging_config import configure_logging
from app.outbox import outbox_sweeper_loop
from app.publishers import (
    CompositePublisher,
    KafkaPublisher,
    NATSPublisher,
    NullPublisher,
    Publisher,
)
from app.rate_limit import create_limiter
from app.schemas import IncidentCreate, IncidentListResponse, IncidentOut
from app.service import (
    DuplicateIncidentError,
    get_incident,
    ingest_incident,
    list_incidents,
)
from app.ws_manager import ConnectionManager
from app.ws_manager import router as ws_router

logger = structlog.get_logger(__name__)


def _verify_api_key(
    request: Request,
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> None:
    settings: Settings = request.app.state.settings
    if not x_api_key or not hmac.compare_digest(x_api_key, settings.api_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Key",
        )


async def _get_db_session(request: Request) -> AsyncGenerator[AsyncSession, None]:
    session_factory = request.app.state.session_factory
    async with session_factory() as session:
        yield session


def build_composite_publisher(settings: Settings) -> CompositePublisher:
    """Construct CompositePublisher according to EVENT_BUS_MODE (nats|kafka|both|null)."""
    if settings.event_bus_mode == "null":
        return CompositePublisher([NullPublisher()])
    publishers: list[Publisher] = []
    if settings.event_bus_mode in {"nats", "both"}:
        publishers.append(NATSPublisher(url=settings.nats_url, subject=settings.nats_subject))
    if settings.event_bus_mode in {"kafka", "both"}:
        publishers.append(
            KafkaPublisher(
                bootstrap_servers=settings.kafka_bootstrap,
                topic=settings.kafka_topic,
            )
        )
    return CompositePublisher(publishers)


def create_app(
    settings_override: Settings | None = None,
    publisher_override: CompositePublisher | None = None,
    start_sweeper: bool | None = None,
) -> FastAPI:
    """Application factory supporting isolated test overrides."""
    settings = settings_override or get_settings()
    run_sweeper = settings.outbox_enabled if start_sweeper is None else start_sweeper

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        configure_logging()
        # Fail fast if enrichment_rules.yaml is missing or malformed
        rules = load_enrichment_rules(settings.enrichment_rules_path)
        engine, session_factory = create_engine_and_sessionmaker(settings.database_url)
        ws_manager = ConnectionManager()
        publisher = publisher_override or build_composite_publisher(settings)

        # Start each enabled bus independently so one down bus doesn't block startup
        for pub in publisher.publishers:
            try:
                await pub.start()
            except Exception as exc:
                logger.error(
                    "publisher.start.failed",
                    bus=pub.name,
                    error=str(exc),
                )

        app.state.settings = settings
        app.state.enrichment_rules = rules
        app.state.engine = engine
        app.state.session_factory = session_factory
        app.state.ws_manager = ws_manager
        app.state.publisher = publisher

        stop_event = asyncio.Event()
        sweeper_task: asyncio.Task[None] | None = None
        if run_sweeper:
            sweeper_task = asyncio.create_task(
                outbox_sweeper_loop(
                    session_factory=session_factory,
                    publisher=publisher,
                    poll_seconds=settings.outbox_poll_seconds,
                    max_attempts=settings.outbox_max_attempts,
                    backoff_seconds=settings.outbox_backoff_seconds,
                    batch_size=settings.outbox_batch_size,
                    stop_event=stop_event,
                )
            )

        logger.info(
            "service.started",
            service=settings.service_name,
            port=settings.port,
            event_bus_mode=settings.event_bus_mode,
            rules_version=rules.version,
        )
        try:
            yield
        finally:
            if sweeper_task is not None:
                stop_event.set()
                sweeper_task.cancel()
                with suppress(asyncio.CancelledError):
                    await sweeper_task
            await publisher.stop()
            await engine.dispose()
            logger.info("service.stopped", service=settings.service_name)

    app = FastAPI(
        title="ResQAnBeeX S1 — Incident Intake & Triage",
        version="0.2.0",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app_limiter = create_limiter()
    app.state.limiter = app_limiter

    cors_origins = settings.resolved_cors_origins()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "X-API-Key", "X-Role"],
        expose_headers=[],
    )
    app.add_middleware(SlowAPIMiddleware)

    @app.middleware("http")
    async def enforce_max_body_size(request: Request, call_next):
        max_bytes = request.app.state.settings.max_request_body_bytes
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > max_bytes:
                    return JSONResponse(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        content={"detail": f"Request body exceeds {max_bytes} bytes limit"},
                    )
            except ValueError:
                pass
        if request.method in {"POST", "PUT", "PATCH"}:
            body = await request.body()
            if len(body) > max_bytes:
                return JSONResponse(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    content={"detail": f"Request body exceeds {max_bytes} bytes limit"},
                )
        return await call_next(request)

    @app.exception_handler(RateLimitExceeded)
    async def rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
        client_ip = request.client.host if request.client else "unknown"
        logger.warning("api.rate_limited", path=request.url.path, client_ip=client_ip)
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content={"detail": f"Rate limit exceeded: {exc.detail}"},
        )

    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(create_webhooks_router(app_limiter, settings.rate_limit_ingest))
    app.include_router(create_dlq_admin_router(app_limiter))
    app.include_router(ws_router)

    @app.get("/metrics")
    async def metrics() -> Response:
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.post(
        "/api/v1/incidents",
        response_model=IncidentOut,
        status_code=status.HTTP_201_CREATED,
        dependencies=[
            Depends(_verify_api_key),
            Depends(authorize(ModuleCode.M1_INTAKE, AccessLevel.WRITE)),
        ],
    )
    @app_limiter.limit(settings.rate_limit_ingest)
    async def create_incident(
        request: Request,
        payload: IncidentCreate,
        session: AsyncSession = Depends(_get_db_session),
    ) -> IncidentOut:
        rules: EnrichmentRules = request.app.state.enrichment_rules
        try:
            incident = await ingest_incident(
                session=session,
                payload=payload,
                rules=rules,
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

    @app.get(
        "/api/v1/incidents",
        response_model=IncidentListResponse,
        dependencies=[Depends(authorize(ModuleCode.M1_INTAKE, AccessLevel.READ))],
    )
    async def get_incidents(
        severity: str | None = Query(default=None),
        incident_type: str | None = Query(default=None),
        source: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
        session: AsyncSession = Depends(_get_db_session),
    ) -> IncidentListResponse:
        rows, total = await list_incidents(
            session=session,
            severity=severity,
            incident_type=incident_type,
            source=source,
            limit=limit,
            offset=offset,
        )
        return IncidentListResponse(
            items=[IncidentOut.model_validate(r) for r in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    @app.get(
        "/api/v1/incidents/{incident_id}",
        response_model=IncidentOut,
        dependencies=[Depends(authorize(ModuleCode.M1_INTAKE, AccessLevel.READ))],
    )
    async def get_incident_by_id(
        incident_id: uuid.UUID,
        session: AsyncSession = Depends(_get_db_session),
    ) -> IncidentOut:
        incident = await get_incident(session=session, incident_id=incident_id)
        if incident is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="not found",
            )
        return IncidentOut.model_validate(incident)

    return app


app = create_app()
