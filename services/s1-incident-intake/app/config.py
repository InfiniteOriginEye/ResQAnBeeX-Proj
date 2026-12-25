"""Application configuration loaded via Pydantic Settings."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVICE_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(SERVICE_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    service_name: str = Field(default="s1-incident-intake", alias="S1_SERVICE_NAME")
    env: str = Field(default="dev", alias="S1_ENV")
    port: int = Field(default=8001, alias="S1_PORT")
    cors_origins: str = Field(default="", alias="S1_CORS_ORIGINS")
    database_url: str = Field(
        default="postgresql+asyncpg://resqanbeex:devpassword@localhost:15432/s1_incidents",
        alias="S1_DATABASE_URL",
    )

    # Auth & request protection
    api_key: str = Field(default="change-me-dev-api-key", alias="S1_API_KEY")
    erss_webhook_secret: str = Field(default="", alias="S1_ERSS_WEBHOOK_SECRET")
    max_request_body_bytes: int = Field(default=262_144, alias="S1_MAX_REQUEST_BODY_BYTES")
    rate_limit_ingest: str = Field(default="60/minute", alias="S1_RATE_LIMIT_INGEST")

    # Event bus configuration (respect each bus's distinct naming convention)
    event_bus_mode: Literal["nats", "kafka", "both", "null"] = Field(
        default="nats", alias="EVENT_BUS_MODE"
    )
    nats_url: str = Field(default="nats://localhost:4222", alias="NATS_URL")
    nats_subject: str = Field(default="incident.created", alias="NATS_SUBJECT_INCIDENT_CREATED")
    kafka_bootstrap: str = Field(default="localhost:19092", alias="KAFKA_BOOTSTRAP_SERVERS")
    kafka_topic: str = Field(default="incidents.created", alias="KAFKA_TOPIC_INCIDENTS_CREATED")

    # Transactional outbox & sweeper configuration
    outbox_enabled: bool = Field(default=True, alias="S1_OUTBOX_ENABLED")
    outbox_poll_seconds: float = Field(default=5.0, alias="S1_OUTBOX_POLL_SECONDS")
    outbox_max_attempts: int = Field(default=10, alias="S1_OUTBOX_MAX_ATTEMPTS")
    outbox_backoff_seconds: list[float] = Field(
        default_factory=lambda: [1.0, 2.0, 4.0], alias="S1_OUTBOX_BACKOFF_SECONDS"
    )
    outbox_batch_size: int = Field(default=50, alias="S1_OUTBOX_BATCH_SIZE")

    # Health degradation thresholds (seconds)
    health_degraded_outbox_age: int = Field(default=60, alias="S1_HEALTH_DEGRADED_OUTBOX_AGE")
    health_degraded_dlq_window: int = Field(default=300, alias="S1_HEALTH_DEGRADED_DLQ_WINDOW")

    # DLQ admin settings (Phase 16)
    dlq_bulk_max: int = Field(default=200, ge=1, alias="S1_DLQ_BULK_MAX")

    # Enrichment settings
    enrichment_rules_path: str = Field(
        default=str(SERVICE_ROOT / "config" / "enrichment_rules.yaml"),
        alias="S1_ENRICHMENT_RULES_PATH",
    )
    recency_window_seconds: int = Field(default=3600, alias="S1_RECENCY_WINDOW_SECONDS")
    geohash_precision: int = Field(default=7, ge=1, le=12, alias="S1_GEOHASH_PRECISION")

    def resolved_cors_origins(self) -> list[str]:
        """Return allowed CORS origins; allow '*' only when S1_ENV=dev and unset."""
        raw = self.cors_origins.strip()
        if raw:
            return [origin.strip() for origin in raw.split(",") if origin.strip()]
        if self.env.strip().lower() == "dev":
            return ["*"]
        raise ValueError(
            "S1_CORS_ORIGINS must be set when S1_ENV is not 'dev' "
            "(comma-separated list of allowed origins)."
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
