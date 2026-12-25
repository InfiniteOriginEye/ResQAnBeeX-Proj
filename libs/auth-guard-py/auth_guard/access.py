"""Access levels ported from libs/auth-guard/src/permission-matrix.ts."""

from enum import Enum


class AccessLevel(str, Enum):
    """Five-level RBAC access hierarchy (F > W > R > S > -)."""

    FULL = "F"
    WRITE = "W"
    READ = "R"
    SCOPED = "S"
    NONE = "-"


ACCESS_ORDER: dict[AccessLevel, int] = {
    AccessLevel.FULL: 4,
    AccessLevel.WRITE: 3,
    AccessLevel.READ: 2,
    AccessLevel.SCOPED: 1,
    AccessLevel.NONE: 0,
}


def effective_level(actual: AccessLevel) -> AccessLevel:
    """Apply Phase 27 downgrade rule: SCOPED (S) is treated as READ (R).

    Note: The TypeScript reference `scope-checker.ts` allows self-scoped writes
    for `S`, but row-level ownership filtering is not implemented until Phase 30+.
    Until then, `S` grants read-only access without row scoping.
    """
    if actual == AccessLevel.SCOPED:
        return AccessLevel.READ
    return actual


def level_satisfies(actual: AccessLevel, required: AccessLevel) -> bool:
    """Return True if `actual` grants at least `required` access."""
    return ACCESS_ORDER[actual] >= ACCESS_ORDER[required]
