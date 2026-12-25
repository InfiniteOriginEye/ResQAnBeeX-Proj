"""Application configuration loaded via Pydantic Settings (`S2_*` namespace)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVICE_ROOT = Path(__file__).resolve().parent.parent


def _parse_float_list(raw: str, default: list[float]) -> list[float]:
    cleaned = raw.strip().strip("[]")
    if not cleaned:
        return list(default)
    return [float(part.strip()) for part in cleaned.split(",") if part.strip()]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(SERVICE_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    service_name: str = Field(default="s2-review-dashboard", alias="S2_SERVICE_NAME")
    env: str = Field(default="dev", alias="S2_ENV")
    api_port: int = Field(default=8002, alias="S2_API_PORT")
    api_key: str = Field(default="dev-key-change-me", alias="S2_API_KEY")
    dlq_bulk_max: int = Field(default=200, ge=1, alias="S2_DLQ_BULK_MAX")
    cors_origins: str = Field(
        default="http://localhost:8000,http://localhost:18001,http://localhost:18002",
        alias="S2_CORS_ORIGINS",
    )
    database_url: str = Field(
        default="postgresql+asyncpg://resq:resq@localhost:15439/s2",
        alias="S2_DATABASE_URL",
    )

    # Event bus
    event_bus_mode: Literal["kafka", "nats", "both", "null"] = Field(
        default="kafka", alias="S2_EVENT_BUS_MODE"
    )
    kafka_bootstrap: str = Field(default="localhost:19092", alias="S2_KAFKA_BOOTSTRAP_SERVERS")
    kafka_consume_topic: str = Field(default="triage.completed", alias="S2_KAFKA_CONSUME_TOPIC")
    kafka_publish_topic: str = Field(default="incidents.approved", alias="S2_KAFKA_PUBLISH_TOPIC")
    kafka_consumer_group: str = Field(
        default="s2-review-dashboard", alias="S2_KAFKA_CONSUMER_GROUP"
    )

    nats_url: str = Field(default="nats://localhost:14222", alias="S2_NATS_URL")
    nats_consume_subject: str = Field(default="triage.completed", alias="S2_NATS_CONSUME_SUBJECT")
    nats_publish_subject: str = Field(default="incidents.approved", alias="S2_NATS_PUBLISH_SUBJECT")

    # Upstream HTTP clients
    s1_base_url: str = Field(default="http://localhost:18001", alias="S2_S1_BASE_URL")
    s1_timeout_seconds: float = Field(default=5.0, alias="S2_S1_TIMEOUT_SECONDS")
    s9_base_url: str = Field(default="http://localhost:18009", alias="S2_S9_BASE_URL")
    s9_timeout_seconds: float = Field(default=5.0, alias="S2_S9_TIMEOUT_SECONDS")

    # SLA & backfill
    sla_seconds: int = Field(default=120, ge=1, alias="S2_SLA_SECONDS")
    sla_sweeper_enabled: bool = Field(default=True, alias="S2_SLA_SWEEPER_ENABLED")
    sla_sweeper_interval_seconds: float = Field(
        default=10.0, ge=0.1, alias="S2_SLA_SWEEPER_INTERVAL_SECONDS"
    )
    historical_cutoff_seconds: int = Field(default=300, ge=0, alias="S2_HISTORICAL_CUTOFF_SECONDS")

    # Transactional outbox & sweeper
    outbox_enabled: bool = Field(default=True, alias="S2_OUTBOX_ENABLED")
    outbox_poll_seconds: float = Field(default=5.0, alias="S2_OUTBOX_POLL_SECONDS")
    outbox_max_attempts: int = Field(default=10, alias="S2_OUTBOX_MAX_ATTEMPTS")
    outbox_backoff_seconds_raw: str = Field(default="1,2,4", alias="S2_OUTBOX_BACKOFF_SECONDS")
    outbox_batch_size: int = Field(default=50, alias="S2_OUTBOX_BATCH_SIZE")

    # Health degradation thresholds (seconds)
    health_degraded_outbox_age: int = Field(default=60, alias="S2_HEALTH_DEGRADED_OUTBOX_AGE")
    health_degraded_dlq_window: int = Field(default=300, alias="S2_HEALTH_DEGRADED_DLQ_WINDOW")

    @property
    def outbox_backoff_seconds(self) -> list[float]:
        return _parse_float_list(self.outbox_backoff_seconds_raw, [1.0, 2.0, 4.0])

    def resolved_cors_origins(self) -> list[str]:
        raw = self.cors_origins.strip()
        if raw:
            return [origin.strip() for origin in raw.split(",") if origin.strip()]
        if self.env.strip().lower() == "dev":
            return ["*"]
        raise ValueError("S2_CORS_ORIGINS must be set when S2_ENV is not 'dev'")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
