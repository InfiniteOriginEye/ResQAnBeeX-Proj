"""Application configuration loaded via Pydantic Settings (`S3_*` namespace)."""

import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

import structlog
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = structlog.get_logger(__name__)

SERVICE_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_S6_RESOURCES_PATH = (
    SERVICE_ROOT.parent / "s6-emergency-integration" / "config" / "resources.yaml"
)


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

    service_name: str = Field(default="s3-swarm-command", alias="S3_SERVICE_NAME")
    env: str = Field(default="dev", alias="S3_ENV")
    api_port: int = Field(default=8003, alias="S3_API_PORT")
    api_key: str = Field(default="dev-key-change-me", alias="S3_API_KEY")
    cors_origins: str = Field(
        default="http://localhost:8000,http://localhost:18001,http://localhost:18003",
        alias="S3_CORS_ORIGINS",
    )
    database_url: str = Field(
        default="postgresql+asyncpg://resq:resq@localhost:15435/s3",
        alias="S3_DATABASE_URL",
    )

    # Event bus configuration
    event_bus_mode: Literal["kafka", "nats", "both", "null"] = Field(
        default="kafka", alias="S3_EVENT_BUS_MODE"
    )
    kafka_bootstrap: str = Field(default="localhost:19092", alias="S3_KAFKA_BOOTSTRAP_SERVERS")
    kafka_consume_topic: str = Field(default="dispatch.ready", alias="S3_KAFKA_CONSUME_TOPIC")
    kafka_publish_topic_assigned: str = Field(
        default="mission.assigned", alias="S3_KAFKA_PUBLISH_TOPIC_ASSIGNED"
    )
    kafka_publish_topic_rejected: str = Field(
        default="mission.rejected", alias="S3_KAFKA_PUBLISH_TOPIC_REJECTED"
    )
    kafka_publish_topic_fleet_state: str = Field(
        default="fleet.state", alias="S3_KAFKA_PUBLISH_TOPIC_FLEET_STATE"
    )
    kafka_publish_topic_mission_completed: str = Field(
        default="mission.completed", alias="S3_KAFKA_PUBLISH_TOPIC_MISSION_COMPLETED"
    )
    kafka_publish_topic_mission_aborted: str = Field(
        default="mission.aborted", alias="S3_KAFKA_PUBLISH_TOPIC_MISSION_ABORTED"
    )
    kafka_publish_topic_mission_started: str = Field(
        default="mission.started", alias="S3_KAFKA_PUBLISH_TOPIC_MISSION_STARTED"
    )
    kafka_consumer_group: str = Field(default="s3-swarm-command", alias="S3_KAFKA_CONSUMER_GROUP")
    kafka_dlq_topic: str = Field(default="dispatch.dlq", alias="S3_KAFKA_DLQ_TOPIC")

    nats_url: str = Field(default="nats://localhost:14222", alias="S3_NATS_URL")
    nats_consume_subject: str = Field(default="dispatch.ready", alias="S3_NATS_CONSUME_SUBJECT")
    nats_publish_subject_assigned: str = Field(
        default="mission.assigned", alias="S3_NATS_PUBLISH_SUBJECT_ASSIGNED"
    )
    nats_publish_subject_rejected: str = Field(
        default="mission.rejected", alias="S3_NATS_PUBLISH_SUBJECT_REJECTED"
    )
    nats_publish_subject_fleet_state: str = Field(
        default="fleet.state", alias="S3_NATS_PUBLISH_SUBJECT_FLEET_STATE"
    )
    nats_publish_subject_mission_completed: str = Field(
        default="mission.completed", alias="S3_NATS_PUBLISH_SUBJECT_MISSION_COMPLETED"
    )
    nats_publish_subject_mission_aborted: str = Field(
        default="mission.aborted", alias="S3_NATS_PUBLISH_SUBJECT_MISSION_ABORTED"
    )
    nats_publish_subject_mission_started: str = Field(
        default="mission.started", alias="S3_NATS_PUBLISH_SUBJECT_MISSION_STARTED"
    )
    nats_dlq_subject: str = Field(default="dispatch.dlq", alias="S3_NATS_DLQ_SUBJECT")

    # Transactional outbox & sweeper
    outbox_enabled: bool = Field(default=True, alias="S3_OUTBOX_ENABLED")
    outbox_poll_seconds: float = Field(default=5.0, alias="S3_OUTBOX_POLL_SECONDS")
    outbox_max_attempts: int = Field(default=10, alias="S3_OUTBOX_MAX_ATTEMPTS")
    outbox_backoff_seconds_raw: str = Field(default="1,2,4", alias="S3_OUTBOX_BACKOFF_SECONDS")
    outbox_batch_size: int = Field(default=50, alias="S3_OUTBOX_BATCH_SIZE")

    # Health degradation thresholds (seconds)
    health_degraded_outbox_age: int = Field(default=60, alias="S3_HEALTH_DEGRADED_OUTBOX_AGE")
    health_degraded_dlq_window: int = Field(default=300, alias="S3_HEALTH_DEGRADED_DLQ_WINDOW")

    # S1 Incident Intake client
    s1_base_url: str = Field(default="http://localhost:18001", alias="S3_S1_BASE_URL")
    s1_fetch_timeout_seconds: float = Field(default=5.0, alias="S3_S1_FETCH_TIMEOUT_SECONDS")
    s1_fetch_retries: int = Field(default=3, alias="S3_S1_FETCH_RETRIES")
    s1_fetch_backoff_seconds_raw: str = Field(default="1,2,4", alias="S3_S1_FETCH_BACKOFF_SECONDS")

    # Fleet registry & strict primary subtype allocation policy (Phase 6)
    bases_yaml_path: str = Field(
        default=str(SERVICE_ROOT / "config" / "bases.yaml"),
        alias="S3_BASES_YAML_PATH",
    )
    s6_resources_yaml_path: str = Field(
        default=str(DEFAULT_S6_RESOURCES_PATH),
        alias="S3_S6_RESOURCES_YAML_PATH",
    )
    primary_drone_subtype: str = Field(default="quadcopter", alias="S3_PRIMARY_DRONE_SUBTYPE")
    primary_personnel_subtype: str = Field(default="medic", alias="S3_PRIMARY_PERSONNEL_SUBTYPE")

    # Unit speeds (m/s) for ETA computation
    drone_speed_quadcopter_mps: float = Field(default=15.0, alias="S3_DRONE_SPEED_QUADCOPTER_MPS")
    drone_speed_heavy_lift_mps: float = Field(default=8.0, alias="S3_DRONE_SPEED_HEAVY_LIFT_MPS")
    personnel_speed_mps: float = Field(default=12.0, alias="S3_PERSONNEL_SPEED_MPS")
    equipment_speed_mps: float = Field(default=10.0, alias="S3_EQUIPMENT_SPEED_MPS")
    default_speed_mps: float = Field(default=10.0, alias="S3_DEFAULT_SPEED_MPS")

    # Concurrency controls
    reservation_retries: int = Field(default=3, alias="S3_RESERVATION_RETRIES")
    max_unit_index: int = Field(default=1000, alias="S3_MAX_UNIT_INDEX")

    # Mission auto-timeout sweeper (Phase 10)
    mission_timeout_minutes: int = Field(
        default=120,
        gt=0,
        alias="S3_MISSION_TIMEOUT_MINUTES",
    )
    timeout_sweeper_enabled: bool = Field(
        default=True,
        alias="S3_TIMEOUT_SWEEPER_ENABLED",
    )
    timeout_sweeper_poll_seconds: float = Field(
        default=60.0,
        ge=1.0,
        alias="S3_TIMEOUT_SWEEPER_POLL_SECONDS",
    )
    timeout_sweeper_batch_size: int = Field(
        default=50,
        ge=1,
        alias="S3_TIMEOUT_SWEEPER_BATCH_SIZE",
    )
    timeout_sweeper_dry_run: bool = Field(
        default=False,
        alias="S3_TIMEOUT_SWEEPER_DRY_RUN",
    )
    max_extend_minutes: int = Field(
        default=1440,
        gt=0,
        alias="S3_MAX_EXTEND_MINUTES",
    )
    dlq_bulk_max: int = Field(default=200, ge=1, alias="S3_DLQ_BULK_MAX")

    # Fleet spillover policy (Phase 18)
    spillover_enabled: bool = Field(default=True, alias="S3_SPILLOVER_ENABLED")
    spillover_chains_raw: str = Field(
        default=(
            '{"drone": ["quadcopter", "heavy_lift"], '
            '"personnel": ["medic", "rescue_worker", "hazmat"]}'
        ),
        alias="S3_SPILLOVER_CHAINS",
    )
    spillover_max_chain_length: int = Field(
        default=5,
        ge=1,
        alias="S3_SPILLOVER_MAX_CHAIN_LENGTH",
    )

    def resolved_spillover_chains(self) -> dict[str, list[str]]:
        """Parse and validate S3_SPILLOVER_CHAINS JSON against max length & primary subtypes."""
        try:
            raw = json.loads(self.spillover_chains_raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid S3_SPILLOVER_CHAINS JSON: {exc}") from exc
        if not isinstance(raw, dict):
            raise ValueError("S3_SPILLOVER_CHAINS must be a JSON object mapping unit_type to list")

        chains: dict[str, list[str]] = {}
        for unit_type, subtypes in raw.items():
            ut = str(unit_type).strip().lower()
            if not isinstance(subtypes, list) or not all(
                isinstance(s, str) and s.strip() for s in subtypes
            ):
                raise ValueError(
                    f"S3_SPILLOVER_CHAINS['{ut}'] must be a list of non-empty subtype strings"
                )
            cleaned = [s.strip() for s in subtypes]
            if len(cleaned) > self.spillover_max_chain_length:
                raise ValueError(
                    f"Spillover chain for '{ut}' exceeds S3_SPILLOVER_MAX_CHAIN_LENGTH="
                    f"{self.spillover_max_chain_length} (got {len(cleaned)})"
                )
            chains[ut] = cleaned

        # Enforce consistency with S3_PRIMARY_*_SUBTYPE when chains are explicitly configured
        if "drone" in chains and chains["drone"]:
            if chains["drone"][0] != self.primary_drone_subtype:
                raise ValueError(
                    f"S3_SPILLOVER_CHAINS['drone'][0] ('{chains['drone'][0]}') must match "
                    f"S3_PRIMARY_DRONE_SUBTYPE ('{self.primary_drone_subtype}')"
                )
        else:
            chains["drone"] = [self.primary_drone_subtype]

        if "personnel" in chains and chains["personnel"]:
            if chains["personnel"][0] != self.primary_personnel_subtype:
                raise ValueError(
                    f"S3_SPILLOVER_CHAINS['personnel'][0] ('{chains['personnel'][0]}') must match "
                    f"S3_PRIMARY_PERSONNEL_SUBTYPE ('{self.primary_personnel_subtype}')"
                )
        else:
            chains["personnel"] = [self.primary_personnel_subtype]

        return chains

    def validate_spillover_against_registry(self, registry) -> dict[str, list[str]]:
        """Validate spillover chains at startup; warn on missing subtypes across all bases."""
        chains = self.resolved_spillover_chains()
        known_types: set[str] = {"drone", "personnel", "equipment"}
        for base in registry.bases:
            known_types.update(base.fleet.keys())

        for ut, subtypes in chains.items():
            if ut not in known_types:
                logger.warning("s3.spillover.unknown_unit_type", unit_type=ut)
            for sub in subtypes:
                if not any(registry.has_subtype(b.id, ut, sub) for b in registry.bases):
                    logger.warning(
                        "s3.spillover.subtype_missing_in_all_bases",
                        unit_type=ut,
                        unit_subtype=sub,
                    )
        return chains

    @property
    def outbox_backoff_seconds(self) -> list[float]:
        return _parse_float_list(self.outbox_backoff_seconds_raw, [1.0, 2.0, 4.0])

    @property
    def s1_fetch_backoff_seconds(self) -> list[float]:
        return _parse_float_list(self.s1_fetch_backoff_seconds_raw, [1.0, 2.0, 4.0])

    def resolved_cors_origins(self) -> list[str]:
        raw = self.cors_origins.strip()
        if raw:
            return [origin.strip() for origin in raw.split(",") if origin.strip()]
        if self.env.strip().lower() == "dev":
            return ["*"]
        raise ValueError(
            "S3_CORS_ORIGINS must be set when S3_ENV is not 'dev' "
            "(comma-separated list of allowed origins)."
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
