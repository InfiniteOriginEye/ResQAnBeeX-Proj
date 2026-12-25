# S1 Incident Intake & Triage (`services/s1-incident-intake`)

Production-ready FastAPI microservice (default port `8001`) for multi-channel disaster incident ingestion, deterministic rules-based enrichment, idempotent PostgreSQL persistence, and event-driven publishing (`EVENT_BUS_MODE=nats|kafka|both`).

> **Phase 1 Status:** REST core (`POST /api/v1/incidents`, `GET /api/v1/incidents`, `GET /health`), deterministic enrichment (`config/enrichment_rules.yaml` + `app/geohash.py`), `X-API-Key` auth, `slowapi` rate limiting, 256 KB body limit, `structlog` JSON logging, Alembic `0001_create_incidents`, and `NullPublisher` stub. Kafka/NATS outbox, WebSocket `/ws/incidents`, `/metrics`, `POST /webhooks/erss`, `Dockerfile`, and `docker-compose.s1.yml` follow in Phase 2.

## Local Development Environment (`.venv`)

- The project-local virtual environment lives at `services/s1-incident-intake/.venv`.
- **`.venv` is dev-only.** The Docker image (`python:3.12-slim`, added in Phase 2) is the source of truth for runtime.
- **Local Python version note:** `py -3.13` on this workstation points to a missing/stale registry path (`C:\Users\DELL\AppData\Local\Programs\Python\Python313\python.exe` does not exist on disk). Only `Python311` and `Python314` exist, so the local `.venv` uses **Python 3.14.0** (matching `requires-python = ">=3.12,<3.15"` in `pyproject.toml`).
- **Wheel coverage (Phase 1 deps on Python 3.14 / win_amd64):** All Phase 1 + dev packages installed from **prebuilt wheels** with zero source builds (`asyncpg-0.32.0`, `pydantic-core-2.50.5`, `sqlalchemy-2.1.10`, `pyyaml-6.0.5`, `httptools-0.9.0`, `websockets-17.4`, `watchfiles-1.3.0`, `markupsafe-3.0.4`, `black-26.12.0`, `ruff-0.17.8`). Phase 2 packages (`aiokafka`, `nats-py`, `prometheus-client`) will be checked and recorded here in Phase 2.

## Quick Commands

```powershell
# Run Phase 1 test suite
services\s1-incident-intake\.venv\Scripts\python.exe -m pytest services/s1-incident-intake/tests -v

# Run Alembic migrations (against PostgreSQL)
cd services\s1-incident-intake
.\.venv\Scripts\python.exe -m alembic upgrade head
```

## Frontend Integration

### Phase 3a — Static Operator Consoles (Shared Widget, Zero Build Step)

Both operator consoles load the shared S1 intake widget from `frontends/shared/`:

- `frontends/shared/s1-incident-widget.css`
- `frontends/shared/s1-incident-widget.js`

Wired into:
- `frontends/tier1-state-agencies/seoc-duty/index.html` (`<section id="s1-widget">` beneath the M1 Spatial-Temporal Intake Clusters card)
- `frontends/tier2-district-camp/pol-112/index.html` (`<section id="s1-widget">` beneath the Log 112 ERSS Distress Call card)

Configure the widget using `<meta>` tags (or `window.S1_CONFIG = { apiBase, apiKey, wsUrl? }`):

```html
<meta name="s1-api-base" content="http://localhost:18001">
<meta name="s1-api-key" content="dev-key-change-me">
<link rel="stylesheet" href="/shared/s1-incident-widget.css">
...
<section id="s1-widget" aria-label="S1 Incident Intake"></section>
...
<script src="/shared/s1-incident-widget.js"></script>
```

- `wsUrl` is derived automatically as `apiBase.replace(/^http/, "ws") + "/ws/incidents"` unless overridden via `window.S1_CONFIG.wsUrl`.
- Serve the consoles over HTTP (e.g. `python -m http.server 8000` from `frontends/`), not `file://`, so browser CORS checks pass against `S1_CORS_ORIGINS`.

### CORS Configuration

- `S1_ENV=dev` (default): if `S1_CORS_ORIGINS` is empty, S1 allows `*`.
- Non-`dev` environments: `S1_CORS_ORIGINS` (comma-separated) is required; startup fails if unset.
- Default in `.env.example`: `S1_CORS_ORIGINS=http://localhost:8000,http://localhost:18001,http://localhost:5173`.
- Methods: `GET`, `POST`, `OPTIONS`; Headers: `Content-Type`, `X-API-Key`; `allow_credentials=False`.

### Phase 3b — Next.js Console (`apps/web-consoles`)

For future deployments once `pnpm` workspaces are available, configure `apps/web-consoles/.env.local`:

```env
NEXT_PUBLIC_S1_API_BASE=http://localhost:18001
NEXT_PUBLIC_S1_API_KEY=dev-key-change-me
```

> **Note:** Phase 3b was skipped on this workstation because `pnpm` is not installed and `apps/web-consoles/package.json` uses `workspace:*` dependencies.

## DLQ Admin (Phase 16)

Authenticated with `X-API-Key: $S1_API_KEY` (default in Compose: `dev-key-change-me`). Manages `incident_dlq` (outbox DLQ).

- `GET /api/v1/admin/dlq` — paginated list (`limit`, `offset`, `dlq_type`, `since`, `until`, `error_contains`)
- `GET /api/v1/admin/dlq/{entry_id}?include_payload=true` — inspect entry (preview max 2000 chars; full max 20000 chars)
- `POST /api/v1/admin/dlq/{entry_id}/replay` — requeue to `incident_outbox` with `attempts=0` (`10/minute` per API key)
- `DELETE /api/v1/admin/dlq/{entry_id}` — delete entry
- `POST /api/v1/admin/dlq/bulk-replay` — bulk requeue in `failed_at ASC` order (`3/minute` per API key, capped by `S1_DLQ_BULK_MAX=200`)

Metrics: `s1_dlq_replays_total{result}`, `s1_dlq_deletes_total`, `s1_dlq_bulk_replays_total{result}`, `s1_dlq_replay_entries_reprocessed_total`.

```bash
curl -H "X-API-Key: dev-key-change-me" http://localhost:18001/api/v1/admin/dlq
curl -X POST -H "X-API-Key: dev-key-change-me" http://localhost:18001/api/v1/admin/dlq/<id>/replay
```
