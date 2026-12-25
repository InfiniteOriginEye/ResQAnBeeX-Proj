"""FastAPI entrypoint for S2 Review Dashboard (port 8002)."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress

import httpx
import structlog
from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.api.admin import router as admin_router
from app.api.dlq import router as dlq_router
from app.api.health import router as health_router
from app.api.review import router as review_router
from app.clients import S1Client, S9Client
from app.config import Settings, get_settings
from app.consumers import (
    CompositeConsumer,
    Consumer,
    KafkaTriageConsumer,
    NATSTriageConsumer,
    NullConsumer,
)
from app.db import create_engine_and_sessionmaker
from app.logging_config import configure_logging
from app.outbox import outbox_sweeper_loop
from app.publishers import (
    CompositePublisher,
    KafkaPublisher,
    NATSPublisher,
    NullPublisher,
    Publisher,
)
from app.schemas import TriageIn
from app.service import process_triage_completed
from app.sla import reset_sla_state, sla_sweeper_loop

logger = structlog.get_logger(__name__)


def build_composite_publisher(settings: Settings) -> CompositePublisher:
    if settings.event_bus_mode == "null":
        return CompositePublisher([NullPublisher(topic=settings.kafka_publish_topic)])
    pubs: list[Publisher] = []
    if settings.event_bus_mode in {"nats", "both"}:
        pubs.append(NATSPublisher(url=settings.nats_url, subject=settings.nats_publish_subject))
    if settings.event_bus_mode in {"kafka", "both"}:
        pubs.append(
            KafkaPublisher(
                bootstrap_servers=settings.kafka_bootstrap,
                topic=settings.kafka_publish_topic,
            )
        )
    return CompositePublisher(pubs)


def build_composite_consumer(settings: Settings, session_factory) -> CompositeConsumer:
    if settings.event_bus_mode == "null":
        return CompositeConsumer([NullConsumer()])
    cons: list[Consumer] = []
    if settings.event_bus_mode in {"kafka", "both"}:
        cons.append(
            KafkaTriageConsumer(
                bootstrap_servers=settings.kafka_bootstrap,
                topic=settings.kafka_consume_topic,
                group_id=settings.kafka_consumer_group,
                session_factory=session_factory,
            )
        )
    if settings.event_bus_mode in {"nats", "both"}:
        cons.append(
            NATSTriageConsumer(
                url=settings.nats_url,
                subject=settings.nats_consume_subject,
                durable=settings.kafka_consumer_group,
                session_factory=session_factory,
            )
        )
    return CompositeConsumer(cons)


def create_app(
    settings_override: Settings | None = None,
    publisher_override: CompositePublisher | None = None,
    consumer_override: CompositeConsumer | None = None,
    s1_client_override: S1Client | None = None,
    s9_client_override: S9Client | None = None,
    start_background_tasks: bool | None = None,
) -> FastAPI:
    settings = settings_override or get_settings()
    run_bg = settings.outbox_enabled if start_background_tasks is None else start_background_tasks

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        configure_logging()
        reset_sla_state()
        engine, session_factory = create_engine_and_sessionmaker(settings.database_url)
        http_client: httpx.AsyncClient | None = None
        if s1_client_override is None or s9_client_override is None:
            http_client = httpx.AsyncClient()

        s1_client = s1_client_override or S1Client(
            base_url=settings.s1_base_url,
            http_client=http_client,  # type: ignore[arg-type]
            timeout_seconds=settings.s1_timeout_seconds,
        )
        s9_client = s9_client_override or S9Client(
            base_url=settings.s9_base_url,
            http_client=http_client,  # type: ignore[arg-type]
            timeout_seconds=settings.s9_timeout_seconds,
        )
        publisher = publisher_override or build_composite_publisher(settings)
        consumer = consumer_override or build_composite_consumer(settings, session_factory)

        for pub in publisher.publishers:
            try:
                await pub.start()
            except Exception as exc:
                logger.error("s2.publisher.start_failed", bus=pub.name, error=str(exc))

        app.state.settings = settings
        app.state.engine = engine
        app.state.session_factory = session_factory
        app.state.s1_client = s1_client
        app.state.s9_client = s9_client
        app.state.publisher = publisher
        app.state.consumer = consumer

        stop_event = asyncio.Event()
        tasks: list[asyncio.Task[None]] = []

        async def _on_triage(triage: TriageIn, bus: str) -> None:
            async with session_factory() as session:
                await process_triage_completed(
                    triage,
                    session,
                    s1_client=s1_client,
                    sla_seconds=settings.sla_seconds,
                    historical_cutoff_seconds=settings.historical_cutoff_seconds,
                    publish_topic=settings.kafka_publish_topic,
                    bus=bus,
                )

        if run_bg:
            await consumer.start()
            tasks.append(asyncio.create_task(consumer.run(_on_triage)))
            tasks.append(
                asyncio.create_task(
                    outbox_sweeper_loop(
                        session_factory,
                        publisher,
                        poll_seconds=settings.outbox_poll_seconds,
                        max_attempts=settings.outbox_max_attempts,
                        batch_size=settings.outbox_batch_size,
                        stop_event=stop_event,
                    )
                )
            )
            if settings.sla_sweeper_enabled:
                tasks.append(
                    asyncio.create_task(
                        sla_sweeper_loop(
                            session_factory,
                            interval_seconds=settings.sla_sweeper_interval_seconds,
                            publish_topic=settings.kafka_publish_topic,
                            stop_event=stop_event,
                        )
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
            for task in tasks:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            await consumer.stop()
            await publisher.stop()
            if http_client is not None:
                await http_client.aclose()
            await engine.dispose()
            logger.info("service.stopped", service=settings.service_name)

    app = FastAPI(
        title="ResQAnBeeX S2 — Human-in-the-Loop Review Dashboard",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.resolved_cors_origins(),
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-API-Key", "X-Role"],
        expose_headers=[],
    )
    app.include_router(health_router)
    app.include_router(review_router)
    app.include_router(admin_router)
    app.include_router(dlq_router)

    @app.get("/metrics")
    async def metrics() -> Response:
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app


app = create_app()
