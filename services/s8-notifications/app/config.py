"""Application configuration loaded via Pydantic Settings (`S8_*` namespace)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVICE_ROOT = Path(__file__).resolve().parent.parent

KNOWN_EVENT_TYPES: tuple[str, ...] = (
    "mission.assigned",
    "mission.started",
    "mission.completed",
    "mission.aborted",
    "mission.rejected",
)

DEFAULT_TOPICS_CSV = ",".join(KNOWN_EVENT_TYPES)
DEFAULT_BACKOFF_CSV = "1,2,4,8,16,30,60,120,300"


def _parse_csv(raw: str) -> list[str]:
    return [part.strip() for part in raw.split(",") if part.strip()]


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

    service_name: str = Field(default="s8-notifications", alias="S8_SERVICE_NAME")
    env: str = Field(default="dev", alias="S8_ENV")
    api_port: int = Field(default=8008, alias="S8_API_PORT")
    api_key: str = Field(default="dev-key-change-me", alias="S8_API_KEY")
    cors_origins: str = Field(
        default="http://localhost:8000,http://localhost:18001,http://localhost:18008",
        alias="S8_CORS_ORIGINS",
    )
    database_url: str = Field(
        default="postgresql+asyncpg://resq:resq@localhost:15436/s8",
        alias="S8_DATABASE_URL",
    )

    # Event bus configuration
    event_bus_mode: Literal["kafka", "nats", "both", "null"] = Field(
        default="kafka", alias="S8_EVENT_BUS_MODE"
    )
    kafka_bootstrap: str = Field(default="localhost:19092", alias="S8_KAFKA_BOOTSTRAP_SERVERS")
    kafka_consume_topics_raw: str = Field(
        default=DEFAULT_TOPICS_CSV, alias="S8_KAFKA_CONSUME_TOPICS"
    )
    kafka_consumer_group: str = Field(default="s8-notifications", alias="S8_KAFKA_CONSUMER_GROUP")
    kafka_dlq_topic: str = Field(default="notifications.dlq", alias="S8_KAFKA_DLQ_TOPIC")

    nats_url: str = Field(default="nats://localhost:14222", alias="S8_NATS_URL")
    nats_consume_subjects_raw: str = Field(
        default=DEFAULT_TOPICS_CSV, alias="S8_NATS_CONSUME_SUBJECTS"
    )
    nats_durable_name: str = Field(default="s8-notifications", alias="S8_NATS_DURABLE_NAME")
    nats_dlq_subject: str = Field(default="notifications.dlq", alias="S8_NATS_DLQ_SUBJECT")

    # Delivery sweeper & retry policy
    delivery_enabled: bool = Field(default=True, alias="S8_DELIVERY_ENABLED")
    delivery_poll_seconds: float = Field(default=5.0, ge=0.1, alias="S8_DELIVERY_POLL_SECONDS")
    delivery_max_attempts: int = Field(default=10, ge=1, alias="S8_DELIVERY_MAX_ATTEMPTS")
    delivery_backoff_seconds_raw: str = Field(
        default=DEFAULT_BACKOFF_CSV, alias="S8_DELIVERY_BACKOFF_SECONDS"
    )
    delivery_timeout_seconds: float = Field(
        default=10.0, gt=0.0, alias="S8_DELIVERY_TIMEOUT_SECONDS"
    )
    delivery_batch_size: int = Field(default=50, ge=1, alias="S8_DELIVERY_BATCH_SIZE")

    # Subscription & concurrency limits
    max_subscriptions: int = Field(default=100, ge=1, alias="S8_MAX_SUBSCRIPTIONS")
    max_concurrent_deliveries: int = Field(default=10, ge=1, alias="S8_MAX_CONCURRENT_DELIVERIES")
    dlq_bulk_max: int = Field(default=200, ge=1, alias="S8_DLQ_BULK_MAX")

    # Health degradation thresholds (seconds)
    health_degraded_delivery_age: int = Field(default=300, alias="S8_HEALTH_DEGRADED_DELIVERY_AGE")
    health_degraded_dlq_window: int = Field(default=300, alias="S8_HEALTH_DEGRADED_DLQ_WINDOW")

    @property
    def kafka_consume_topics(self) -> list[str]:
        return _parse_csv(self.kafka_consume_topics_raw)

    @property
    def nats_consume_subjects(self) -> list[str]:
        return _parse_csv(self.nats_consume_subjects_raw)

    @property
    def delivery_backoff_seconds(self) -> list[float]:
        return _parse_float_list(
            self.delivery_backoff_seconds_raw,
            [1.0, 2.0, 4.0, 8.0, 16.0, 30.0, 60.0, 120.0, 300.0],
        )

    def resolved_cors_origins(self) -> list[str]:
        raw = self.cors_origins.strip()
        if raw:
            return [origin.strip() for origin in raw.split(",") if origin.strip()]
        if self.env.strip().lower() == "dev":
            return ["*"]
        raise ValueError(
            "S8_CORS_ORIGINS must be set when S8_ENV is not 'dev' "
            "(comma-separated list of allowed origins)."
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
