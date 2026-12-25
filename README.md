# ResQAnBeeX (Project Swarm)
**Swarm Command & Control (SC&C) — Unified Autonomous Drone Rescue Platform**

[![Version: v1.0.0](https://img.shields.io/badge/Version-v1.0.0-green.svg)](#)
[![Platform: India Sovereign](https://img.shields.io/badge/Platform-India%20NIC%20%2F%20Offline%20Edge-orange.svg)](#)

---

## Executive Overview

**ResQAnBeeX** is an autonomous disaster-response operating system and swarm command-and-control platform solving the first-six-hour situational blackout, search bottlenecks in rubble/floods, and fragmented inter-agency coordination across **7 Indian cities** (Bengaluru, Chennai, Delhi, Hyderabad, Kolkata, Mumbai, Pune).

---

## Architecture

Seven operational services compose the active pipeline:

| Service | Role | Phases | Host Port |
|---|---|---|---|
| `s1-incident-intake` | Ingest, validate, enrich, persist, publish | 1–3 | `18001` |
| `s9-ai-triage` | AI/ML triage, versioning, drift detection | 4, 15, 23 | `18009` |
| `s6-emergency-integration` | Resource + hazard evaluation, bootstrap, config drift | 5, 7, 11, 19, 24 | `18006` |
| `s3-swarm-command` | Mission planning, spillover, lifecycle, auto-timeout | 6, 8, 10, 12, 13, 18, 24 | `18003` |
| `s4s5-drone-stack` | Drone telemetry receiver + command dispatcher | 21 | `18004` |
| `s8-notifications` | HMAC-signed webhook fan-out to external systems | 17 | `18008` |
| `s10-analytics` | Event rollups, SLA percentiles, reporting APIs | 20 | `18010` |

> **Note:** S4 and S5 are combined into `s4s5-drone-stack` for demo simplicity — see [services/s4s5-drone-stack/README.md](services/s4s5-drone-stack/README.md).

## Pipeline Flow

```text
Citizen / ERSS / IMD  →  S1  →  S9  →  S6  →  S3  →  S4/S5  →  drones
                                                        ↓
                                                  mission.completed
                                                        ↓
                                                     S8 (webhooks)
                                                        ↓
                                                   S10 (analytics)
```

## Quick Start

```bash
docker compose -f docker-compose.s1.yml up -d
# Wait for healthchecks (~30s)
cd frontends && python -m http.server 8000
# Open: http://localhost:8000/shared/map.html
```

## Operator Tooling (`frontends/shared/`)

- `map.html` — Live operational map (Leaflet + incident/mission/base/hazard overlays)
- `history.html` — Mission history + per-mission audit timeline
- `dlq.html` — Unified DLQ monitor across all 7 services
- `analytics.html` — Analytics dashboard (S10 reports + Chart.js with table fallback)
- `s1-incident-widget.js` — Embeddable incident intake widget

Maintained consoles with links to all shared tools: `frontends/tier1-state-agencies/seoc-duty/` and `frontends/tier2-district-camp/pol-112/`. See [frontends/README.md](frontends/README.md).

## Per-Service Docs

- [services/s1-incident-intake/README.md](services/s1-incident-intake/README.md)
- [services/s9-ai-triage/README.md](services/s9-ai-triage/README.md)
- [services/s6-emergency-integration/README.md](services/s6-emergency-integration/README.md)
- [services/s3-swarm-command/README.md](services/s3-swarm-command/README.md)
- [services/s8-notifications/README.md](services/s8-notifications/README.md)
- [services/s10-analytics/README.md](services/s10-analytics/README.md)
- [services/s4s5-drone-stack/README.md](services/s4s5-drone-stack/README.md)

## Testing

```bash
# Per-service (use S1 venv or service environment)
pytest services/s1-incident-intake/tests -v
pytest services/s9-ai-triage/tests --ignore=tests/test_api.py -v
pytest services/s6-emergency-integration/tests -v
pytest services/s3-swarm-command/tests -v
pytest services/s8-notifications/tests -v
pytest services/s10-analytics/tests -v
pytest services/s4s5-drone-stack/tests -v

# Frontend smoke tests
node frontends/shared/scripts/map-smoke.mjs
node frontends/shared/scripts/history-smoke.mjs
node frontends/shared/scripts/dlq-smoke.mjs
node frontends/shared/scripts/analytics-smoke.mjs
```

## Key Security & Governance Rules

1. **NDMA Apex Governance:** 4-step audited intervention ladder (*Observe*, *Advise*, *Override*, *Lock*).
2. **Strict Human-in-the-Loop (HITL):** AI proposes triage/allocations; statutory officers retain control.
3. **Append-Only Audit Trails:** Mission lifecycle events and dead-letter queue replay actions are audited.
4. **Zero-Trust Auth:** Static `X-API-Key` on mutating/admin endpoints and HMAC-SHA256 webhooks.

## Repository Structure

- `services/` — 7 active services + `_legacy/` (pre-Phase-1 archived)
- `frontends/` — 2 maintained consoles, 20 legacy consoles, and `shared/` operational tooling
- `scripts/` — CLI tools (`dlq_cli.py`, `config_drift_cli.py`, `ml_retrain.py`, `ml_promote.py`, `simulate_drones.py`, `audit_repo.py`), validators, and E2E smoke tests
- `monitoring/` — Prometheus alert rules (`alerts.yml`) and rule tests
- `docs/` — Repository audit reports (`AUDIT.md`, `AUDIT-POST-PHASE25.md`)
- `libs/` — Shared TypeScript libraries (pre-Phase-1)

## Legacy Services

Pre-Phase-1 service directories (`adapters`, `ai-geo-service`, `audit-lake-service`, `core-api`, `detection-pipeline`, `swarm-telemetry`) are archived under [services/_legacy/README.md](services/_legacy/README.md). They are not part of the active architecture.

## License

Proprietary — see [LICENSE](LICENSE).
