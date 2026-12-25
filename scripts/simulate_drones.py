"""Mock drone simulator for S4/S5 Drone Stack demos and E2E tests.

Usage:
    python scripts/simulate_drones.py register --base base-delhi-01 --count 2
    python scripts/simulate_drones.py watch --speed-multiplier 5.0
    python scripts/simulate_drones.py fly --mission-id <uuid>
    python scripts/simulate_drones.py cleanup
"""

import asyncio
import math
import os
import sys
from datetime import UTC, datetime
from typing import Any

import click
import httpx

S45_BASE_URL = os.getenv("S45_BASE_URL", "http://localhost:18004").rstrip("/")
S45_API_KEY = os.getenv("S45_API_KEY", "dev-key-change-me")
S3_BASE_URL = os.getenv("S3_BASE_URL", "http://localhost:18003").rstrip("/")
S3_API_KEY = os.getenv("S3_API_KEY", "dev-key-change-me")
ARRIVAL_DISTANCE_METERS = float(os.getenv("S45_ARRIVAL_DISTANCE_METERS", "50"))


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def build_telemetry_payload(
    *,
    drone_id: str,
    mission_id: str | None,
    latitude: float,
    longitude: float,
    altitude_m: float,
    battery_pct: float,
    status: str,
) -> dict[str, Any]:
    return {
        "drone_id": drone_id,
        "mission_id": mission_id,
        "timestamp": datetime.now(UTC).isoformat(),
        "latitude": round(latitude, 6),
        "longitude": round(longitude, 6),
        "altitude_m": round(altitude_m, 2),
        "battery_pct": round(max(0.0, min(100.0, battery_pct)), 2),
        "status": status,
        "sensor_data": {"simulator": True},
    }


def status_for_position(
    lat: float,
    lon: float,
    target_lat: float,
    target_lon: float,
    *,
    threshold_m: float = ARRIVAL_DISTANCE_METERS,
) -> str:
    if haversine_meters(lat, lon, target_lat, target_lon) <= threshold_m:
        return "arrived"
    return "flying"


def _drone_id_for_base(base_id: str, index: int) -> str:
    city = base_id.replace("base-", "").split("-")[0].upper()
    return f"DRONE-{city}-{index:03d}"


def _extract_waypoints(mission: dict[str, Any]) -> tuple[tuple[float, float], tuple[float, float]]:
    wps = mission.get("waypoints") or []
    if len(wps) >= 2:
        return (
            (float(wps[0]["latitude"]), float(wps[0]["longitude"])),
            (float(wps[-1]["latitude"]), float(wps[-1]["longitude"])),
        )
    return (28.6139, 77.2090), (28.6200, 77.2150)


async def _simulate_single_drone(
    client: httpx.AsyncClient,
    *,
    drone_id: str,
    mission_id: str,
    start: tuple[float, float],
    target: tuple[float, float],
    speed_multiplier: float = 1.0,
) -> None:
    headers = {"X-API-Key": S45_API_KEY}
    steps = 6
    interval = max(0.2, 5.0 / max(0.1, speed_multiplier))
    battery = 95.0

    # Launched at base
    launch = build_telemetry_payload(
        drone_id=drone_id,
        mission_id=mission_id,
        latitude=start[0],
        longitude=start[1],
        altitude_m=20.0,
        battery_pct=battery,
        status="launched",
    )
    await client.post(f"{S45_BASE_URL}/api/v1/telemetry", headers=headers, json=launch)
    await asyncio.sleep(interval)

    for step in range(1, steps + 1):
        frac = step / steps
        lat = start[0] + (target[0] - start[0]) * frac
        lon = start[1] + (target[1] - start[1]) * frac
        battery = max(15.0, battery - 2.0)
        st = status_for_position(lat, lon, target[0], target[1])
        if step == steps:
            lat, lon, st = target[0], target[1], "arrived"
        payload = build_telemetry_payload(
            drone_id=drone_id,
            mission_id=mission_id,
            latitude=lat,
            longitude=lon,
            altitude_m=120.0 if st == "flying" else 5.0,
            battery_pct=battery,
            status=st,
        )
        await client.post(f"{S45_BASE_URL}/api/v1/telemetry", headers=headers, json=payload)
        if st == "arrived":
            break
        await asyncio.sleep(interval)


async def _fly_mission(
    client: httpx.AsyncClient,
    mission: dict[str, Any],
    speed_multiplier: float,
) -> None:
    mission_id = str(mission["id"])
    start, target = _extract_waypoints(mission)
    drone_ids: list[str] = []

    orders_resp = await client.get(
        f"{S45_BASE_URL}/api/v1/command/orders",
        params={"mission_id": mission_id},
    )
    if orders_resp.status_code == 200 and orders_resp.json().get("items"):
        drone_ids = list(orders_resp.json()["items"][0].get("drone_ids") or [])

    if not drone_ids:
        for a in mission.get("assignments") or []:
            if str(a.get("unit_type", "")).lower() == "drone" and a.get("unit_id"):
                drone_ids.append(str(a["unit_id"]))

    if not drone_ids:
        base_id = str(mission.get("nearest_base") or "base-delhi-01")
        drone_ids = [_drone_id_for_base(base_id, 1), _drone_id_for_base(base_id, 2)]

    click.echo(f"Flying mission {mission_id} with {len(drone_ids)} drone(s): {drone_ids}")
    await asyncio.gather(
        *(
            _simulate_single_drone(
                client,
                drone_id=d_id,
                mission_id=mission_id,
                start=start,
                target=target,
                speed_multiplier=speed_multiplier,
            )
            for d_id in drone_ids
        )
    )
    click.echo(f"Completed simulated flight for mission {mission_id}")


@click.group()
def cli() -> None:
    """Mock drone simulator for ResQAnBeeX S4/S5."""


@cli.command()
@click.option("--base", "base_id", default="base-delhi-01", show_default=True)
@click.option("--count", default=2, type=int, show_default=True)
def register(base_id: str, count: int) -> None:
    """Register synthetic drones at a base in S4/S5."""
    headers = {"X-API-Key": S45_API_KEY}
    with httpx.Client(timeout=10.0) as client:
        for idx in range(1, count + 1):
            drone_id = _drone_id_for_base(base_id, idx)
            resp = client.post(
                f"{S45_BASE_URL}/api/v1/drones",
                headers=headers,
                json={
                    "id": drone_id,
                    "model": "quadcopter-v2",
                    "base_id": base_id,
                    "capabilities": {"max_altitude_m": 500, "sensors": ["camera", "thermal"]},
                },
            )
            resp.raise_for_status()
            click.echo(f"Registered {drone_id} at {base_id}")


@cli.command()
@click.option("--mission-id", required=True)
@click.option("--speed-multiplier", default=1.0, type=float, show_default=True)
def fly(mission_id: str, speed_multiplier: float) -> None:
    """Simulate all drones for one specific mission."""

    async def _run() -> None:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"{S3_BASE_URL}/api/v1/missions/{mission_id}")
            resp.raise_for_status()
            await _fly_mission(client, resp.json(), speed_multiplier)

    asyncio.run(_run())


@cli.command()
@click.option("--speed-multiplier", default=1.0, type=float, show_default=True)
@click.option("--duration-seconds", default=0, type=int, show_default=True)
def watch(speed_multiplier: float, duration_seconds: int) -> None:
    """Poll S3 for in_progress missions and simulate their drones."""

    async def _run() -> None:
        seen: set[str] = set()
        deadline = (
            asyncio.get_running_loop().time() + duration_seconds if duration_seconds > 0 else None
        )
        async with httpx.AsyncClient(timeout=10.0) as client:
            while deadline is None or asyncio.get_running_loop().time() < deadline:
                try:
                    resp = await client.get(
                        f"{S3_BASE_URL}/api/v1/missions", params={"status": "in_progress"}
                    )
                    if resp.status_code == 200:
                        items = resp.json().get("items") or []
                        for mission in items:
                            m_id = str(mission["id"])
                            if m_id not in seen:
                                seen.add(m_id)
                                asyncio.create_task(_fly_mission(client, mission, speed_multiplier))
                except httpx.HTTPError as exc:
                    click.echo(f"Poll warning: {exc}", err=True)
                await asyncio.sleep(max(1.0, 5.0 / max(0.1, speed_multiplier)))

    try:
        asyncio.run(_run())
    except KeyboardInterrupt:
        click.echo("Simulator stopped.")
        sys.exit(0)


@cli.command()
def cleanup() -> None:
    """Send idle heartbeats for all registered drones."""
    headers = {"X-API-Key": S45_API_KEY}
    with httpx.Client(timeout=10.0) as client:
        resp = client.get(f"{S45_BASE_URL}/api/v1/drones")
        resp.raise_for_status()
        for drone in resp.json().get("items") or []:
            payload = build_telemetry_payload(
                drone_id=drone["id"],
                mission_id=None,
                latitude=28.6139,
                longitude=77.2090,
                altitude_m=0.0,
                battery_pct=100.0,
                status="idle",
            )
            client.post(f"{S45_BASE_URL}/api/v1/telemetry", headers=headers, json=payload)
        click.echo(f"Sent idle heartbeat for {len(resp.json().get('items') or [])} drone(s)")


if __name__ == "__main__":
    cli()
