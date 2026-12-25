"""Static X-API-Key authentication dependency and audit hashing helper."""

import hashlib
import hmac
from typing import Annotated

from auth_guard import get_current_role
from fastapi import Header, HTTPException, Request, status

__all__ = ["api_key_rate_limit_key", "get_current_role", "verify_api_key"]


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
