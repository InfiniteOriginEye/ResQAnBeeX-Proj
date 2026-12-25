# BC-SWARM Tactical Console

Role-scoped console (`BC-SWARM`, `M4_SWARM_OPS=F`) served at `http://localhost:8000/bc-swarm/tactical.html` (or `/tier2-district-camp/bc-swarm/tactical.html` depending on server root).

- Displays active and recent S3 missions, S3 fleet-state across 7 bases, and a Leaflet tactical map with S6 bases/hazards and S4/S5 drone telemetry (polled every 5s).
- Lifecycle buttons (`In Progress`, `Touch`, `Extend`, `Complete`, `Abort`) enable only when `ConsoleNav.canWrite("M4_SWARM_OPS")` is true.
- Smoke test: `node frontends/tier2-district-camp/bc-swarm/scripts/tactical-smoke.mjs`.
- Known limitations: no formation controls, no telemetry WebSocket, desktop-first layout.
