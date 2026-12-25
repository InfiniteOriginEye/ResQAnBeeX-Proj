"""Idempotent fail-fast YAML loader and DB seeder for resources.yaml and hazards.yaml."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Hazard, Resource, deterministic_resource_id


def _parse_dt(value: Any, field_name: str) -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    raise ValueError(f"Invalid datetime for '{field_name}': {value!r}")


def load_resources_yaml(path: str | Path) -> list[dict[str, Any]]:
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"Resources seed YAML not found: {file_path}")
    try:
        data = yaml.safe_load(file_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"Malformed resources YAML: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("bases"), list) or not data["bases"]:
        raise ValueError("resources.yaml must contain a non-empty 'bases' list")
    return data["bases"]


def load_hazards_yaml(path: str | Path) -> list[dict[str, Any]]:
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"Hazards seed YAML not found: {file_path}")
    try:
        data = yaml.safe_load(file_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"Malformed hazards YAML: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("hazards"), list):
        raise ValueError("hazards.yaml must contain a 'hazards' list")
    return data["hazards"]


async def seed_from_yaml(
    session: AsyncSession,
    resources_path: str | Path,
    hazards_path: str | Path,
) -> tuple[int, int]:
    """Validate and idempotently upsert resources and hazards from YAML files."""
    bases = load_resources_yaml(resources_path)
    hazards = load_hazards_yaml(hazards_path)
    now = datetime.now(UTC)

    resource_count = 0
    for base in bases:
        if not isinstance(base, dict):
            raise ValueError("Each base entry in resources.yaml must be a mapping")
        base_id = str(base["id"])
        base_name = str(base["name"])
        lat = float(base["latitude"])
        lon = float(base["longitude"])
        raw_resources = base.get("resources", [])
        if not isinstance(raw_resources, list):
            raise ValueError(f"Base '{base_id}' resources must be a list")

        for item in raw_resources:
            rtype = str(item["type"]).strip().lower()
            rsubtype = str(item["subtype"]).strip()
            qty = int(item["quantity"])
            avail = str(item.get("availability", "available")).strip().lower()
            rid = deterministic_resource_id(base_id, rtype, rsubtype)

            existing = await session.get(Resource, rid)
            if existing is None:
                session.add(
                    Resource(
                        id=rid,
                        base_id=base_id,
                        base_name=base_name,
                        latitude=lat,
                        longitude=lon,
                        resource_type=rtype,
                        resource_subtype=rsubtype,
                        quantity=qty,
                        availability=avail,
                        created_at=now,
                        updated_at=now,
                    )
                )
            else:
                existing.base_name = base_name
                existing.latitude = lat
                existing.longitude = lon
                existing.quantity = qty
                existing.availability = avail
                existing.updated_at = now
            resource_count += 1

    hazard_count = 0
    for hz in hazards:
        if not isinstance(hz, dict):
            raise ValueError("Each hazard entry in hazards.yaml must be a mapping")
        hz_id = str(hz["id"])
        hz_type = str(hz["type"]).strip().lower()
        lat = float(hz["latitude"])
        lon = float(hz["longitude"])
        radius_km = float(hz["radius_km"])
        severity = str(hz["severity"]).strip().lower()
        started_at = _parse_dt(hz["started_at"], "started_at")
        expected_end_at = _parse_dt(hz["expected_end_at"], "expected_end_at")
        description = str(hz.get("description", ""))

        existing_hz = await session.get(Hazard, hz_id)
        if existing_hz is None:
            session.add(
                Hazard(
                    id=hz_id,
                    hazard_type=hz_type,
                    latitude=lat,
                    longitude=lon,
                    radius_km=radius_km,
                    severity=severity,
                    started_at=started_at,
                    expected_end_at=expected_end_at,
                    description=description,
                    created_at=now,
                    updated_at=now,
                )
            )
        else:
            existing_hz.hazard_type = hz_type
            existing_hz.latitude = lat
            existing_hz.longitude = lon
            existing_hz.radius_km = radius_km
            existing_hz.severity = severity
            existing_hz.started_at = started_at
            existing_hz.expected_end_at = expected_end_at
            existing_hz.description = description
            existing_hz.updated_at = now
        hazard_count += 1

    await session.commit()
    return resource_count, hazard_count
