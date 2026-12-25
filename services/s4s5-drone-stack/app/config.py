"""Application configuration loaded via Pydantic Settings (`S45_*` namespace)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVICE_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_CONSUME_TOPICS = "mission.started,drone.telemetry"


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

    service_name: str = Field(default="s4s5-drone-stack", alias="S45_SERVICE_NAME")
    env: str = Field(default="dev", alias="S45_ENV")
    api_port: int = Field(default=8004, alias="S45_API_PORT")
    api_key: str = Field(default="dev-key-change-me", alias="S45_API_KEY")
    cors_origins: str = Field(
        default="http://localhost:8000,http://localhost:18004",
        alias="S45_CORS_ORIGINS",
    )
    database_url: str = Field(
        default="postgresql+asyncpg://resq:resq@localhost:15438/s4s5",
        alias="S45_DATABASE_URL",
    )

    # Event bus settings
    event_bus_mode: Literal["kafka", "nats", "both", "null"] = Field(
        default="kafka", alias="S45_EVENT_BUS_MODE"
    )
    kafka_bootstrap: str = Field(default="localhost:19092", alias="S45_KAFKA_BOOTSTRAP_SERVERS")
    kafka_consume_topics_raw: str = Field(
        default=DEFAULT_CONSUME_TOPICS, alias="S45_KAFKA_CONSUME_TOPICS"
    )
    kafka_consumer_group: str = Field(default="s4s5-drone-stack", alias="S45_KAFKA_CONSUMER_GROUP")
    kafka_publish_topic_telemetry: str = Field(
        default="drone.telemetry", alias="S45_KAFKA_PUBLISH_TOPIC_TELEMETRY"
    )
    kafka_publish_topic_progress: str = Field(
        default="mission.progress", alias="S45_KAFKA_PUBLISH_TOPIC_PROGRESS"
    )

    nats_url: str = Field(default="nats://localhost:14222", alias="S45_NATS_URL")
    nats_consume_subjects_raw: str = Field(
        default=DEFAULT_CONSUME_TOPICS, alias="S45_NATS_CONSUME_SUBJECTS"
    )
    nats_durable_name: str = Field(default="s4s5-drone-stack", alias="S45_NATS_DURABLE_NAME")
    nats_publish_subject_telemetry: str = Field(
        default="drone.telemetry", alias="S45_NATS_PUBLISH_SUBJECT_TELEMETRY"
    )
    nats_publish_subject_progress: str = Field(
        default="mission.progress", alias="S45_NATS_PUBLISH_SUBJECT_PROGRESS"
    )

    # S3 Swarm Command client (auto-complete + manual dispatch check)
    s3_base_url: str = Field(default="http://s3-swarm-command:8003", alias="S45_S3_BASE_URL")
    s3_api_key: str = Field(default="dev-key-change-me", alias="S45_S3_API_KEY")
    s3_fetch_timeout_seconds: float = Field(default=5.0, alias="S45_S3_FETCH_TIMEOUT_SECONDS")
    s3_fetch_retries: int = Field(default=3, alias="S45_S3_FETCH_RETRIES")
    s3_fetch_backoff_seconds_raw: str = Field(default="1,2,4", alias="S45_S3_FETCH_BACKOFF_SECONDS")

    # Telemetry & Command behavior
    auto_complete_on_arrival: bool = Field(default=True, alias="S45_AUTO_COMPLETE_ON_ARRIVAL")
    auto_register_on_unknown: bool = Field(default=True, alias="S45_AUTO_REGISTER_ON_UNKNOWN")
    arrival_distance_meters: float = Field(
        default=50.0, ge=1.0, alias="S45_ARRIVAL_DISTANCE_METERS"
    )
    progress_throttle_seconds: float = Field(
        default=10.0, ge=0.0, alias="S45_PROGRESS_THROTTLE_SECONDS"
    )
    health_degraded_dlq_window: int = Field(default=300, alias="S45_HEALTH_DEGRADED_DLQ_WINDOW")
    background_consumers_enabled: bool = Field(
        default=True, alias="S45_BACKGROUND_CONSUMERS_ENABLED"
    )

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
            "S45_CORS_ORIGINS must be set when S45_ENV is not 'dev' "
            "(comma-separated list of allowed origins)."
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
