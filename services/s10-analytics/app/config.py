"""Application configuration loaded via Pydantic Settings (`S10_*` namespace)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVICE_ROOT = Path(__file__).resolve().parent.parent

ALL_CONSUMED_TOPICS: tuple[str, ...] = (
    "incidents.created",
    "triage.completed",
    "dispatch.ready",
    "dispatch.blocked",
    "mission.assigned",
    "mission.started",
    "mission.completed",
    "mission.aborted",
    "mission.rejected",
)

DEFAULT_TOPICS_CSV = ",".join(ALL_CONSUMED_TOPICS)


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

    service_name: str = Field(default="s10-analytics", alias="S10_SERVICE_NAME")
    env: str = Field(default="dev", alias="S10_ENV")
    api_port: int = Field(default=8010, alias="S10_API_PORT")
    api_key: str = Field(default="dev-key-change-me", alias="S10_API_KEY")
    cors_origins: str = Field(
        default="http://localhost:8000,http://localhost:18010",
        alias="S10_CORS_ORIGINS",
    )
    database_url: str = Field(
        default="postgresql+asyncpg://resq:resq@localhost:15437/s10",
        alias="S10_DATABASE_URL",
    )

    # Event bus configuration
    event_bus_mode: Literal["kafka", "nats", "both", "null"] = Field(
        default="kafka", alias="S10_EVENT_BUS_MODE"
    )
    kafka_bootstrap: str = Field(default="localhost:19092", alias="S10_KAFKA_BOOTSTRAP_SERVERS")
    kafka_consume_topics_raw: str = Field(
        default=DEFAULT_TOPICS_CSV, alias="S10_KAFKA_CONSUME_TOPICS"
    )
    kafka_consumer_group: str = Field(default="s10-analytics", alias="S10_KAFKA_CONSUMER_GROUP")
    kafka_dlq_topic: str = Field(default="analytics.dlq", alias="S10_KAFKA_DLQ_TOPIC")

    nats_url: str = Field(default="nats://localhost:14222", alias="S10_NATS_URL")
    nats_consume_subjects_raw: str = Field(
        default=DEFAULT_TOPICS_CSV, alias="S10_NATS_CONSUME_SUBJECTS"
    )
    nats_durable_name: str = Field(default="s10-analytics", alias="S10_NATS_DURABLE_NAME")
    nats_dlq_subject: str = Field(default="analytics.dlq", alias="S10_NATS_DLQ_SUBJECT")

    # Rollup refresh settings
    rollup_refresh_enabled: bool = Field(default=True, alias="S10_ROLLUP_REFRESH_ENABLED")
    rollup_refresh_seconds: float = Field(default=300.0, ge=1.0, alias="S10_ROLLUP_REFRESH_SECONDS")
    rollup_lookback_days: int = Field(default=30, ge=1, alias="S10_ROLLUP_LOOKBACK_DAYS")
    health_degraded_refresh_age: int = Field(default=600, alias="S10_HEALTH_DEGRADED_REFRESH_AGE")
    dlq_bulk_max: int = Field(default=200, ge=1, alias="S10_DLQ_BULK_MAX")

    # S3 Swarm Command client
    s3_base_url: str = Field(default="http://s3-swarm-command:8003", alias="S10_S3_BASE_URL")
    s3_fetch_timeout_seconds: float = Field(default=5.0, alias="S10_S3_FETCH_TIMEOUT_SECONDS")
    s3_fetch_retries: int = Field(default=3, alias="S10_S3_FETCH_RETRIES")
    s3_fetch_backoff_seconds_raw: str = Field(default="1,2,4", alias="S10_S3_FETCH_BACKOFF_SECONDS")

    @property
    def kafka_consume_topics(self) -> list[str]:
        return _parse_csv(self.kafka_consume_topics_raw)

    @property
    def nats_consume_subjects(self) -> list[str]:
        return _parse_csv(self.nats_consume_subjects_raw)

    @property
    def s3_fetch_backoff_seconds(self) -> list[float]:
        return _parse_float_list(self.s3_fetch_backoff_seconds_raw, [1.0, 2.0, 4.0])

    def resolved_cors_origins(self) -> list[str]:
        raw = self.cors_origins.strip()
        if raw:
            return [origin.strip() for origin in raw.split(",") if origin.strip()]
        if self.env.strip().lower() == "dev":
            return ["*"]
        raise ValueError(
            "S10_CORS_ORIGINS must be set when S10_ENV is not 'dev' "
            "(comma-separated list of allowed origins)."
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
