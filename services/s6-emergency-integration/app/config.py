"""Application configuration loaded via Pydantic Settings (`S6_*` namespace)."""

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

    service_name: str = Field(default="s6-emergency-integration", alias="S6_SERVICE_NAME")
    env: str = Field(default="dev", alias="S6_ENV")
    api_port: int = Field(default=8006, alias="S6_API_PORT")
    api_key: str = Field(default="dev-key-change-me", alias="S6_API_KEY")
    dlq_bulk_max: int = Field(default=200, ge=1, alias="S6_DLQ_BULK_MAX")
    cors_origins: str = Field(
        default="http://localhost:8000,http://localhost:18001,http://localhost:18006",
        alias="S6_CORS_ORIGINS",
    )
    database_url: str = Field(
        default="postgresql+asyncpg://resq:resq@localhost:15434/s6",
        alias="S6_DATABASE_URL",
    )

    # Event bus configuration
    approval_required: bool = Field(default=True, alias="S6_APPROVAL_REQUIRED")
    event_bus_mode: Literal["kafka", "nats", "both", "null"] = Field(
        default="kafka", alias="S6_EVENT_BUS_MODE"
    )
    kafka_bootstrap: str = Field(default="localhost:19092", alias="S6_KAFKA_BOOTSTRAP_SERVERS")
    kafka_consume_topic: str = Field(default="incidents.approved", alias="S6_KAFKA_CONSUME_TOPIC")
    kafka_publish_topic_ready: str = Field(
        default="dispatch.ready", alias="S6_KAFKA_PUBLISH_TOPIC_READY"
    )
    kafka_publish_topic_blocked: str = Field(
        default="dispatch.blocked", alias="S6_KAFKA_PUBLISH_TOPIC_BLOCKED"
    )
    kafka_consumer_group: str = Field(
        default="s6-emergency-integration", alias="S6_KAFKA_CONSUMER_GROUP"
    )
    kafka_dlq_topic: str = Field(default="triage.dlq", alias="S6_KAFKA_DLQ_TOPIC")
    kafka_consume_topic_fleet_state: str = Field(
        default="fleet.state", alias="S6_KAFKA_CONSUME_TOPIC_FLEET_STATE"
    )
    kafka_consumer_group_fleet_state: str = Field(
        default="s6-fleet-sync", alias="S6_KAFKA_CONSUMER_GROUP_FLEET_STATE"
    )

    nats_url: str = Field(default="nats://localhost:14222", alias="S6_NATS_URL")
    nats_consume_subject: str = Field(default="incidents.approved", alias="S6_NATS_CONSUME_SUBJECT")
    nats_publish_subject_ready: str = Field(
        default="dispatch.ready", alias="S6_NATS_PUBLISH_SUBJECT_READY"
    )
    nats_publish_subject_blocked: str = Field(
        default="dispatch.blocked", alias="S6_NATS_PUBLISH_SUBJECT_BLOCKED"
    )
    nats_dlq_subject: str = Field(default="triage.dlq", alias="S6_NATS_DLQ_SUBJECT")
    nats_consume_subject_fleet_state: str = Field(
        default="fleet.state", alias="S6_NATS_CONSUME_SUBJECT_FLEET_STATE"
    )
    nats_durable_name_fleet_state: str = Field(
        default="s6-fleet-sync", alias="S6_NATS_DURABLE_NAME_FLEET_STATE"
    )

    # Transactional outbox & sweeper
    outbox_enabled: bool = Field(default=True, alias="S6_OUTBOX_ENABLED")
    outbox_poll_seconds: float = Field(default=5.0, alias="S6_OUTBOX_POLL_SECONDS")
    outbox_max_attempts: int = Field(default=10, alias="S6_OUTBOX_MAX_ATTEMPTS")
    outbox_backoff_seconds_raw: str = Field(default="1,2,4", alias="S6_OUTBOX_BACKOFF_SECONDS")
    outbox_batch_size: int = Field(default=50, alias="S6_OUTBOX_BATCH_SIZE")

    # Health degradation thresholds (seconds)
    health_degraded_outbox_age: int = Field(default=60, alias="S6_HEALTH_DEGRADED_OUTBOX_AGE")
    health_degraded_dlq_window: int = Field(default=300, alias="S6_HEALTH_DEGRADED_DLQ_WINDOW")

    # S1 Incident Intake HTTP client
    s1_base_url: str = Field(default="http://localhost:18001", alias="S6_S1_BASE_URL")
    s1_fetch_timeout_seconds: float = Field(default=5.0, alias="S6_S1_FETCH_TIMEOUT_SECONDS")
    s1_fetch_retries: int = Field(default=3, alias="S6_S1_FETCH_RETRIES")
    s1_fetch_backoff_seconds_raw: str = Field(default="1,2,4", alias="S6_S1_FETCH_BACKOFF_SECONDS")

    # S3 Swarm Command bootstrap sync client (Phase 11)
    fleet_sync_enabled: bool = Field(default=True, alias="S6_FLEET_SYNC_ENABLED")
    fleet_sync_interval_seconds: float = Field(
        default=300.0,
        ge=1.0,
        alias="S6_FLEET_SYNC_INTERVAL_SECONDS",
    )
    s3_base_url: str = Field(default="http://s3-swarm-command:8003", alias="S6_S3_BASE_URL")
    s3_fetch_timeout_seconds: float = Field(default=5.0, alias="S6_S3_FETCH_TIMEOUT_SECONDS")
    s3_fetch_retries: int = Field(default=3, alias="S6_S3_FETCH_RETRIES")
    s3_fetch_backoff_seconds_raw: str = Field(default="1,2,4", alias="S6_S3_FETCH_BACKOFF_SECONDS")

    # Data sources (memory | http; http is a stub in Phase 5)
    resource_source_mode: Literal["memory", "http"] = Field(
        default="memory", alias="S6_RESOURCE_SOURCE_MODE"
    )
    hazard_source_mode: Literal["memory", "http"] = Field(
        default="memory", alias="S6_HAZARD_SOURCE_MODE"
    )
    resources_yaml_path: str = Field(
        default=str(SERVICE_ROOT / "config" / "resources.yaml"),
        alias="S6_RESOURCES_YAML_PATH",
    )
    hazards_yaml_path: str = Field(
        default=str(SERVICE_ROOT / "config" / "hazards.yaml"),
        alias="S6_HAZARDS_YAML_PATH",
    )

    # Evaluator distance thresholds (km)
    max_base_distance_km: float = Field(default=50.0, alias="S6_MAX_BASE_DISTANCE_KM")
    max_hazard_distance_km: float = Field(default=10.0, alias="S6_MAX_HAZARD_DISTANCE_KM")

    # Config drift detection (Phase 19)
    config_drift_enabled: bool = Field(default=True, alias="S6_CONFIG_DRIFT_ENABLED")
    config_drift_interval_seconds: float = Field(
        default=300.0, ge=1.0, alias="S6_CONFIG_DRIFT_INTERVAL_SECONDS"
    )
    config_drift_grace_seconds: float = Field(
        default=300.0, ge=0.0, alias="S6_CONFIG_DRIFT_GRACE_SECONDS"
    )

    @property
    def outbox_backoff_seconds(self) -> list[float]:
        return _parse_float_list(self.outbox_backoff_seconds_raw, [1.0, 2.0, 4.0])

    @property
    def s1_fetch_backoff_seconds(self) -> list[float]:
        return _parse_float_list(self.s1_fetch_backoff_seconds_raw, [1.0, 2.0, 4.0])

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
            "S6_CORS_ORIGINS must be set when S6_ENV is not 'dev' "
            "(comma-separated list of allowed origins)."
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
