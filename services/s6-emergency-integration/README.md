# S6 Emergency Data Integration (`services/s6-emergency-integration`)

Phase 5 microservice (port `8006`) integrating S9 triage results with S1 incident coordinates, local YAML-seeded resource inventory, and active hazard checks to emit deterministic `dispatch.ready` or `dispatch.blocked` events.

## Pipeline Position

```text
POST /api/v1/incidents
        │
        ▼
  [ S1 Incident Intake ]  (port 8001 / 18001)  ◄── GET /api/v1/incidents/{id}
        │  flat IncidentOut
        ▼
  [ S9 AI/ML Triage ]     (port 8009 / 18009)
        │  flat TriageResult (triage.completed)
        ▼
  [ S6 Emergency Data Integration ]  (port 8006 / 18006)
        • idempotent dedupe (LRU + UNIQUE triage_result_id / incident_id)
        • deterministic haversine base/hazard evaluation
        • atomic DispatchDecision + IntegrationOutbox commit
        ├──► Kafka/NATS: dispatch.ready    (flat, key = incident_id)
        └──► Kafka/NATS: dispatch.blocked  (flat, key = incident_id)
```

## Seed Data

- `config/resources.yaml` seeds `base-delhi-01` and `base-mumbai-01` with drones, personnel, and all 20 deduplicated equipment subtypes matching S9's `config/triage_rules.yaml`.
- `config/hazards.yaml` seeds `hz-fire-mumbai-01` (high severity, blocks Mumbai) and `hz-weather-delhi-01` (low severity, recorded but non-blocking).

## REST Endpoints (Open Read-Only)

- `GET /api/v1/dispatch` — paginated dispatch decisions (`?decision=&incident_id=&limit=&offset=`)
- `GET /api/v1/dispatch/{triage_result_id}` — single dispatch decision
- `GET /api/v1/bases` — emergency bases grouped from `resource_inventory` with nested `resources[type][subtype] = {quantity, reserved_quantity}`, `total_units`, and `total_reserved`, sorted by `id` ascending
- `GET /api/v1/hazards` — hazards sorted by `id` ascending (`?active_only=true&severity=`; `active_only=true` returns hazards where `expected_end_at IS NULL OR expected_end_at > now()`)
  - Note: seeded `config/hazards.yaml` uses `2024-12-20`/`2024-12-21` `expected_end_at` timestamps; pass `?active_only=false` to inspect historical seed rows.
- `GET /health`, `GET /metrics`

## Phase 7 Fleet Sync

- Dedicated `fleet.state` consumer (`s6-fleet-sync`) applies full-snapshot reservations idempotently (`event_id`) and in timestamp order (`assigned_at > current`).
- Evaluator uses `effective_available = max(0, quantity - reserved_quantity)` and omits exhausted subtypes (`effective_available == 0`) from `recommended_assets.resource_ids`.
- **Known limitations:** No bootstrap re-sync on S6 restart (defaults to `reserved_quantity=0`), no reservation release path (Phase 8), residual ~100ms race window between S3 commit and S6 apply (handled safely via `mission.rejected`).

## Bootstrap sync (Phase 11)

On startup, S6 fetches full fleet reservation state from S3 via `GET /api/v1/fleet-state` and applies it to `resource_inventory` (`reserved_quantity` per subtype per base) with `fleet_state_processed.source="bootstrap"`. This ensures S6 does not make dispatch decisions on stale `reserved_quantity=0` state after a restart.

### Behavior

- Bootstrap retries with exponential backoff until it succeeds.
- `triage.completed` consumer is gated behind bootstrap completion (`asyncio.Event`); HTTP server starts immediately.
- After bootstrap succeeds, periodic reconciliation runs every `S6_FLEET_SYNC_INTERVAL_SECONDS` (default `300s`) to catch missed events or drift.
- `fleet.state` consumer runs **ungated** (independent of bootstrap).

### Health

`GET /health` includes `bootstrap` (`enabled`, `completed`, `in_progress`, `last_attempt_at`, `last_success_at`, `last_error`, `triage_consumer_gated`) and `consumers.triage_kafka` / `consumers.triage_nats` (`"gated"` while bootstrap is pending). Overall status is `"degraded"` when `enabled=true` and any of:

- `bootstrap.completed == false`
- `bootstrap.last_error != null`
- `bootstrap.last_success_at` is older than `3 * S6_FLEET_SYNC_INTERVAL_SECONDS`

### Config

| Env Var | Default | Description |
|---------|---------|-------------|
| `S6_FLEET_SYNC_ENABLED` | `true` | Master toggle (when `false`, triage consumer starts ungated) |
| `S6_FLEET_SYNC_INTERVAL_SECONDS` | `300` | Periodic reconciliation interval (seconds, `>= 1`) |
| `S6_S3_BASE_URL` | `http://s3-swarm-command:8003` | S3 base URL for `GET /api/v1/fleet-state` |
| `S6_S3_FETCH_TIMEOUT_SECONDS` | `5` | HTTP request timeout (seconds) |
| `S6_S3_FETCH_RETRIES` | `3` | Retry count per fetch attempt |
| `S6_S3_FETCH_BACKOFF_SECONDS` | `1,2,4` | Comma-separated retry backoff delays (seconds) |

### Known limitations

- One-directional: S6 reads S3; S3 does not read S6 (S3 owns reservations).
- No config-drift reconciliation (unknown subtypes from S3 warn and skip).
- No manual trigger endpoint (restart S6 to force bootstrap, or wait for reconciliation).

## Environment Variables (`S6_*`)

See [.env.example](.env.example) for the complete list (`S6_DATABASE_URL`, `S6_EVENT_BUS_MODE`, `S6_KAFKA_*`, `S6_NATS_*`, `S6_S1_*`, `S6_RESOURCE_SOURCE_MODE`, `S6_HAZARD_SOURCE_MODE`, `S6_MAX_BASE_DISTANCE_KM`, `S6_MAX_HAZARD_DISTANCE_KM`, `S6_CORS_ORIGINS`, `S6_API_PORT`).

## Running Tests & Smoke Test

```powershell
# Run S6 test suite (reuses S1's dev venv, which has all Phase 5 dependencies)
services\s1-incident-intake\.venv\Scripts\python.exe -m pytest services/s6-emergency-integration/tests -v

# Run Alembic migrations against PostgreSQL
cd services\s6-emergency-integration
..\s1-incident-intake\.venv\Scripts\python.exe -m alembic upgrade head

# Run end-to-end Docker smoke test (requires Docker Desktop running)
docker compose -f docker-compose.s1.yml up -d
services\s1-incident-intake\.venv\Scripts\python.exe services/s6-emergency-integration/scripts/smoke_test.py
docker compose -f docker-compose.s1.yml down
```

## DLQ Admin (Phase 16)

Authenticated with `X-API-Key: $S6_API_KEY` (default `dev-key-change-me`). Manages `integration_dlq` (outbox DLQ).

- `GET /api/v1/admin/dlq` — paginated list (`limit`, `offset`, `dlq_type`, `since`, `until`, `error_contains`)
- `GET /api/v1/admin/dlq/{entry_id}?include_payload=true` — inspect entry (preview max 2000 chars; full max 20000 chars)
- `POST /api/v1/admin/dlq/{entry_id}/replay` — requeue to `integration_outbox` preserving `topic` (`10/minute` per API key)
- `DELETE /api/v1/admin/dlq/{entry_id}` — delete entry
- `POST /api/v1/admin/dlq/bulk-replay` — bulk requeue in `failed_at ASC` order (`3/minute` per API key, capped by `S6_DLQ_BULK_MAX=200`)

Metrics: `s6_dlq_replays_total{result}`, `s6_dlq_deletes_total`, `s6_dlq_bulk_replays_total{result}`, `s6_dlq_replay_entries_reprocessed_total`.

## Config Drift Detection (Phase 19)

Periodically compares S3's static `GET /api/v1/admin/config` (`bases.yaml`) against S6's `resource_inventory.quantity` (ignores `reserved_quantity`, which is managed by Phase 11 bootstrap sync).

- `GET /api/v1/admin/config-drift` — open view of the latest drift report
- `POST /api/v1/admin/config-drift/check` — trigger immediate check (`X-API-Key` required; `503` if S3 unreachable)
- `GET /health` exposes `config_drift` and degrades overall status only when `enabled=true`, `drifted=true`, and `oldest_drift_age_seconds > S6_CONFIG_DRIFT_GRACE_SECONDS` (default `300s`; transient `fetch_error` preserves previous drift items without clearing them).
- Config: `S6_CONFIG_DRIFT_ENABLED=true`, `S6_CONFIG_DRIFT_INTERVAL_SECONDS=300`, `S6_CONFIG_DRIFT_GRACE_SECONDS=300`.
- Metrics: `s6_config_drift_checks_total{result}`, `s6_config_drift_detected`, `s6_config_drift_items_gauge`, `s6_config_drift_items_by_type{drift_type}`.
- Known limitations: detection-only (no auto-reconciliation); grace period resets on S6 restart; no drift history, hazards, spillover chains, or alerts.


## Multi-Region Fleet & Hazards (Phase 24)

Covers **7 Indian cities** (`175` resource rows = `1,300` total units, mirrored verbatim from S3 `config/bases.yaml`):

- **Major tier (221 units each):** `base-bengaluru-01`, `base-delhi-01`, `base-mumbai-01`
- **Medium tier (167 units each):** `base-chennai-01`, `base-hyderabad-01`, `base-kolkata-01`
- **Small tier (136 units):** `base-pune-01`

`config/hazards.yaml` retains the 2 legacy 2024 hazards and adds 6 active demo hazards covering Chennai (2), Kolkata, Bengaluru, Hyderabad, and Pune. Startup seeding (`app/sources/seed.py`) safely **upserts** without truncating existing `reserved_quantity` values.
