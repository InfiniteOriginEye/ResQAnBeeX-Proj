# S4/S5 Drone Stack — Telemetry Receiver & Command Dispatcher

Combined service implementing the drone-facing layer of the ResQAnBeeX pipeline:

- **S4 (Telemetry):** Receives HTTP POST telemetry from drones, persists rows to `telemetry_events`, maintains the `drones` registry, and publishes flat `drone.telemetry` events.
- **S5 (Command):** Consumes `mission.started` from S3, creates `dispatch_orders` and `mission_progress`, consumes `drone.telemetry` to track arrivals and battery loss, publishes throttled flat `mission.progress` events, and auto-completes missions via S3 `POST /api/v1/missions/{id}/complete`.

> **Design deviation:** Docs describe S4 and S5 as separate services. They are combined into `s4s5-drone-stack` (port `8004` / Docker `18004`) to simplify local orchestration and demo workflows.

## Route Prefixes

| Prefix | Responsibility | Auth |
|---|---|---|
| `POST /api/v1/telemetry`, `POST /api/v1/drones` | S4 telemetry ingest & drone upsert | `X-API-Key` |
| `GET /api/v1/telemetry`, `GET /api/v1/drones`, `GET /api/v1/drones/{id}` | S4 telemetry & registry queries | Open |
| `POST /api/v1/command/dispatch`, `POST /api/v1/command/recall` | S5 manual dispatch override & recall | `X-API-Key` |
| `GET /api/v1/command/orders`, `GET /api/v1/command/orders/{id}`, `GET /api/v1/command/progress/{mission_id}` | S5 order & progress queries | Open |
| `/api/v1/admin/dlq*` | Phase 16-compatible consumer DLQ inspection/replay/delete | `X-API-Key` |
| `GET /health`, `GET /metrics` | Health & `s45_*` Prometheus metrics | Open |

## Data Model

- `drones` — drone registry (`idle | busy | offline`)
- `telemetry_events` — append-only drone telemetry (no dedupe by design)
- `dispatch_orders` — one order per `mission_id` (unique constraint for idempotency)
- `mission_progress` — expected/arrived/lost counters, `drone_states` JSON map, `last_published_at` throttle state
- `consumer_dlq` — malformed inbound bus events

## Events

- **Consumed:** `mission.started` (from S3), `drone.telemetry` (self-published by S4)
- **Published (flat JSON, no `{event, data}` wrapper):** `drone.telemetry`, `mission.progress`

## Auto-Complete Flow

When `S45_AUTO_COMPLETE_ON_ARRIVAL=true` and `drones_arrived >= drones_expected` (with `drones_expected > 0`):
1. S5 calls S3 `POST /api/v1/missions/{id}/complete` with `X-API-Key: S45_S3_API_KEY` and `{"completion_reason": "drones_arrived"}`.
2. Marks `dispatch_orders.status = "completed"` and releases assigned drones to `idle`.
3. Publishes final `mission.progress` (`pct_complete=100.0`).
4. Note: `404`/`409` from S3 (race with operator) is handled gracefully and logged without crashing.
5. Note: `POST /api/v1/command/recall` recalls drones and marks the order `recalled`, leaving the S3 mission state under operator control.

## Arrival Detection

S5 trusts self-reported `status == "arrived"` from drone telemetry (avoiding a runtime S1 location dependency). The mock simulator computes haversine distance against the mission's incident waypoint using `50m` (`S45_ARRIVAL_DISTANCE_METERS`) before emitting `"arrived"`.

## Simulator Usage

```bash
python scripts/simulate_drones.py register --base base-delhi-01 --count 2
python scripts/simulate_drones.py watch --speed-multiplier 5.0
python scripts/simulate_drones.py fly --mission-id <uuid>
python scripts/simulate_drones.py cleanup
```

## Known Phase 21 Limitations

- No real drone hardware integration (HTTP POST mock simulator only; no MQTT/MAVLink)
- No obstacle avoidance or path re-planning
- No sensor data processing beyond raw JSON storage
- No battery-based failure simulation (battery only decrements)
- No multi-drone coordination beyond sequential launch
- Combined S4/S5 deployment unit
- Arrival is self-reported by drone telemetry
