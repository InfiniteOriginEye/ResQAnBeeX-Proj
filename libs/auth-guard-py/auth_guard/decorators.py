"""RBAC endpoint decorator (`@requires`) alongside FastAPI `authorize()` dependency."""

from __future__ import annotations

import functools
import inspect
from collections.abc import Callable
from typing import Any

from fastapi import Depends, HTTPException, status

from .access import AccessLevel
from .dependencies import get_current_role
from .modules import ModuleCode
from .permissions import has_access
from .roles import RoleCode


def requires(
    module: ModuleCode, level: AccessLevel = AccessLevel.READ
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator that enforces RBAC on an async or sync FastAPI endpoint.

    Preserves the wrapped function's FastAPI parameter signature (including
    path/query/body params). Injects `role: RoleCode = Depends(get_current_role)`
    automatically when not already declared on the endpoint.
    """

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        sig = inspect.signature(func)
        accepts_role = "role" in sig.parameters
        is_async = inspect.iscoroutinefunction(func)

        def _check(role: RoleCode) -> None:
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

        if is_async:

            @functools.wraps(func)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                role = kwargs.get("role") if accepts_role else kwargs.pop("role")
                _check(role)
                return await func(*args, **kwargs)

            wrapper: Callable[..., Any] = async_wrapper
        else:

            @functools.wraps(func)
            def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
                role = kwargs.get("role") if accepts_role else kwargs.pop("role")
                _check(role)
                return func(*args, **kwargs)

            wrapper = sync_wrapper

        if not accepts_role:
            params = list(sig.parameters.values())
            params.append(
                inspect.Parameter(
                    "role",
                    inspect.Parameter.KEYWORD_ONLY,
                    default=Depends(get_current_role),
                    annotation=RoleCode,
                )
            )
            wrapper.__signature__ = sig.replace(parameters=params)  # type: ignore[attr-defined]

        func.__rbac_module__ = module  # type: ignore[attr-defined]
        func.__rbac_level__ = level  # type: ignore[attr-defined]
        wrapper.__rbac_module__ = module  # type: ignore[attr-defined]
        wrapper.__rbac_level__ = level  # type: ignore[attr-defined]
        return wrapper

    return decorator
