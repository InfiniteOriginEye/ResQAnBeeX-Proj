"""Static X-API-Key authentication dependency and audit hashing helper."""

import hashlib
import hmac
from typing import Annotated

from auth_guard import (
    PERMISSION_MATRIX,
    AccessLevel,
    ModuleCode,
    RoleCode,
    effective_level,
    get_current_role,
)
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status

from app.schemas import WhoAmIResponse

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

__all__ = ["api_key_rate_limit_key", "get_current_role", "router", "verify_api_key"]


@router.get("/whoami", response_model=WhoAmIResponse)
async def whoami(role: RoleCode = Depends(get_current_role)) -> WhoAmIResponse:
    """Return resolved role and effective 13-module access map (open discovery endpoint)."""
    modules: dict[str, str] = {}
    for module in ModuleCode:
        if role == RoleCode.DEV:
            level = AccessLevel.FULL
        else:
            actual = PERMISSION_MATRIX.get(role, {}).get(module, AccessLevel.NONE)
            level = effective_level(actual)
        modules[module.value] = level.value

    accessible = [mod for mod, lvl in modules.items() if lvl != "-"]
    writable = [mod for mod, lvl in modules.items() if lvl in ("F", "W")]
    return WhoAmIResponse(
        role=role.value,
        is_dev=(role == RoleCode.DEV),
        modules=modules,
        accessible_modules=accessible,
        writable_modules=writable,
    )


def verify_api_key(
    request: Request,
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> str:
    """Validate X-API-Key header and return truncated sha256 hash for audit logs."""
    settings = request.app.state.settings
    if not x_api_key or not hmac.compare_digest(x_api_key, settings.api_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Key",
        )
    return hashlib.sha256(x_api_key.encode("utf-8")).hexdigest()[:8]


def api_key_rate_limit_key(request: Request) -> str:
    """Rate-limit bucket key derived from X-API-Key hash (fallback to client IP)."""
    raw_key = request.headers.get("X-API-Key")
    if raw_key:
        return f"key:{hashlib.sha256(raw_key.encode('utf-8')).hexdigest()[:16]}"
    host = request.client.host if request.client else "unknown"
    return f"ip:{host}"
