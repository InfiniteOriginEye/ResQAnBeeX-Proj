"""Application configuration loaded via Pydantic Settings (S9_* namespace)."""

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

    service_name: str = Field(default="s9-ai-triage", alias="S9_SERVICE_NAME")
    env: str = Field(default="dev", alias="S9_ENV")
    api_port: int = Field(default=8009, alias="S9_API_PORT")
    api_key: str = Field(default="dev-key-change-me", alias="S9_API_KEY")
    dlq_bulk_max: int = Field(default=200, ge=1, alias="S9_DLQ_BULK_MAX")
    cors_origins: str = Field(
        default="http://localhost:8000,http://localhost:18001,http://localhost:18009",
        alias="S9_CORS_ORIGINS",
    )
    database_url: str = Field(
        default="postgresql+asyncpg://resq:resq@localhost:15433/s9",
        alias="S9_DATABASE_URL",
    )

    # Event bus configuration (S9_* namespace, independent from S1)
    event_bus_mode: Literal["nats", "kafka", "both", "null"] = Field(
        default="kafka", alias="S9_EVENT_BUS_MODE"
    )
    kafka_bootstrap: str = Field(default="localhost:19092", alias="S9_KAFKA_BOOTSTRAP")
    kafka_consume_topic: str = Field(default="incidents.created", alias="S9_KAFKA_CONSUME_TOPIC")
    kafka_publish_topic: str = Field(default="triage.completed", alias="S9_KAFKA_PUBLISH_TOPIC")
    kafka_consumer_group: str = Field(default="s9-ai-triage", alias="S9_KAFKA_CONSUMER_GROUP")
    kafka_dlq_topic: str = Field(default="incidents.dlq", alias="S9_KAFKA_DLQ_TOPIC")

    nats_url: str = Field(default="nats://localhost:14222", alias="S9_NATS_URL")
    nats_consume_subject: str = Field(default="incident.created", alias="S9_NATS_CONSUME_SUBJECT")
    nats_publish_subject: str = Field(default="triage.completed", alias="S9_NATS_PUBLISH_SUBJECT")
    nats_dlq_subject: str = Field(default="incidents.dlq", alias="S9_NATS_DLQ_SUBJECT")

    # Transactional outbox & sweeper
    outbox_enabled: bool = Field(default=True, alias="S9_OUTBOX_ENABLED")
    outbox_poll_seconds: float = Field(default=5.0, alias="S9_OUTBOX_POLL_SECONDS")
    outbox_max_attempts: int = Field(default=10, alias="S9_OUTBOX_MAX_ATTEMPTS")
    outbox_backoff_seconds_raw: str = Field(default="1,2,4", alias="S9_OUTBOX_BACKOFF_SECONDS")
    outbox_batch_size: int = Field(default=50, alias="S9_OUTBOX_BATCH_SIZE")

    # Health degradation thresholds (seconds)
    health_degraded_outbox_age: int = Field(default=60, alias="S9_HEALTH_DEGRADED_OUTBOX_AGE")
    health_degraded_dlq_window: int = Field(default=300, alias="S9_HEALTH_DEGRADED_DLQ_WINDOW")

    # Triage rules path
    triage_rules_path: str = Field(
        default=str(SERVICE_ROOT / "config" / "triage_rules.yaml"),
        alias="S9_TRIAGE_RULES_PATH",
    )

    # ML triage classifier settings (Phase 15 + 23 versioning & drift)
    ml_enabled: bool = Field(default=True, alias="S9_ML_ENABLED")
    ml_model_path: str = Field(default="ml/model.joblib", alias="S9_ML_MODEL_PATH")
    ml_model_version: str = Field(default="", alias="S9_ML_MODEL_VERSION")
    ml_confidence_threshold: float = Field(default=0.6, alias="S9_ML_CONFIDENCE_THRESHOLD")
    ml_train_seed: int = Field(default=42, alias="S9_ML_TRAIN_SEED")
    ml_min_accuracy: float = Field(default=0.85, alias="S9_ML_MIN_ACCURACY")

    ml_drift_enabled: bool = Field(default=True, alias="S9_ML_DRIFT_ENABLED")
    ml_drift_interval_seconds: float = Field(
        default=300.0, ge=1.0, alias="S9_ML_DRIFT_INTERVAL_SECONDS"
    )
    ml_drift_window_hours: int = Field(default=24, ge=1, alias="S9_ML_DRIFT_WINDOW_HOURS")
    ml_drift_min_samples: int = Field(default=20, ge=1, alias="S9_ML_DRIFT_MIN_SAMPLES")
    ml_drift_distribution_threshold: float = Field(
        default=0.20, ge=0.0, le=1.0, alias="S9_ML_DRIFT_DISTRIBUTION_THRESHOLD"
    )
    ml_drift_confidence_drop_pct: float = Field(
        default=15.0, ge=0.0, le=100.0, alias="S9_ML_DRIFT_CONFIDENCE_DROP_PCT"
    )

    def resolved_ml_model_path(self) -> Path:
        raw = Path(self.ml_model_path)
        return raw if raw.is_absolute() else SERVICE_ROOT / raw

    @property
    def outbox_backoff_seconds(self) -> list[float]:
        raw = self.outbox_backoff_seconds_raw.strip().strip("[]")
        if not raw:
            return [1.0, 2.0, 4.0]
        return [float(part.strip()) for part in raw.split(",") if part.strip()]

    def resolved_cors_origins(self) -> list[str]:
        """Return allowed CORS origins; allow '*' only when S9_ENV=dev and unset."""
        raw = self.cors_origins.strip()
        if raw:
            return [origin.strip() for origin in raw.split(",") if origin.strip()]
        if self.env.strip().lower() == "dev":
            return ["*"]
        raise ValueError(
            "S9_CORS_ORIGINS must be set when S9_ENV is not 'dev' "
            "(comma-separated list of allowed origins)."
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
