"""Fail-fast bases.yaml registry loader, primary-subtype check, and S6 mismatch warning."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import structlog
import yaml

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class BaseInfo:
    id: str
    name: str
    latitude: float
    longitude: float
    fleet: dict[str, dict[str, int]]


class FleetRegistry:
    """Read-only in-memory registry of base coordinates and per-subtype fleet capacities."""

    def __init__(self, bases: dict[str, BaseInfo]) -> None:
        self._bases = bases

    @property
    def bases(self) -> list[BaseInfo]:
        return list(self._bases.values())

    def all_bases(self) -> list[BaseInfo]:
        """Return all configured bases sorted deterministically by base_id ascending."""
        return [self._bases[base_id] for base_id in sorted(self._bases.keys())]

    @property
    def base_count(self) -> int:
        return len(self._bases)

    def get(self, base_id: str) -> BaseInfo | None:
        return self._bases.get(base_id)

    def has_subtype(self, base_id: str, unit_type: str, unit_subtype: str) -> bool:
        base = self._bases.get(base_id)
        if base is None:
            return False
        return unit_subtype in base.fleet.get(unit_type, {})

    def capacity(self, base_id: str, unit_type: str, unit_subtype: str) -> int:
        base = self._bases.get(base_id)
        if base is None:
            return 0
        return int(base.fleet.get(unit_type, {}).get(unit_subtype, 0))

    def total_units_by_type(self) -> dict[str, int]:
        totals: dict[str, int] = {}
        for base in self._bases.values():
            for unit_type, subtypes in base.fleet.items():
                totals[unit_type] = totals.get(unit_type, 0) + sum(subtypes.values())
        return totals

    def total_units(self) -> int:
        return sum(self.total_units_by_type().values())

    def validate_primary_subtypes(
        self,
        primary_drone_subtype: str,
        primary_personnel_subtype: str,
    ) -> None:
        """Fail fast at startup if any base lacks a configured primary subtype (> 0)."""
        for base in self._bases.values():
            drone_cap = self.capacity(base.id, "drone", primary_drone_subtype)
            if drone_cap <= 0:
                raise ValueError(
                    f"Base '{base.id}' is missing required primary drone subtype "
                    f"'{primary_drone_subtype}' (capacity must be > 0)"
                )
            personnel_cap = self.capacity(base.id, "personnel", primary_personnel_subtype)
            if personnel_cap <= 0:
                raise ValueError(
                    f"Base '{base.id}' is missing required primary personnel subtype "
                    f"'{primary_personnel_subtype}' (capacity must be > 0)"
                )


def load_bases_registry(path: str | Path) -> FleetRegistry:
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"bases.yaml not found: {file_path}")
    try:
        data = yaml.safe_load(file_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"Malformed bases.yaml: {exc}") from exc

    if not isinstance(data, dict) or not isinstance(data.get("bases"), list) or not data["bases"]:
        raise ValueError("bases.yaml must contain a non-empty 'bases' list")

    bases: dict[str, BaseInfo] = {}
    for raw in data["bases"]:
        if not isinstance(raw, dict):
            raise ValueError("Each base entry in bases.yaml must be a mapping")
        try:
            base_id = str(raw["id"]).strip()
            name = str(raw["name"]).strip()
            lat = float(raw["latitude"])
            lon = float(raw["longitude"])
            raw_fleet = raw["fleet"]
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Invalid base entry in bases.yaml: {exc}") from exc

        if not isinstance(raw_fleet, dict):
            raise ValueError(f"Base '{base_id}' fleet must be a mapping")

        fleet: dict[str, dict[str, int]] = {}
        for unit_type, subtypes in raw_fleet.items():
            if not isinstance(subtypes, dict):
                raise ValueError(f"Base '{base_id}' fleet.{unit_type} must be a mapping")
            fleet[str(unit_type).strip().lower()] = {
                str(sub).strip(): int(qty) for sub, qty in subtypes.items()
            }

        bases[base_id] = BaseInfo(
            id=base_id,
            name=name,
            latitude=lat,
            longitude=lon,
            fleet=fleet,
        )

    return FleetRegistry(bases)


def warn_on_s6_mismatch(registry: FleetRegistry, s6_resources_path: str | Path) -> list[str]:
    """Compare S3 capacities against S6's resources.yaml; log warnings only (do not fail)."""
    path = Path(s6_resources_path)
    warnings: list[str] = []
    if not path.exists():
        logger.warning("s3.bases.s6_file_missing", path=str(path))
        return warnings

    try:
        data: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("s3.bases.s6_read_failed", path=str(path), error=str(exc))
        return warnings

    for base in data.get("bases", []) if isinstance(data, dict) else []:
        base_id = str(base.get("id", ""))
        for item in base.get("resources", []):
            if str(item.get("availability", "available")).lower() != "available":
                continue
            utype = str(item.get("type", "")).strip().lower()
            usub = str(item.get("subtype", "")).strip()
            s6_qty = int(item.get("quantity", 0))
            s3_qty = registry.capacity(base_id, utype, usub)
            if s3_qty < s6_qty:
                msg = (
                    f"S3 capacity drift for {base_id}:{utype}:{usub} "
                    f"(s3={s3_qty} < s6={s6_qty})"
                )
                warnings.append(msg)
                logger.warning(
                    "s3.bases.capacity_mismatch",
                    base_id=base_id,
                    unit_type=utype,
                    unit_subtype=usub,
                    s3_capacity=s3_qty,
                    s6_capacity=s6_qty,
                )
    return warnings
