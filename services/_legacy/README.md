# Legacy Services (Pre-Phase-1)

These directories predate the current pipeline (Phases 1–24). They are archived here for historical reference and are **not** part of the active architecture. They are not referenced by any current test, script, or docker-compose file.

## Active services (current architecture)

- `services/s1-incident-intake/` — Incident intake (Phases 1–3)
- `services/s9-ai-triage/` — AI/ML triage (Phases 4, 15, 23)
- `services/s6-emergency-integration/` — Resource + hazard evaluation (Phases 5, 7, 11, 19, 24)
- `services/s3-swarm-command/` — Mission planning + lifecycle (Phases 6, 8, 10, 12, 13, 18, 24)
- `services/s8-notifications/` — Webhook notifications (Phase 17)
- `services/s10-analytics/` — Analytics + rollups (Phase 20)
- `services/s4s5-drone-stack/` — Drone telemetry + command (Phase 21)

## Archived (this directory)

- `adapters`
- `ai-geo-service`
- `audit-lake-service`
- `core-api`
- `detection-pipeline`
- `swarm-telemetry`

## To restore a legacy service

Move it back to `services/` and ensure it has a `README.md`, `.env.example`, `Dockerfile`, and `tests/` per the current repository standards.
