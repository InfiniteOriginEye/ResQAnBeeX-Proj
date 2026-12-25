# BC-RESCUE Field Console

Read-only field coordination console (`BC-RESCUE`).

- **RBAC behavior (exact TS/Python matrix):** `BC-RESCUE` holds `M5_COP_TWIN=F`, `M6_SURVIVOR_BOARD=F`, `M7_TASKING_ROUTES=F`, `M8_MEDICAL=W`, `M10_REPORTING_SITREP=W`, `M2_TRIAGE=R`, **`M4_SWARM_OPS=-`**, **`M1_INTAKE=-`**.
- Therefore, when opened with `role: "BC-RESCUE"`, S3 mission reads and S1 incident reads return `403` and the console displays the graceful degradation banner instead of failing. Opening with `?role=SEOC-DUTY` or `?role=DEV` displays live missions, routes, and survivor estimates.
- M6 survivor board writes and M8 medical writes are Phase 30+.
- Smoke test: `node frontends/tier2-district-camp/bc-rescue/scripts/field-smoke.mjs`.
