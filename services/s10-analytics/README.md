# S10 Analytics Service (`services/s10-analytics`)

Phase 20 event aggregator and reporting service (port `8010` / Docker `18010`, Postgres `s10-postgres:15437`). Consumes all 9 pipeline event topics (`incidents.created`, `triage.completed`, `dispatch.ready`, `dispatch.blocked`, `mission.assigned`, `mission.started`, `mission.completed`, `mission.aborted`, `mission.rejected`), stores append-only `raw_events`, builds hourly/daily rollups + SLA snapshots, and exposes 6 open GET reporting endpoints.

## Endpoints

- `GET /api/v1/analytics/summary`
- `GET /api/v1/analytics/incidents/timeline?since=&until=&source=&severity=` (capped at `500` rows)
- `GET /api/v1/analytics/missions/by-status?since=&until=&base_id=`
- `GET /api/v1/analytics/triage/agreement?since=&until=`
- `GET /api/v1/analytics/sla` (emits `p50`/`p90`/`p99` once `sample_size >= 10`)
- `GET /api/v1/analytics/bases/utilization` (combines S3 config + fleet-state + S10 mission rollups)
- `POST /api/v1/admin/rollup/refresh` (`X-API-Key` required)
- `GET/POST/DELETE /api/v1/admin/dlq*` (`X-API-Key` required; manages `consumer_dlq`)
- `GET /health`, `GET /metrics`

## Known Limitations (Phase 20)

- No dashboard UI (API-only).
- No real-time streaming analytics (`S10_ROLLUP_REFRESH_SECONDS=300` default).
- No data retention policy, CSV/JSON export, or anomaly alerting.
