# Role-Based Access Control (RBAC)

ResQAnBeeX implements a **22-role × 13-module × 5-level** permission matrix.

- **Source of truth (TypeScript):** `libs/auth-guard/src/roles.ts` and `libs/auth-guard/src/permission-matrix.ts` (`MASTER_PERMISSION_MATRIX`). Note: `ModuleCode` and `AccessLevel` are defined inside `permission-matrix.ts` (there is no separate `modules.ts`).
- **Python port:** `libs/auth-guard-py/` (installed as package `auth-guard`, imported as `auth_guard`). Verified cell-for-cell against `permission-matrix.ts` (all `22 × 13 = 286` entries).

## 22 Operational Roles

- **National & State Command:** `NDMA-APEX`, `NDMA-MON`, `NDMA-AUD`, `SDMA-COM`, `SEOC-DUTY`, `SEOC-MISSN`
- **District, Camp & Field:** `DEOC-OPS`, `BC-IC`, `BC-SWARM`, `BC-RESCUE`, `BC-ROUTE`, `BC-COMMS`, `BC-LIAISON`, `FLD-CMDR`, `FLD-RES`, `MED-COORD`
- **Support & Technical:** `IMD-OPS`, `POL-112`, `CDAC-ADMIN`, `NIC-INFRA`, `DGCA-AUD`, `WPC-AUD`
- **Fallback (backward compatibility):** `DEV` — full access when `X-Role` header is omitted.

## 13 Modules

`M1_INTAKE`, `M2_TRIAGE`, `M3_APPROVAL`, `M4_SWARM_OPS`, `M5_COP_TWIN`,
`M6_SURVIVOR_BOARD`, `M7_TASKING_ROUTES`, `M8_MEDICAL`, `M9_COMMS_MESH`,
`M10_REPORTING_SITREP`, `M11_AUDIT_XAI`, `M12_PLATFORM_ADMIN`,
`M13_SIMULATION_TRAINING`.

## 5 Access Levels

| Level | Name | Behavior in Phase 27 |
|---|---|---|
| `F` | Full | Read + write + admin |
| `W` | Write | Read + write (no admin) |
| `R` | Read | Read-only |
| `S` | Scoped | Downgraded to `R` until row-level scoping lands (Phase 30+) |
| `-` | None | Denied (`403 Forbidden`) |

## Sending Headers

Requests include `X-API-Key` (authentication, where required) and optional `X-Role` (authorization):

```bash
curl -H "X-API-Key: dev-key-change-me" \
     -H "X-Role: SEOC-DUTY" \
     http://localhost:18001/api/v1/incidents
```

### Backward Compatibility

- **Missing `X-Role` header:** treated as `DEV` role (full access) and logs a warning (`auth.role_missing_defaulting_dev`). Preserves legacy API-key-only clients and all 405 existing tests.
- **Unknown `X-Role` value:** returns HTTP `400 Bad Request` (`Unknown role: ...`).
- **Insufficient role level:** returns HTTP `403 Forbidden` with `{"detail": {"error": "insufficient_permission", "role": ..., "module": ..., "required_level": ...}}`.
- **Ops endpoints (`/health`, `/metrics`):** open without role headers.

## Key Role Examples

- **`SEOC-DUTY`**: `W` on `M1_INTAKE` (submit/list incidents), `F` on `M2_TRIAGE` (review triage & dispatch), `W` on `M10_REPORTING_SITREP` (analytics), `-` on `M12_PLATFORM_ADMIN` (no DLQ/config/rollup admin).
- **`BC-SWARM`**: `F` on `M4_SWARM_OPS` (missions, lifecycle, bases/hazards, drones, telemetry, commands), `-` on `M1_INTAKE`, `-` on `M12_PLATFORM_ADMIN`.
- **`POL-112`**: `F` on `M1_INTAKE` (submit/read 112 incidents), `-` on `M2_TRIAGE`, `M4_SWARM_OPS`, `M10_REPORTING_SITREP`, `M12_PLATFORM_ADMIN`.
- **`DGCA-AUD`**: `R` on `M4_SWARM_OPS` (read missions, fleet-state, bases, hazards, telemetry, drones, orders) — denied `403` on mutations.
- **`NDMA-APEX`**: `R` on `M12_PLATFORM_ADMIN` per `MASTER_PERMISSION_MATRIX` (read config/drift/DLQ), denied `403` on admin mutations (`POST /sweep`, `POST /config-drift/check`, `POST /rollup/refresh`, DLQ replay/delete).
- **`CDAC-ADMIN`**: `F` on `M12_PLATFORM_ADMIN` (all DLQ, config drift, ML versions, rollup refresh, S8 subscriptions/deliveries).

## Endpoint → Module / Level Mapping

| Service | Endpoint | Module | Level |
|---|---|---|---|
| **S1** | `POST /api/v1/incidents` | `M1_INTAKE` | `W` |
| **S1** | `POST /webhooks/erss` | `M1_INTAKE` | `W` |
| **S1** | `GET /api/v1/incidents`, `GET /api/v1/incidents/{id}` | `M1_INTAKE` | `R` |
| **S1** | `GET /api/v1/admin/dlq`, `GET /api/v1/admin/dlq/{id}` | `M12_PLATFORM_ADMIN` | `R` |
| **S1** | `POST /api/v1/admin/dlq/{id}/replay`, `/bulk-replay`, `DELETE /{id}` | `M12_PLATFORM_ADMIN` | `W` |
| **S9** | `GET /api/v1/triage`, `GET /api/v1/triage/{id}` | `M2_TRIAGE` | `R` |
| **S9** | `GET /api/v1/admin/ml/versions`, `GET /api/v1/admin/dlq*` | `M12_PLATFORM_ADMIN` | `R` |
| **S9** | `POST /api/v1/admin/ml/switch`, `POST/DELETE /api/v1/admin/dlq*` | `M12_PLATFORM_ADMIN` | `W` |
| **S6** | `GET /api/v1/dispatch`, `GET /api/v1/dispatch/{id}` | `M2_TRIAGE` | `R` |
| **S6** | `GET /api/v1/bases`, `GET /api/v1/hazards` | `M4_SWARM_OPS` | `R` |
| **S6** | `GET /api/v1/admin/config-drift`, `GET /api/v1/admin/dlq*` | `M12_PLATFORM_ADMIN` | `R` |
| **S6** | `POST /api/v1/admin/config-drift/check`, `POST/DELETE /api/v1/admin/dlq*` | `M12_PLATFORM_ADMIN` | `W` |
| **S3** | `GET /api/v1/missions*`, `GET /api/v1/fleet-state` | `M4_SWARM_OPS` | `R` |
| **S3** | `POST /api/v1/missions/{id}/{complete,abort,in-progress,touch,extend}` | `M4_SWARM_OPS` | `W` |
| **S3** | `GET /api/v1/admin/config`, `GET /api/v1/admin/dlq*` | `M12_PLATFORM_ADMIN` | `R` |
| **S3** | `POST /api/v1/admin/sweep`, `POST/DELETE /api/v1/admin/dlq*` | `M12_PLATFORM_ADMIN` | `W` |
| **S8** | `GET /api/v1/subscriptions*`, `GET /api/v1/deliveries*`, `GET /api/v1/admin/dlq*` | `M12_PLATFORM_ADMIN` | `R` |
| **S8** | `POST/PATCH/DELETE /api/v1/subscriptions*`, `POST /deliveries/{id}/retry`, `POST/DELETE /admin/dlq*` | `M12_PLATFORM_ADMIN` | `W` |
| **S10** | `GET /api/v1/analytics/*` | `M10_REPORTING_SITREP` | `R` |
| **S10** | `GET /api/v1/admin/dlq*` | `M12_PLATFORM_ADMIN` | `R` |
| **S10** | `POST /api/v1/admin/rollup/refresh`, `POST/DELETE /api/v1/admin/dlq*` | `M12_PLATFORM_ADMIN` | `W` |
| **S4/S5** | `GET /api/v1/telemetry`, `GET /api/v1/drones*`, `GET /api/v1/command/{orders*,progress/*}` | `M4_SWARM_OPS` | `R` |
| **S4/S5** | `POST /api/v1/telemetry`, `POST /api/v1/drones`, `POST /api/v1/command/{dispatch,recall}` | `M4_SWARM_OPS` | `W` |
| **S4/S5** | `GET /api/v1/admin/dlq*` | `M12_PLATFORM_ADMIN` | `R` |
| **S4/S5** | `POST/DELETE /api/v1/admin/dlq*` | `M12_PLATFORM_ADMIN` | `W` |
| **All** | `GET /health`, `GET /metrics` | *(none)* | open |

*(Note: `GET /api/v1/incidents/{id}/events` was listed in the Phase 27 prompt table but does not exist in S1.)*

## Implementation Choice: `authorize()` vs `@requires()`

`auth_guard` provides both:
- **`authorize(module, level)`** — FastAPI dependency factory (**used across all 7 services** because it integrates cleanly with `slowapi` rate limiters, Pydantic body validation, path/query params, and OpenAPI schema generation without wrapper signature indirection).
- **`@requires(module, level)`** — decorator that injects `role: RoleCode = Depends(get_current_role)` via `inspect.signature` rewriting (exported and unit-tested in `libs/auth-guard-py/tests/test_decorators.py`).

## Known Limitations (Phase 27)

- **Header-based auth only:** `X-Role` is a request claim, not a signed JWT or session token. Acceptable for internal-network demos; production requires cryptographically signed tokens.
- **No district/state row-level scoping:** `S` (SCOPED) access is treated as `R` (READ) in Phase 27. Row-level filtering is deferred to Phase 30+.
- **No role-change audit log / session tracking:** role is evaluated per request.
- **No role-to-user mapping:** role is passed via header rather than looked up from a user store.
- **Frontends unchanged:** operator UIs continue sending `X-API-Key` only (`DEV` role) until Phase 29.

## Testing

```bash
# Unit tests for matrix (including exact 286-cell TS parity check)
pytest libs/auth-guard-py/tests -v

# Per-service RBAC tests
pytest services/s1-incident-intake/tests/test_rbac.py -v

# Cross-service E2E against running 7-service stack
python scripts/e2e_rbac.py
```
