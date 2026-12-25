# auth-guard-py

Python port of the ResQAnBeeX 22-role × 13-module × 5-level RBAC permission matrix (`libs/auth-guard`).

## Installation

```bash
pip install -e libs/auth-guard-py
```

## Usage

### Recommended: `authorize()` FastAPI dependency

```python
from fastapi import Depends
from auth_guard import AccessLevel, ModuleCode, RoleCode, authorize

@router.post("/api/v1/incidents")
async def create_incident(
    _role: RoleCode = Depends(authorize(ModuleCode.M1_INTAKE, AccessLevel.WRITE)),
):
    ...
```

### Alternative: `@requires()` decorator

```python
from auth_guard import AccessLevel, ModuleCode, requires

@router.get("/api/v1/triage")
@requires(ModuleCode.M2_TRIAGE, AccessLevel.READ)
async def list_triage():
    ...
```

## Backward Compatibility

Requests without an `X-Role` header default to `RoleCode.DEV` (full access) and emit a warning log (`auth.role_missing_defaulting_dev`). Unknown role values return HTTP `400 Bad Request`.

## Known Limitations (Phase 27)

- Header-based auth only (`X-Role` is a claim, not a signed JWT).
- `SCOPED` (`S`) access is downgraded to `READ` (`R`) until row-level scoping lands in Phase 30+.
- No audit log of role changes or session tracking.
- Frontends continue sending `X-API-Key` only (`DEV` role) until Phase 29.
