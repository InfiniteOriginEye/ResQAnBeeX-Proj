"""Tests for scripts/simulate_drones.py payload schema and arrival detection."""

import importlib.util
import uuid
from pathlib import Path

from app.schemas import TelemetryIn


def _load_simulator():
    sim_path = Path(__file__).resolve().parents[3] / "scripts" / "simulate_drones.py"
    spec = importlib.util.spec_from_file_location("simulate_drones", sim_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_simulator_payload_matches_s4_schema() -> None:
    sim = _load_simulator()
    payload = sim.build_telemetry_payload(
        drone_id="DRONE-DELHI-001",
        mission_id=str(uuid.uuid4()),
        latitude=28.6139,
        longitude=77.2090,
        altitude_m=120.0,
        battery_pct=93.0,
        status="flying",
    )
    validated = TelemetryIn.model_validate(payload)
    assert validated.drone_id == "DRONE-DELHI-001"
    assert validated.status == "flying"


def test_simulator_arrival_detection_50m_threshold() -> None:
    sim = _load_simulator()
    # Exact match -> arrived
    assert sim.status_for_position(28.6139, 77.2090, 28.6139, 77.2090) == "arrived"
    # ~1 km away -> flying
    assert sim.status_for_position(28.6239, 77.2090, 28.6139, 77.2090) == "flying"
