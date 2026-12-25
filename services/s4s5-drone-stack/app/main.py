"""FastAPI entrypoint for combined S4/S5 Drone Stack (port 8004)."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from typing import Any

import httpx
import structlog
from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.api.command import router as command_router
from app.api.dlq import router as dlq_router
from app.api.health import router as health_router
from app.api.telemetry import router as telemetry_router
from app.clients.s3_client import S3Client
from app.config import Settings, get_settings
from app.consumers import (
    CompositeConsumer,
    KafkaDroneStackConsumer,
    NATSDroneStackConsumer,
    NullConsumer,
)
from app.db import create_engine_and_sessionmaker
from app.logging_config import configure_logging
from app.publishers.bus import (
    CompositeEventPublisher,
    KafkaEventPublisher,
    NATSEventPublisher,
    NullPublisher,
)
from app.service import process_bus_event, record_consumer_dlq

logger = structlog.get_logger(__name__)


def build_composite_consumer(settings: Settings, dlq_sink) -> CompositeConsumer:
    if settings.event_bus_mode == "null":
        return CompositeConsumer([NullConsumer()])
    consumers: list[Any] = []
    if settings.event_bus_mode in {"kafka", "both"}:
        consumers.append(
            KafkaDroneStackConsumer(
                bootstrap_servers=settings.kafka_bootstrap,
                topics=settings.kafka_consume_topics,
                group_id=settings.kafka_consumer_group,
                dlq_sink=dlq_sink,
            )
        )
    if settings.event_bus_mode in {"nats", "both"}:
        consumers.append(
            NATSDroneStackConsumer(
                url=settings.nats_url,
                subjects=settings.nats_consume_subjects,
                durable=settings.nats_durable_name,
                dlq_sink=dlq_sink,
            )
        )
    return CompositeConsumer(consumers)


def build_composite_publisher(settings: Settings) -> CompositeEventPublisher:
    if settings.event_bus_mode == "null":
        return CompositeEventPublisher([NullPublisher()])
    pubs: list[Any] = []
    if settings.event_bus_mode in {"kafka", "both"}:
        pubs.append(KafkaEventPublisher(bootstrap_servers=settings.kafka_bootstrap))
    if settings.event_bus_mode in {"nats", "both"}:
        pubs.append(NATSEventPublisher(url=settings.nats_url))
    return CompositeEventPublisher(pubs)


def create_app(
    settings_override: Settings | None = None,
    consumer_override: CompositeConsumer | None = None,
    publisher_override: Any | None = None,
    s3_client_override: S3Client | None = None,
    start_background_tasks: bool | None = None,
) -> FastAPI:
    settings = settings_override or get_settings()
    run_bg = (
        settings.background_consumers_enabled
        if start_background_tasks is None
        else start_background_tasks
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        configure_logging()
        db_engine, session_factory = create_engine_and_sessionmaker(settings.database_url)
        http_client: httpx.AsyncClient | None = None

        if s3_client_override is not None:
            s3_client = s3_client_override
        else:
            http_client = httpx.AsyncClient()
            s3_client = S3Client(
                base_url=settings.s3_base_url,
                http_client=http_client,
                api_key=settings.s3_api_key,
                timeout_seconds=settings.s3_fetch_timeout_seconds,
                retries=settings.s3_fetch_retries,
                backoff_seconds=settings.s3_fetch_backoff_seconds,
            )

        async def _dlq_sink(bus: str, topic: str, raw_bytes: bytes, error: str) -> None:
            async with session_factory() as session:
                await record_consumer_dlq(
                    session, bus=bus, topic=topic, raw_bytes=raw_bytes, error=error
                )

        consumer = consumer_override or build_composite_consumer(settings, _dlq_sink)
        publisher = publisher_override or build_composite_publisher(settings)
        await publisher.start()
        await consumer.start()

        app.state.settings = settings
        app.state.engine = db_engine
        app.state.session_factory = session_factory
        app.state.consumer = consumer
        app.state.publisher = publisher
        app.state.s3_client = s3_client

        progress_topic = (
            settings.nats_publish_subject_progress
            if settings.event_bus_mode == "nats"
            else settings.kafka_publish_topic_progress
        )

        async def _on_event(event_type: str, payload: dict[str, Any], bus: str) -> None:
            async with session_factory() as session:
                await process_bus_event(
                    event_type,
                    payload,
                    session,
                    bus=bus,
                    publisher=publisher,
                    s3_client=s3_client,
                    progress_topic=progress_topic,
                    auto_complete_on_arrival=settings.auto_complete_on_arrival,
                    throttle_seconds=settings.progress_throttle_seconds,
                )

        consumer_task: asyncio.Task[None] | None = None
        if run_bg:
            consumer_task = asyncio.create_task(consumer.run(_on_event))

        logger.info(
            "service.started",
            service=settings.service_name,
            port=settings.api_port,
            event_bus_mode=settings.event_bus_mode,
        )
        try:
            yield
        finally:
            if consumer_task is not None:
                consumer_task.cancel()
                with suppress(asyncio.CancelledError):
                    await consumer_task
            await consumer.stop()
            await publisher.stop()
            if http_client is not None:
                await http_client.aclose()
            await db_engine.dispose()
            logger.info("service.stopped", service=settings.service_name)

    app = FastAPI(
        title="ResQAnBeeX S4/S5 — Drone Stack (Telemetry & Command)",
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
    app.include_router(telemetry_router)
    app.include_router(command_router)
    app.include_router(dlq_router)

    @app.get("/metrics")
    async def metrics() -> Response:
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app


app = create_app()
