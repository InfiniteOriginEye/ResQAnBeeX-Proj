"""Static X-API-Key authentication dependency + Phase 27 RBAC re-exports for S2."""

import hashlib
import hmac
from typing import Annotated

from auth_guard import get_current_role
from fastapi import Header, HTTPException, Request, status

__all__ = ["get_current_role", "verify_api_key"]


def verify_api_key(
    request: Request,
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> str:
    settings = request.app.state.settings
    if not x_api_key or not hmac.compare_digest(x_api_key, settings.api_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Key",
        )
    return hashlib.sha256(x_api_key.encode("utf-8")).hexdigest()[:8]
