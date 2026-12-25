"""FastAPI entrypoint for S3 Swarm Command (port 8003)."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime

import httpx
import structlog
from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address

from app.api.admin import router as admin_router
from app.api.dlq_admin import create_dlq_admin_router
from app.api.fleet_state import router as fleet_state_router
from app.api.health import router as health_router
from app.api.lifecycle import router as lifecycle_router
from app.api.missions import router as missions_router
from app.clients import S1Client
from app.config import Settings, get_settings
from app.consumers import (
    CompositeConsumer,
    Consumer,
    KafkaDispatchConsumer,
    NATSDispatchConsumer,
    NullConsumer,
)
from app.db import create_engine_and_sessionmaker
from app.fleet import load_bases_registry, warn_on_s6_mismatch
from app.logging_config import configure_logging
from app.metrics import FLEET_CAPACITY_TOTAL_GAUGE
from app.outbox import outbox_sweeper_loop
from app.planner import MissionPlanner
from app.publishers import (
    CompositePublisher,
    KafkaPublisher,
    NATSPublisher,
    NullPublisher,
    Publisher,
)
from app.schemas import DispatchReadyIn
from app.service import process_dispatch_ready
from app.sweeper import sweeper_loop

logger = structlog.get_logger(__name__)


def build_composite_publisher(settings: Settings) -> CompositePublisher:
    if settings.event_bus_mode == "null":
        return CompositePublisher([NullPublisher()])
    publishers: list[Publisher] = []
    if settings.event_bus_mode in {"nats", "both"}:
        publishers.append(
            NATSPublisher(url=settings.nats_url, subject=settings.nats_publish_subject_assigned)
        )
    if settings.event_bus_mode in {"kafka", "both"}:
        publishers.append(
            KafkaPublisher(
                bootstrap_servers=settings.kafka_bootstrap,
                topic=settings.kafka_publish_topic_assigned,
            )
        )
    return CompositePublisher(publishers)


def build_composite_consumer(settings: Settings) -> CompositeConsumer:
    if settings.event_bus_mode == "null":
        return CompositeConsumer([NullConsumer()])
    consumers: list[Consumer] = []
    if settings.event_bus_mode in {"kafka", "both"}:
        consumers.append(
            KafkaDispatchConsumer(
                bootstrap_servers=settings.kafka_bootstrap,
                topic=settings.kafka_consume_topic,
                group_id=settings.kafka_consumer_group,
                dlq_topic=settings.kafka_dlq_topic,
                reservation_retries=settings.reservation_retries,
            )
        )
    if settings.event_bus_mode in {"nats", "both"}:
        consumers.append(
            NATSDispatchConsumer(
                url=settings.nats_url,
                subject=settings.nats_consume_subject,
                durable=settings.kafka_consumer_group,
                dlq_subject=settings.nats_dlq_subject,
                reservation_retries=settings.reservation_retries,
            )
        )
    return CompositeConsumer(consumers)


def create_app(
    settings_override: Settings | None = None,
    publisher_override: CompositePublisher | None = None,
    consumer_override: CompositeConsumer | None = None,
    s1_client_override: S1Client | None = None,
    start_background_tasks: bool | None = None,
) -> FastAPI:
    settings = settings_override or get_settings()
    run_bg = settings.outbox_enabled if start_background_tasks is None else start_background_tasks

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        configure_logging()
        # Fail fast if bases.yaml is malformed or lacks configured primary subtypes.
        registry = load_bases_registry(settings.bases_yaml_path)
        registry.validate_primary_subtypes(
            primary_drone_subtype=settings.primary_drone_subtype,
            primary_personnel_subtype=settings.primary_personnel_subtype,
        )
        spillover_chains = settings.validate_spillover_against_registry(registry)
        for base in registry.bases:
            for utype, subtypes in base.fleet.items():
                for usub, qty in subtypes.items():
                    FLEET_CAPACITY_TOTAL_GAUGE.labels(
                        base_id=base.id, unit_type=utype, unit_subtype=usub
                    ).set(qty)
        logger.warning(
            "s3.bases.loaded",
            bases=registry.base_count,
            totals=registry.total_units_by_type(),
        )
        warn_on_s6_mismatch(registry, settings.s6_resources_yaml_path)

        planner = MissionPlanner(
            drone_speed_quadcopter_mps=settings.drone_speed_quadcopter_mps,
            drone_speed_heavy_lift_mps=settings.drone_speed_heavy_lift_mps,
            personnel_speed_mps=settings.personnel_speed_mps,
            equipment_speed_mps=settings.equipment_speed_mps,
            default_speed_mps=settings.default_speed_mps,
        )

        db_engine, session_factory = create_engine_and_sessionmaker(settings.database_url)
        http_client: httpx.AsyncClient | None = None
        if s1_client_override is not None:
            s1_client = s1_client_override
        else:
            http_client = httpx.AsyncClient()
            s1_client = S1Client(
                base_url=settings.s1_base_url,
                http_client=http_client,
                timeout_seconds=settings.s1_fetch_timeout_seconds,
                retries=settings.s1_fetch_retries,
                backoff_seconds=settings.s1_fetch_backoff_seconds,
            )

        publisher = publisher_override or build_composite_publisher(settings)
        consumer = consumer_override or build_composite_consumer(settings)

        for pub in publisher.publishers:
            try:
                await pub.start()
            except Exception as exc:
                logger.error("s3.publisher.start_failed", bus=pub.name, error=str(exc))

        await consumer.start()

        app.state.settings = settings
        app.state.started_at = datetime.now(UTC)
        app.state.engine = db_engine
        app.state.session_factory = session_factory
        app.state.fleet_registry = registry
        app.state.planner = planner
        app.state.s1_client = s1_client
        app.state.publisher = publisher
        app.state.consumer = consumer

        stop_event = asyncio.Event()
        sweeper_task: asyncio.Task[None] | None = None
        timeout_sweeper_task: asyncio.Task[None] | None = None
        consumer_task: asyncio.Task[None] | None = None

        async def _on_dispatch(dispatch: DispatchReadyIn, bus: str):
            async with session_factory() as session:
                return await process_dispatch_ready(
                    dispatch=dispatch,
                    session=session,
                    s1_client=s1_client,
                    registry=registry,
                    planner=planner,
                    primary_drone_subtype=settings.primary_drone_subtype,
                    primary_personnel_subtype=settings.primary_personnel_subtype,
                    spillover_enabled=settings.spillover_enabled,
                    spillover_chains=spillover_chains,
                    max_unit_index=settings.max_unit_index,
                    assigned_topic=settings.kafka_publish_topic_assigned,
                    rejected_topic=settings.kafka_publish_topic_rejected,
                    fleet_state_topic=settings.kafka_publish_topic_fleet_state,
                    bus=bus,
                )

        if run_bg:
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
            consumer_task = asyncio.create_task(consumer.run(_on_dispatch))
            if settings.timeout_sweeper_enabled:
                timeout_sweeper_task = asyncio.create_task(
                    sweeper_loop(
                        session_factory=session_factory,
                        registry=registry,
                        settings=settings,
                    )
                )
            else:
                logger.info("s3.timeout_sweeper.disabled_by_config")

        logger.info(
            "service.started",
            service=settings.service_name,
            port=settings.api_port,
            event_bus_mode=settings.event_bus_mode,
        )
        try:
            yield
        finally:
            stop_event.set()
            if consumer_task is not None:
                consumer_task.cancel()
                with suppress(asyncio.CancelledError):
                    await consumer_task
            if timeout_sweeper_task is not None:
                timeout_sweeper_task.cancel()
                with suppress(asyncio.CancelledError):
                    await timeout_sweeper_task
                logger.info("s3.timeout_sweeper.stopped")
            if sweeper_task is not None:
                sweeper_task.cancel()
                with suppress(asyncio.CancelledError):
                    await sweeper_task
            await consumer.stop()
            await publisher.stop()
            if http_client is not None:
                await http_client.aclose()
            await db_engine.dispose()
            logger.info("service.stopped", service=settings.service_name)

    app = FastAPI(
        title="ResQAnBeeX S3 — Swarm Command Service",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app_limiter = Limiter(key_func=get_remote_address, key_style="endpoint")
    app.state.limiter = app_limiter
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.resolved_cors_origins(),
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-API-Key", "X-Role"],
        expose_headers=[],
    )
    app.add_middleware(SlowAPIMiddleware)

    @app.exception_handler(RateLimitExceeded)
    async def rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
        client_ip = request.client.host if request.client else "unknown"
        logger.warning("api.rate_limited", path=request.url.path, client_ip=client_ip)
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content={"detail": f"Rate limit exceeded: {exc.detail}"},
        )

    app.include_router(health_router)
    app.include_router(missions_router)
    app.include_router(lifecycle_router)
    app.include_router(fleet_state_router)
    app.include_router(admin_router)
    app.include_router(create_dlq_admin_router(app_limiter))

    @app.get("/metrics")
    async def metrics() -> Response:
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app


app = create_app()
