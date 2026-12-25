"""FastAPI entrypoint for S8 Notification Service (port 8008)."""

import asyncio
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from typing import Any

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

from app.api.deliveries import create_deliveries_router
from app.api.dlq import create_dlq_admin_router
from app.api.health import router as health_router
from app.api.subscriptions import create_subscriptions_router
from app.config import Settings, get_settings
from app.consumers import (
    CompositeConsumer,
    KafkaMissionConsumer,
    NATSMissionConsumer,
    NullConsumer,
)
from app.db import create_engine_and_sessionmaker
from app.delivery.sweeper import delivery_sweeper_loop
from app.logging_config import configure_logging
from app.service import process_event

logger = structlog.get_logger(__name__)


def build_composite_consumer(settings: Settings) -> CompositeConsumer:
    if settings.event_bus_mode == "null":
        return CompositeConsumer([NullConsumer()])
    consumers: list[Any] = []
    if settings.event_bus_mode in {"kafka", "both"}:
        consumers.append(
            KafkaMissionConsumer(
                bootstrap_servers=settings.kafka_bootstrap,
                topics=settings.kafka_consume_topics,
                group_id=settings.kafka_consumer_group,
                dlq_topic=settings.kafka_dlq_topic,
            )
        )
    if settings.event_bus_mode in {"nats", "both"}:
        consumers.append(
            NATSMissionConsumer(
                url=settings.nats_url,
                subjects=settings.nats_consume_subjects,
                durable=settings.nats_durable_name,
                dlq_subject=settings.nats_dlq_subject,
            )
        )
    return CompositeConsumer(consumers)


def create_app(
    settings_override: Settings | None = None,
    consumer_override: CompositeConsumer | None = None,
    http_client_override: httpx.AsyncClient | None = None,
    start_background_tasks: bool | None = None,
) -> FastAPI:
    settings = settings_override or get_settings()
    run_bg = settings.delivery_enabled if start_background_tasks is None else start_background_tasks

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        configure_logging()
        db_engine, session_factory = create_engine_and_sessionmaker(settings.database_url)
        consumer = consumer_override or build_composite_consumer(settings)
        owned_client: httpx.AsyncClient | None = None
        if http_client_override is not None:
            http_client = http_client_override
        else:
            owned_client = httpx.AsyncClient()
            http_client = owned_client

        await consumer.start()

        app.state.settings = settings
        app.state.engine = db_engine
        app.state.session_factory = session_factory
        app.state.consumer = consumer
        app.state.http_client = http_client

        stop_event = asyncio.Event()
        consumer_task: asyncio.Task[None] | None = None
        sweeper_task: asyncio.Task[None] | None = None

        async def _on_event(
            event_type: str, event_id: uuid.UUID, payload: dict[str, Any], bus: str
        ) -> Any:
            async with session_factory() as session:
                return await process_event(
                    event_type=event_type,
                    event_id=event_id,
                    payload=payload,
                    session=session,
                    bus=bus,
                )

        if run_bg:
            sweeper_task = asyncio.create_task(
                delivery_sweeper_loop(
                    session_factory=session_factory,
                    http_client=http_client,
                    poll_seconds=settings.delivery_poll_seconds,
                    batch_size=settings.delivery_batch_size,
                    max_concurrent=settings.max_concurrent_deliveries,
                    max_attempts=settings.delivery_max_attempts,
                    backoff_seconds=settings.delivery_backoff_seconds,
                    timeout_seconds=settings.delivery_timeout_seconds,
                    stop_event=stop_event,
                )
            )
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
            stop_event.set()
            for task in (consumer_task, sweeper_task):
                if task is not None:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task
            await consumer.stop()
            if owned_client is not None:
                await owned_client.aclose()
            await db_engine.dispose()
            logger.info("service.stopped", service=settings.service_name)

    app = FastAPI(
        title="ResQAnBeeX S8 — Notification Service",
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
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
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
    app.include_router(create_subscriptions_router(app_limiter))
    app.include_router(create_deliveries_router(app_limiter))
    app.include_router(create_dlq_admin_router(app_limiter))

    @app.get("/metrics")
    async def metrics() -> Response:
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app


app = create_app()
