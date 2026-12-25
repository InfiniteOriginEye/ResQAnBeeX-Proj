"""FastAPI entrypoint for S6 Emergency Data Integration (port 8006)."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress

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

from app.api.config_drift import router as config_drift_router
from app.api.dispatch import router as dispatch_router
from app.api.dlq_admin import create_dlq_admin_router
from app.api.health import router as health_router
from app.api.read_endpoints import router as read_endpoints_router
from app.clients import S1Client, S3Client
from app.config import Settings, get_settings
from app.config_drift import config_drift_loop, reset_config_drift_state
from app.consumers import (
    CompositeConsumer,
    Consumer,
    KafkaTriageConsumer,
    NATSTriageConsumer,
    NullConsumer,
)
from app.consumers.fleet_state_consumer import (
    CompositeFleetStateConsumer,
    KafkaFleetStateConsumer,
    NATSFleetStateConsumer,
    NullFleetStateConsumer,
)
from app.db import create_engine_and_sessionmaker
from app.fleet_sync import bootstrap_loop, reset_bootstrap_state
from app.logging_config import configure_logging
from app.outbox import outbox_sweeper_loop
from app.publishers import (
    CompositePublisher,
    KafkaPublisher,
    NATSPublisher,
    NullPublisher,
    Publisher,
)
from app.schemas import FleetStateIn, TriageIn
from app.service import process_triage
from app.service_fleet_state import apply_fleet_state
from app.sources import (
    HazardSource,
    HTTPHazardSource,
    HTTPResourceSource,
    MemoryHazardSource,
    MemoryResourceSource,
    ResourceSource,
    seed_from_yaml,
)

logger = structlog.get_logger(__name__)


def build_composite_publisher(settings: Settings) -> CompositePublisher:
    if settings.event_bus_mode == "null":
        return CompositePublisher([NullPublisher()])
    publishers: list[Publisher] = []
    if settings.event_bus_mode in {"nats", "both"}:
        publishers.append(
            NATSPublisher(url=settings.nats_url, subject=settings.nats_publish_subject_ready)
        )
    if settings.event_bus_mode in {"kafka", "both"}:
        publishers.append(
            KafkaPublisher(
                bootstrap_servers=settings.kafka_bootstrap,
                topic=settings.kafka_publish_topic_ready,
            )
        )
    return CompositePublisher(publishers)


def build_composite_consumer(settings: Settings) -> CompositeConsumer:
    if settings.event_bus_mode == "null":
        return CompositeConsumer([NullConsumer()])
    consumers: list[Consumer] = []
    if settings.event_bus_mode in {"kafka", "both"}:
        consumers.append(
            KafkaTriageConsumer(
                bootstrap_servers=settings.kafka_bootstrap,
                topic=settings.kafka_consume_topic,
                group_id=settings.kafka_consumer_group,
                dlq_topic=settings.kafka_dlq_topic,
                approval_required=settings.approval_required,
            )
        )
    if settings.event_bus_mode in {"nats", "both"}:
        consumers.append(
            NATSTriageConsumer(
                url=settings.nats_url,
                subject=settings.nats_consume_subject,
                durable=settings.kafka_consumer_group,
                dlq_subject=settings.nats_dlq_subject,
                approval_required=settings.approval_required,
            )
        )
    return CompositeConsumer(consumers)


def build_sources(settings: Settings) -> tuple[ResourceSource, HazardSource]:
    resource_source: ResourceSource = (
        HTTPResourceSource() if settings.resource_source_mode == "http" else MemoryResourceSource()
    )
    hazard_source: HazardSource = (
        HTTPHazardSource() if settings.hazard_source_mode == "http" else MemoryHazardSource()
    )
    return resource_source, hazard_source


def build_fleet_state_consumer(settings: Settings) -> CompositeFleetStateConsumer:
    if settings.event_bus_mode == "null":
        return CompositeFleetStateConsumer([NullFleetStateConsumer()])
    consumers = []
    if settings.event_bus_mode in {"kafka", "both"}:
        consumers.append(
            KafkaFleetStateConsumer(
                bootstrap_servers=settings.kafka_bootstrap,
                topic=settings.kafka_consume_topic_fleet_state,
                group_id=settings.kafka_consumer_group_fleet_state,
            )
        )
    if settings.event_bus_mode in {"nats", "both"}:
        consumers.append(
            NATSFleetStateConsumer(
                url=settings.nats_url,
                subject=settings.nats_consume_subject_fleet_state,
                durable=settings.nats_durable_name_fleet_state,
            )
        )
    return CompositeFleetStateConsumer(consumers)


def create_app(
    settings_override: Settings | None = None,
    publisher_override: CompositePublisher | None = None,
    consumer_override: CompositeConsumer | None = None,
    fleet_state_consumer_override: CompositeFleetStateConsumer | None = None,
    s1_client_override: S1Client | None = None,
    s3_client_override: S3Client | None = None,
    start_background_tasks: bool | None = None,
    seed_on_startup: bool = True,
) -> FastAPI:
    settings = settings_override or get_settings()
    run_bg = settings.outbox_enabled if start_background_tasks is None else start_background_tasks

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        configure_logging()
        reset_bootstrap_state()
        reset_config_drift_state()
        db_engine, session_factory = create_engine_and_sessionmaker(settings.database_url)
        resource_source, hazard_source = build_sources(settings)
        http_client: httpx.AsyncClient | None = None

        if s1_client_override is None or s3_client_override is None:
            http_client = httpx.AsyncClient()

        if s1_client_override is not None:
            s1_client = s1_client_override
        else:
            assert http_client is not None
            s1_client = S1Client(
                base_url=settings.s1_base_url,
                http_client=http_client,
                timeout_seconds=settings.s1_fetch_timeout_seconds,
                retries=settings.s1_fetch_retries,
                backoff_seconds=settings.s1_fetch_backoff_seconds,
            )

        if s3_client_override is not None:
            s3_client = s3_client_override
        else:
            assert http_client is not None
            s3_client = S3Client(
                base_url=settings.s3_base_url,
                http_client=http_client,
                timeout_seconds=settings.s3_fetch_timeout_seconds,
                retries=settings.s3_fetch_retries,
                backoff_seconds=settings.s3_fetch_backoff_seconds,
            )

        if seed_on_startup:
            async with session_factory() as session:
                res_count, hz_count = await seed_from_yaml(
                    session=session,
                    resources_path=settings.resources_yaml_path,
                    hazards_path=settings.hazards_yaml_path,
                )
            logger.info("s6.seed.complete", resources=res_count, hazards=hz_count)

        publisher = publisher_override or build_composite_publisher(settings)
        consumer = consumer_override or build_composite_consumer(settings)
        fleet_state_consumer = fleet_state_consumer_override or build_fleet_state_consumer(settings)

        for pub in publisher.publishers:
            try:
                await pub.start()
            except Exception as exc:
                logger.error("s6.publisher.start_failed", bus=pub.name, error=str(exc))

        if not settings.fleet_sync_enabled or not run_bg:
            await consumer.start()
        # fleet.state consumer is always ungated and independent of bootstrap.
        await fleet_state_consumer.start()

        app.state.settings = settings
        app.state.engine = db_engine
        app.state.session_factory = session_factory
        app.state.resource_source = resource_source
        app.state.hazard_source = hazard_source
        app.state.s1_client = s1_client
        app.state.s3_client = s3_client
        app.state.publisher = publisher
        app.state.consumer = consumer
        app.state.fleet_state_consumer = fleet_state_consumer

        stop_event = asyncio.Event()
        bootstrap_ready = asyncio.Event()
        sweeper_task: asyncio.Task[None] | None = None
        bootstrap_task: asyncio.Task[None] | None = None
        config_drift_task: asyncio.Task[None] | None = None
        consumer_task: asyncio.Task[None] | None = None
        fleet_state_task: asyncio.Task[None] | None = None

        async def _on_triage(triage: TriageIn, bus: str):
            async with session_factory() as session:
                return await process_triage(
                    triage=triage,
                    session=session,
                    s1_client=s1_client,
                    resource_source=resource_source,
                    hazard_source=hazard_source,
                    max_base_distance_km=settings.max_base_distance_km,
                    max_hazard_distance_km=settings.max_hazard_distance_km,
                    bus=bus,
                )

        async def _on_fleet_state(event: FleetStateIn, bus: str):
            async with session_factory() as session:
                return await apply_fleet_state(event=event, session=session, bus=bus)

        async def _start_triage_after_bootstrap() -> None:
            await bootstrap_ready.wait()
            logger.info("s6.triage_consumer.starting_after_bootstrap")
            await consumer.start()
            await consumer.run(_on_triage)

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
            fleet_state_task = asyncio.create_task(fleet_state_consumer.run(_on_fleet_state))
            if settings.fleet_sync_enabled:
                bootstrap_task = asyncio.create_task(
                    bootstrap_loop(
                        s3_client=s3_client,
                        session_factory=session_factory,
                        settings=settings,
                        ready_event=bootstrap_ready,
                    )
                )
                consumer_task = asyncio.create_task(_start_triage_after_bootstrap())
            else:
                consumer_task = asyncio.create_task(consumer.run(_on_triage))
            if settings.config_drift_enabled:
                config_drift_task = asyncio.create_task(
                    config_drift_loop(
                        s3_client=s3_client,
                        session_factory=session_factory,
                        settings=settings,
                    )
                )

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
            for task in (
                consumer_task,
                fleet_state_task,
                bootstrap_task,
                config_drift_task,
                sweeper_task,
            ):
                if task is not None:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task
            await fleet_state_consumer.stop()
            await consumer.stop()
            await publisher.stop()
            if http_client is not None:
                await http_client.aclose()
            await db_engine.dispose()
            logger.info("service.stopped", service=settings.service_name)

    app = FastAPI(
        title="ResQAnBeeX S6 — Emergency Data Integration",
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
    app.include_router(dispatch_router)
    app.include_router(read_endpoints_router)
    app.include_router(config_drift_router)
    app.include_router(create_dlq_admin_router(app_limiter))

    @app.get("/metrics")
    async def metrics() -> Response:
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app


app = create_app()
