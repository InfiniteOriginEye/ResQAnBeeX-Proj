"""ResQAnBeeX RBAC guard library (Python port of libs/auth-guard)."""

from .access import ACCESS_ORDER, AccessLevel, effective_level, level_satisfies
from .decorators import requires
from .dependencies import authorize, get_current_role, require_module
from .modules import ModuleCode
from .permissions import PERMISSION_MATRIX, get_access_level, has_access, validate_matrix
from .roles import ALL_ROLES, DEV_ROLE, RoleCode

__all__ = [
    "ACCESS_ORDER",
    "ALL_ROLES",
    "DEV_ROLE",
    "PERMISSION_MATRIX",
    "AccessLevel",
    "ModuleCode",
    "RoleCode",
    "authorize",
    "effective_level",
    "get_access_level",
    "get_current_role",
    "has_access",
    "level_satisfies",
    "require_module",
    "requires",
    "validate_matrix",
]
