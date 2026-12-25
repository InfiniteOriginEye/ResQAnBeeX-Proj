"""FastAPI dependencies for extracting X-Role and enforcing RBAC."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status

from .access import AccessLevel
from .modules import ModuleCode
from .permissions import has_access
from .roles import RoleCode

log = logging.getLogger(__name__)


async def get_current_role(
    request: Request,
    x_role: Annotated[str | None, Header(alias="X-Role")] = None,
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> RoleCode:
    """Extract role from X-Role header.

    - Absent header -> DEV role (full access) + warning log (backward compat).
    - Unknown role value -> 400 Bad Request.
    """
    if x_role is None or x_role.strip() == "":
        log.warning(
            "auth.role_missing_defaulting_dev path=%s has_api_key=%s",
            request.url.path,
            bool(x_api_key),
        )
        return RoleCode.DEV
    try:
        return RoleCode(x_role.strip())
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown role: {x_role}",
        ) from exc


def authorize(
    module: ModuleCode,
    level: AccessLevel = AccessLevel.READ,
) -> Callable[..., RoleCode]:
    """Return a FastAPI dependency that verifies (role, module, level).

    Usage:
        @router.get("/api/v1/triage")
        async def list_triage(
            _role: RoleCode = Depends(authorize(ModuleCode.M2_TRIAGE, AccessLevel.READ)),
        ):
            ...
    """

    async def _check(role: RoleCode = Depends(get_current_role)) -> RoleCode:
        if not has_access(role, module, level):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error": "insufficient_permission",
                    "role": role.value,
                    "module": module.value,
                    "required_level": level.value,
                },
            )
        return role

    _check.__rbac_module__ = module  # type: ignore[attr-defined]
    _check.__rbac_level__ = level  # type: ignore[attr-defined]
    return _check


def require_module(
    module: ModuleCode, level: AccessLevel = AccessLevel.READ
) -> Callable[..., RoleCode]:
    """Alias for `authorize(module, level)` matching package export contract."""
    return authorize(module, level)
