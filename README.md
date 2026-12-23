# ResQAnBeeX (Project Swarm)
**Swarm Command & Control (SC&C) — Unified Autonomous Drone Rescue Platform**

[![Status: Active Development](https://img.shields.io/badge/Status-Active%20Development-blue.svg)](#)
[![Version: 1.0.0](https://img.shields.io/badge/Version-1.0.0-green.svg)](#)
[![Platform: India Sovereign](https://img.shields.io/badge/Platform-India%20NIC%20%2F%20Offline%20Edge-orange.svg)](#)

---

## 1. Executive Overview

**ResQAnBeeX** is an autonomous disaster-response operating system and swarm command-and-control platform. It solves the critical failure modes identified across 50 years of Indian disaster response: the first-six-hour situational blackout, search bottlenecks in rubble/floods, and fragmented inter-agency coordination.

The system pairs autonomous drone swarms (**Ant Drones** for sub-surface rubble scouting, **Bee Drones** for aerial mapping, and **Medication Drones** for first aid) with human rescue forces (**NDRF**, **SDRF**, and local responders) under a unified, real-time Common Operating Picture (COP).

---

## 2. Platform Architecture & Surfaces

The platform delivers one unified codebase across **5 Software Surfaces**:

| Surface | Description | Deployment Target | Primary Users |
| :--- | :--- | :--- | :--- |
| **S1. National Cloud** | Multi-tenant core: intake, triage, approval, national COP, audit lake | National Data Centre (NIC) | NDMA, SDMA/SEOC, DEOC |
| **S2. Camp Edge** | Offline-capable local stack, local Central Mother, sync engine | Ruggedized Base Camp Box (k3s) | Incident Commander, Swarm & Rescue Desks |
| **S3. Drone Agent Stack** | Mother Eye, Legion Commanders, Flight Control AI, ONNX inference | Carrier & Drone Runtimes | Autonomous swarms (supervised) |
| **S4. Mobile Field Apps** | Offline-first field execution, tasking, confirmation protocol | Android Rugged Devices / Phones | Field Commanders (`FLD-CMDR`), Rescuers (`FLD-RES`) |
| **S5. Simulation Engine** | Digital twin scenario engine, agent regression test harness | Cloud & Camp Edge | Trainers, Engineers, SDRF Drills |

---

## 3. Directory Layout

```
F:\ResQAnBeeX-Proj\
├── apps/
│   ├── web-consoles/         # Next.js multi-tenant dashboard suite (20 login-personalized consoles)
│   ├── mobile-field/         # Flutter offline-first Android application for field teams
│   ├── camp-edge-node/       # Base Camp edge daemon, local sync outbox & mesh gateway
│   └── simulator-app/        # 3D digital-twin simulation engine & drill runner
├── services/
│   ├── core-api/             # NestJS modular backend (M1, M3, M7, M8, M10, M12)
│   ├── ai-geo-service/       # Python FastAPI (XGBoost triage, LangGraph briefing, safe routing)
│   ├── swarm-telemetry/      # MQTT telemetry ingest & TimescaleDB hypertable writer (M4)
│   ├── detection-pipeline/   # Computer Vision, Thermal & Audio sensor fusion pipeline (M5, M6)
│   ├── audit-lake-service/   # Tamper-evident WORM audit lake with SHA-256 hash chaining (M11)
│   └── adapters/             # External connectors (112 ERSS CAD, IMD, DGCA NPNT, Bhuvan, 108 EMS)
├── drone-stack/
│   ├── mother-drone/         # Mother Eye (system steward) & Central Mother AI
│   ├── legion/               # Legion Commander AI & 5G mesh networking node
│   └── on-drone-firmware/    # Flight Control AI & ONNX edge detection runtime
├── libs/
│   ├── schemas/              # 26 Core Entity schemas (TypeScript interfaces & Pydantic models)
│   ├── auth-guard/           # Master Permission Matrix (22 roles, M1-M13) & ABAC scoping engine
│   ├── event-backbone/       # NATS JetStream client, durable and volatile topic definitions
│   └── ui-design-system/     # Tailwind theme tokens, fatigue-mode styling & 13 Indian languages
├── infrastructure/
│   ├── docker/               # Local developer stack (Postgres, Timescale, Redis, NATS, MinIO, Keycloak)
│   ├── k8s/                  # Kubernetes manifests for National NIC & State data centers
│   ├── camp-edge-k3s/        # Ruggedized k3s specs, Ansible automation, and recovery runbooks
│   └── terraform/            # Infrastructure-as-code for sovereign hosting
├── test/
│   ├── e2e/                  # End-to-end acceptance tests for 22 role personas
│   ├── chaos/                # Chaos testing (mesh drop, cloud loss, GPS spoof, power cycles)
│   └── simulation-drills/    # Golden scenario regression test suites
└── tools/
    ├── scripts/              # Development environment bootstrap & database seeders
    └── cli/                  # `scac` administrative and drill inspection CLI
```

---

## 4. Key Security & Governance Rules

1. **NDMA Apex Governance:** The NDMA holds national apex authority with a 4-step audited intervention ladder: *Observe*, *Advise*, *Override*, and *Lock*.
2. **Strict Human-in-the-Loop (HITL):** AI agents *only propose* (triage brief, swarm demand, candidate routes); statutory officers retain full approval authority.
3. **Field Confirmation Protocol:** Alerts are lowered in priority when victims enter safe zones, but **only cleared** upon geo-stamped field confirmation by a human rescuer.
4. **Append-Only WORM Audit Lake:** Every action, decision, override, and login is cryptographically chained and replicated to the NDMA Audit Cell.
5. **Degraded-Mode By Design:** Camp edges operate fully autonomously under the approved envelope if cloud connectivity drops, queueing changes for later idempotent sync.

---

## 5. Getting Started

### Prerequisites
- Node.js >= 20.0.0
- pnpm >= 9.0.0
- Python >= 3.11
- Docker Desktop with Compose support
- Flutter SDK (for mobile development)

### Quick Start
```bash
# 1. Clone & install root dependencies
pnpm install

# 2. Start local supporting infrastructure (DB, NATS, MinIO, Keycloak)
docker compose -f infrastructure/docker/docker-compose.dev.yml up -d

# 3. Bootstrap dev environment & seed database
powershell -ExecutionPolicy Bypass -File tools/scripts/init-dev.ps1

# 4. Run full dev pipeline
pnpm dev
```
