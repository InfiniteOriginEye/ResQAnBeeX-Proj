# S9 AI/ML Triage (`services/s9-ai-triage`)

Phase 4 deterministic rule-based triage microservice (port `8009`) with a pluggable Phase 5 ML hook scaffold (`app/triage/ml_stub.py`).

## Pipeline Position

```text
POST /api/v1/incidents
        │
        ▼
  [ S1 Incident Intake ]  (port 8001 / 18001)
        │  flat IncidentOut JSON
        ├──► Kafka: incidents.created
        └──► NATS:  incident.created
                    │
                    ▼
           [ S9 AI/ML Triage ]  (port 8009 / 18009)
             • idempotent dedupe (LRU + UNIQUE incident_id)
             • YAML rule engine (19 types + "other") + ML stub (returns None)
             • atomic TriageResult + TriageOutbox commit
                    │  flat TriageResult JSON (id + incident_id)
                    ├──► Kafka: triage.completed (partition key = incident_id)
                    └──► NATS:  triage.completed
```

## Bus Contract

- **Inbound:** Expects flat S1 `IncidentOut` JSON directly on Kafka `incidents.created` / NATS `incident.created`. Defensively unwraps `{"event": ..., "data": {...}}` if encountered (logging `s9.consume.unwrapped` at debug level).
- **Outbound:** Publishes **flat `TriageResult`** JSON (including both triage `id` UUID and S1 `incident_id` UUID) to `triage.completed` with no outer wrapper.
- **DLQ:** Malformed inbound messages are routed to `incidents.dlq` without blocking offsets. Outbox publish failures retry 3x per sweep with `[1, 2, 4]` backoff and move to `triage_dlq` after 10 attempts.

## Environment Variables (`S9_*`)

See [.env.example](.env.example) for the complete list (`S9_DATABASE_URL`, `S9_EVENT_BUS_MODE`, `S9_KAFKA_*`, `S9_NATS_*`, `S9_OUTBOX_*`, `S9_HEALTH_DEGRADED_*`, `S9_CORS_ORIGINS`, `S9_API_PORT`, `S9_TRIAGE_RULES_PATH`).

## Running Locally & Tests

```powershell
# Run S9 test suite (reuses S1's dev venv, which has all Phase 4 dependencies)
services\s1-incident-intake\.venv\Scripts\python.exe -m pytest services/s9-ai-triage/tests -v

# Run Alembic migrations against PostgreSQL
cd services\s9-ai-triage
..\s1-incident-intake\.venv\Scripts\python.exe -m alembic upgrade head

# Run end-to-end Docker smoke test (requires Docker Desktop running)
docker compose -f docker-compose.s1.yml up -d
services\s1-incident-intake\.venv\Scripts\python.exe services/s9-ai-triage/scripts/smoke_test.py
docker compose -f docker-compose.s1.yml down
```
