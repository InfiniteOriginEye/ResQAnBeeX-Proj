# S3 Swarm Command (`services/s3-swarm-command`)

Phase 6 microservice (port `8003`) consuming S6 `dispatch.ready` events, fetching incident coordinates from S1, reserving specific unit IDs with concurrency safety, computing deterministic waypoints & ETAs, and publishing flat `mission.assigned` or `mission.rejected` events.

## Pipeline Position

```text
POST /api/v1/incidents
        │
        ▼
  [ S1 Incident Intake ]        (port 8001 / 18001)  ◄── GET /api/v1/incidents/{id}
        │  flat IncidentOut
        ▼
  [ S9 AI/ML Triage ]           (port 8009 / 18009)
        │  flat TriageResult (triage.completed)
        ▼
  [ S6 Emergency Integration ]  (port 8006 / 18006)
        │  flat DispatchReadyEvent (dispatch.ready)
        ▼
  [ S3 Swarm Command ]          (port 8003 / 18003)
        • strict primary-subtype allocation (no spillover in Phase 6)
        • partial unique index uq_reserved_unit (WHERE status = 'reserved')
        • atomic Mission + DroneReservation + SwarmOutbox commit
        ├──► Kafka/NATS: mission.assigned  (flat, key = incident_id)
        └──► Kafka/NATS: mission.rejected  (flat, key = incident_id)
```

## Phase 6 Policy & Known Limitations

- **Strict primary subtypes (no spillover):** Drones allocate from `S3_PRIMARY_DRONE_SUBTYPE` (`quadcopter`) and personnel allocate from `S3_PRIMARY_PERSONNEL_SUBTYPE` (`medic`). Equipment allocates 1 unit per listed subtype. If a subtype is missing or exhausted, the mission is rejected with `insufficient_fleet_capacity`. Secondary-subtype spillover is deferred to Phase 7.
- **No reservation release lifecycle:** Phase 6 does not expose mission completion/abort transitions, so reservations remain `reserved` until manually released or Phase 7 adds lifecycle events.
- **No S6 fleet sync:** S6's `resource_inventory` is not updated when S3 reserves units; races surface cleanly as `mission.rejected`.

## Phase 7 Fleet Sync

- Each assigned mission writes **2 outbox rows** in the same transaction: `mission.assigned` (`partition_key=incident_id`) and a full-snapshot `fleet.state` (`partition_key=base_id`).
- Rejected missions write **1 outbox row** (`mission.rejected`) and emit no `fleet.state` event.
- **Known limitations:** No reservation release path yet (Phase 8), single-replica `asyncio.Lock` assumption holds.

## Phase 8–12 Mission Lifecycle

- **Endpoints (require `X-API-Key` matching `S3_API_KEY`):**
  - `POST /api/v1/missions/{mission_id}/in-progress` (`{"note": "..."}`, optional) — `assigned -> in_progress` (idempotent if already `in_progress`, sets `in_progress_at` and `last_touched_at`)
  - `POST /api/v1/missions/{mission_id}/touch` (`{"note": "..."}`, optional) — heartbeat resetting `last_touched_at` from `assigned` **or** `in_progress` without changing status
  - `POST /api/v1/missions/{mission_id}/complete` (`{"completion_reason": "..."}`) — `assigned | in_progress -> completed`
  - `POST /api/v1/missions/{mission_id}/abort` (`{"abort_reason": "..."}`) — `assigned | in_progress -> aborted`
- **State machine:**
  - `assigned -> in_progress -> completed | aborted`
  - `assigned -> completed | aborted` (direct skip still allowed)
  - `in_progress --touch--> in_progress` and `assigned --touch--> assigned` (timeout clock reset)
  - Repeating the same terminal/in_progress state returns `200` idempotently; cross-terminal or from `rejected` returns `409`.
- **Events:** Publishes flat `mission.completed` / `mission.aborted` (`partition_key=incident_id`) and a fresh `fleet.state` (`partition_key=base_id`) when completing or aborting. Transitioning to `in_progress` and calling `/touch` keep reservations intact and emit no bus events.
- **Health:** `GET /health` includes `missions_by_status` (all 5 statuses) and `missions_in_flight` (`assigned + in_progress`).

### Heartbeat pattern

Call `POST /api/v1/missions/{mission_id}/touch` periodically (for example every 30 minutes when `S3_MISSION_TIMEOUT_MINUTES=120`) during active operations to prevent auto-timeout:

```powershell
curl -X POST http://localhost:18003/api/v1/missions/<MISSION_ID>/in-progress `
  -H "X-API-Key: dev-key-change-me" -H "Content-Type: application/json" -d "{}"

curl -X POST http://localhost:18003/api/v1/missions/<MISSION_ID>/touch `
  -H "X-API-Key: dev-key-change-me" -H "Content-Type: application/json" -d "{}"
```

## Fleet State Endpoint (Phase 11)

- `GET /api/v1/fleet-state` — open read-only endpoint returning a flat snapshot (`{ "snapshot_at": "...", "bases": [{ "base_id": "...", "reserved_by_subtype": {...} }] }`) sorted by `base_id` ascending, with all configured subtypes (including zero counts). Consumed by S6 on startup bootstrap and periodic reconciliation.

## Timeout sweeper

Missions in `status='assigned'` older than `S3_MISSION_TIMEOUT_MINUTES` are auto-aborted by a background task. This releases fleet reservations and publishes `mission.aborted` + `fleet.state` events using the exact same `abort_mission()` path as manual aborts.

### Configuration

| Env Var | Default | Description |
|---------|---------|-------------|
| `S3_MISSION_TIMEOUT_MINUTES` | `120` | Age threshold (minutes, must be `> 0`) after which `assigned` missions are auto-aborted |
| `S3_TIMEOUT_SWEEPER_ENABLED` | `true` | Set `false` to skip starting the sweeper task |
| `S3_TIMEOUT_SWEEPER_POLL_SECONDS` | `60` | Interval between sweep cycles in seconds (must be `>= 1`) |
| `S3_TIMEOUT_SWEEPER_BATCH_SIZE` | `50` | Maximum stuck missions aborted per cycle (must be `>= 1`) |
| `S3_TIMEOUT_SWEEPER_DRY_RUN` | `false` | Log what would be aborted without modifying the database |

### Behavior

- Runs every `S3_TIMEOUT_SWEEPER_POLL_SECONDS` (default `60s`; a mission crossing the threshold may wait up to one extra poll interval before being swept)
- Evaluates two timeout criteria (reusing global `S3_MISSION_TIMEOUT_MINUTES`):
  - `assigned`: `max(assigned_at, last_touched_at) < now - timeout` → aborts with `abort_reason="auto_timeout_{N}m"`
  - `in_progress`: `last_touched_at < now - timeout` → aborts with `abort_reason="auto_timeout_in_progress_{N}m"`
- Merges both candidate lists sorted oldest-first by timeout base timestamp, aborting up to `S3_TIMEOUT_SWEEPER_BATCH_SIZE` per cycle
- Reuses `abort_mission()` from `app/lifecycle.py` — each mission uses its own DB session/transaction so one failure does not roll back other missions

### Dry-run mode

Set `S3_TIMEOUT_SWEEPER_DRY_RUN=true` to log `s3.timeout_sweeper.dry_run_would_abort` entries without changing mission or reservation rows. Metrics still update and `/health` reports `timeout_sweeper.dry_run=true`.

### Health

`GET /health` includes `timeout_sweeper` and `uptime_seconds`:

- `"running"`: last sweep completed within `2 * poll_seconds`
- `"stale"`: last sweep is older than `2 * poll_seconds` (or still `starting` past grace period `2 * poll_seconds + 10s`) → overall `/health` status becomes `"degraded"`
- `"starting"`: first sweep has not completed yet (within startup grace period)
- `"disabled"`: `S3_TIMEOUT_SWEEPER_ENABLED=false`

### Known limitations

- No `in_progress -> assigned` rollback.
- No notification when timeout is imminent or auto-abort fires (visible via `GET /api/v1/missions?status=aborted`, metrics, or the dashed red mission line on the operational map).
- Extend is from-now (non-cumulative) and only moves forward (no cancel-extend or bulk-extend endpoint).
- No actor granularity beyond `"pipeline"`, `"operator"`, and `"sweeper"` (admin and operator endpoints share `S3_API_KEY`).
- `mission_events` is not yet exposed via REST (Phase 14) and has no retention policy.

## Extend endpoint (Phase 13)

- `POST /api/v1/missions/{mission_id}/extend` (`X-API-Key` required) with `{"extra_minutes": 60, "reason": "optional"}` (`1 <= extra_minutes <= S3_MAX_EXTEND_MINUTES`, default `1440`).
- Sets `timeout_override_at = now + extra_minutes` (non-cumulative floor respected by the sweeper).
- `MissionOut` exposes both stored `timeout_override_at` and computed `effective_timeout_at` (`null` for terminal missions).

## Manual sweep (Phase 13)

- `POST /api/v1/admin/sweep` (`X-API-Key` required) triggers an immediate sweep cycle returning `{aborted_count, details[], swept_at}`.
- Does not mutate `/health`'s background sweeper state; increments `s3_timeout_sweeper_manual_runs_total`.

## Mission events (Phase 13)

- `mission_events` append-only table records `assigned`, `rejected`, `in_progress`, `touched`, `extended`, `completed`, and `aborted` with `actor` (`pipeline | operator | sweeper`) and JSON `event_data`.
- Historical missions are backfilled best-effort by Alembic migration `0005_mission_events_and_override` (guarded by `COUNT(*) == 0` for idempotency).

## Events API & `mission.started` (Phase 14)

- `GET /api/v1/missions/{mission_id}/events` — open chronological audit timeline (`created_at ASC, id ASC`) with `?limit=&offset=&event_type=&actor=` (comma-separated filters supported), returning `{mission_id, total, limit, offset, summary, items}`.
- `mission.started` — flat outbox event published on `assigned -> in_progress` (`partition_key=incident_id`, no `fleet.state` row since reservations remain held). Topic/subject configurable via `S3_KAFKA_PUBLISH_TOPIC_MISSION_STARTED` and `S3_NATS_PUBLISH_SUBJECT_MISSION_STARTED`.

## Environment Variables (`S3_*`)

See [.env.example](.env.example) for the full configuration reference.

## Running Tests & Smoke Test

```powershell
# Run S3 test suite (reuses S1's dev venv, which has all Phase 6 dependencies)
services\s1-incident-intake\.venv\Scripts\python.exe -m pytest services/s3-swarm-command/tests -v

# Run Alembic migrations against PostgreSQL
cd services\s3-swarm-command
..\s1-incident-intake\.venv\Scripts\python.exe -m alembic upgrade head

# Run end-to-end 4-hop Docker smoke test (requires Docker Desktop running)
docker compose -f docker-compose.s1.yml up -d
services\s1-incident-intake\.venv\Scripts\python.exe services/s3-swarm-command/scripts/smoke_test.py
docker compose -f docker-compose.s1.yml down
```

## DLQ Admin (Phase 16)

Authenticated with `X-API-Key: $S3_API_KEY` (default `dev-key-change-me`). Manages `swarm_dlq` (outbox DLQ).

- `GET /api/v1/admin/dlq` — paginated list (`limit`, `offset`, `dlq_type`, `since`, `until`, `error_contains`)
- `GET /api/v1/admin/dlq/{entry_id}?include_payload=true` — inspect entry (preview max 2000 chars; full max 20000 chars)
- `POST /api/v1/admin/dlq/{entry_id}/replay` — requeue to `swarm_outbox` preserving `topic` & `partition_key` (`10/minute` per API key)
- `DELETE /api/v1/admin/dlq/{entry_id}` — delete entry
- `POST /api/v1/admin/dlq/bulk-replay` — bulk requeue in `failed_at ASC` order (`3/minute` per API key, capped by `S3_DLQ_BULK_MAX=200`)

Metrics: `s3_dlq_replays_total{result}`, `s3_dlq_deletes_total`, `s3_dlq_bulk_replays_total{result}`, `s3_dlq_replay_entries_reprocessed_total`.

## Fleet Spillover (Phase 18)

When a mission's primary subtype is exhausted, allocation spills over to secondary subtypes per configured chains (reversing Phase 6's strict-primary policy).

### Config

- `S3_SPILLOVER_ENABLED` (default `true`; set `false` for Phase 6 strict-primary behavior)
- `S3_SPILLOVER_CHAINS` (JSON; default `{"drone": ["quadcopter", "heavy_lift"], "personnel": ["medic", "rescue_worker", "hazmat"]}`)
- `S3_SPILLOVER_MAX_CHAIN_LENGTH` (default `5`)

### Behavior

- Allocation is FIFO by chain order: primary exhausted first, then secondary, etc.
- Equipment defaults to exact match (length-1 chain) unless explicitly configured with a multi-element chain under `equipment`.
- `Mission.assignments` and `fleet.state` reflect mixed subtypes when spillover occurs.
- `GET /health` exposes `spillover: {enabled, chains}`.
- Metrics: `s3_reservations_spillover_total{unit_type,primary_subtype}` and `s3_missions_with_spillover_total` (incremented only after commit succeeds).

### Known limitations

- No per-mission spillover override (global config only).
- No cross-base spillover (S3 respects S6's base choice).
- No preference weighting or partial assign-and-retry (full rollback on chain exhaustion).

## Canonical Config Endpoint (Phase 19)

- `GET /api/v1/admin/config` — open read-only snapshot of static base capacities loaded from `config/bases.yaml` (sorted by `base_id` ascending, `source="bases.yaml"`). Consumed by S6 for config drift detection. Does not include runtime reservation counts (see `GET /api/v1/fleet-state`).


## Multi-Region Fleet (Phase 24)

Covers **7 Indian cities** (`1,300` total units across `config/bases.yaml`, mirrored verbatim by S6 `config/resources.yaml`):

- **Major tier (221 units each):** `base-bengaluru-01`, `base-delhi-01`, `base-mumbai-01`
- **Medium tier (167 units each):** `base-chennai-01`, `base-hyderabad-01`, `base-kolkata-01`
- **Small tier (136 units):** `base-pune-01`

Global spillover chains (`S3_SPILLOVER_CHAINS`) apply across all 7 bases.
