"""FastAPI entrypoint for S9 AI/ML Triage (port 8009)."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from typing import Any

import structlog
from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address

from app.api.admin_ml import router as admin_ml_router
from app.api.dlq_admin import create_dlq_admin_router
from app.api.health import router as health_router
from app.api.triage import router as triage_router
from app.config import Settings, get_settings
from app.consumers import (
    CompositeConsumer,
    Consumer,
    KafkaIncidentConsumer,
    NATSIncidentConsumer,
    NullConsumer,
)
from app.db import create_engine_and_sessionmaker
from app.logging_config import configure_logging
from app.metrics import ML_CURRENT_VERSION_INFO, ML_FALLBACK_TOTAL
from app.ml.classifier import RealClassifier
from app.ml.drift import drift_loop
from app.ml.null_classifier import NullClassifier
from app.ml.versioning import read_current_version, resolve_model_paths
from app.outbox import outbox_sweeper_loop
from app.publishers import (
    CompositePublisher,
    KafkaPublisher,
    NATSPublisher,
    NullPublisher,
    Publisher,
)
from app.service import process_incident
from app.triage import TriageEngine, load_triage_rules

logger = structlog.get_logger(__name__)


def build_composite_publisher(settings: Settings) -> CompositePublisher:
    if settings.event_bus_mode == "null":
        return CompositePublisher([NullPublisher()])
    publishers: list[Publisher] = []
    if settings.event_bus_mode in {"nats", "both"}:
        publishers.append(
            NATSPublisher(url=settings.nats_url, subject=settings.nats_publish_subject)
        )
    if settings.event_bus_mode in {"kafka", "both"}:
        publishers.append(
            KafkaPublisher(
                bootstrap_servers=settings.kafka_bootstrap,
                topic=settings.kafka_publish_topic,
            )
        )
    return CompositePublisher(publishers)


def build_composite_consumer(settings: Settings) -> CompositeConsumer:
    if settings.event_bus_mode == "null":
        return CompositeConsumer([NullConsumer()])
    consumers: list[Consumer] = []
    if settings.event_bus_mode in {"kafka", "both"}:
        consumers.append(
            KafkaIncidentConsumer(
                bootstrap_servers=settings.kafka_bootstrap,
                topic=settings.kafka_consume_topic,
                group_id=settings.kafka_consumer_group,
                dlq_topic=settings.kafka_dlq_topic,
            )
        )
    if settings.event_bus_mode in {"nats", "both"}:
        consumers.append(
            NATSIncidentConsumer(
                url=settings.nats_url,
                subject=settings.nats_consume_subject,
                durable=settings.kafka_consumer_group,
                dlq_subject=settings.nats_dlq_subject,
            )
        )
    return CompositeConsumer(consumers)


def load_ml_hook(settings: Settings) -> Any:
    """Load RealClassifier via version pointer (or explicit override), else NullClassifier."""
    if not settings.ml_enabled:
        ML_FALLBACK_TOTAL.labels(reason="disabled").inc()
        logger.info("s9.ml.disabled", reason="S9_ML_ENABLED=false")
        return NullClassifier(confidence_threshold=settings.ml_confidence_threshold)

    version: str | None = settings.ml_model_version.strip() or None
    model_path_str = settings.ml_model_path
    try:
        resolved_version = version or read_current_version()
        model_path, meta_path = resolve_model_paths(resolved_version)
        model_path_str = str(model_path)
        import json

        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        classifier = RealClassifier(
            model_path=model_path,
            meta=meta,
            confidence_threshold=settings.ml_confidence_threshold,
        )
        classifier.model_version = resolved_version
        ML_CURRENT_VERSION_INFO.labels(version=resolved_version).set(1)
        logger.info(
            "s9.ml.model_loaded",
            version=resolved_version,
            model_path=str(model_path),
            accuracy=classifier.model_accuracy,
            confidence_threshold=classifier.confidence_threshold,
        )
        return classifier
    except Exception as exc:
        ML_FALLBACK_TOTAL.labels(reason="model_missing").inc()
        logger.warning(
            "s9.ml.model_load_failed",
            model_path=model_path_str,
            error=str(exc),
        )
        return NullClassifier(confidence_threshold=settings.ml_confidence_threshold)


def create_app(
    settings_override: Settings | None = None,
    publisher_override: CompositePublisher | None = None,
    consumer_override: CompositeConsumer | None = None,
    ml_hook_override: Any | None = None,
    start_background_tasks: bool | None = None,
) -> FastAPI:
    settings = settings_override or get_settings()
    run_bg = settings.outbox_enabled if start_background_tasks is None else start_background_tasks

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        configure_logging()
        # Fail fast if triage_rules.yaml is missing or malformed
        rules = load_triage_rules(settings.triage_rules_path)
        ml_hook = ml_hook_override if ml_hook_override is not None else load_ml_hook(settings)
        engine_triage = TriageEngine(rules=rules, ml_hook=ml_hook)
        db_engine, session_factory = create_engine_and_sessionmaker(settings.database_url)
        publisher = publisher_override or build_composite_publisher(settings)
        consumer = consumer_override or build_composite_consumer(settings)

        for pub in publisher.publishers:
            try:
                await pub.start()
            except Exception as exc:
                logger.error("s9.publisher.start_failed", bus=pub.name, error=str(exc))

        await consumer.start()

        app.state.settings = settings
        app.state.triage_rules = rules
        app.state.ml_hook = ml_hook
        app.state.triage_engine = engine_triage
        app.state.engine = db_engine
        app.state.session_factory = session_factory
        app.state.publisher = publisher
        app.state.consumer = consumer

        stop_event = asyncio.Event()
        sweeper_task: asyncio.Task[None] | None = None
        consumer_task: asyncio.Task[None] | None = None
        drift_task: asyncio.Task[None] | None = None

        async def _on_incident(incident: dict[str, Any], bus: str) -> Any:
            async with session_factory() as session:
                return await process_incident(
                    incident=incident,
                    session=session,
                    engine=engine_triage,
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
            consumer_task = asyncio.create_task(consumer.run(_on_incident))
            if settings.ml_drift_enabled:
                drift_task = asyncio.create_task(
                    drift_loop(
                        session_factory=session_factory,
                        settings=settings,
                        stop_event=stop_event,
                    )
                )

        logger.info(
            "service.started",
            service=settings.service_name,
            port=settings.api_port,
            event_bus_mode=settings.event_bus_mode,
            rules_version=rules.version,
        )
        try:
            yield
        finally:
            stop_event.set()
            for task in (consumer_task, sweeper_task, drift_task):
                if task is not None:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task
            await consumer.stop()
            await publisher.stop()
            await db_engine.dispose()
            logger.info("service.stopped", service=settings.service_name)

    app = FastAPI(
        title="ResQAnBeeX S9 — AI/ML Triage Service",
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
    app.include_router(triage_router)
    app.include_router(admin_ml_router)
    app.include_router(create_dlq_admin_router(app_limiter))

    @app.get("/metrics")
    async def metrics() -> Response:
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app


app = create_app()
