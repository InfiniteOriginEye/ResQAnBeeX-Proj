"""Unit tests for the 22x13 RBAC permission matrix ported from libs/auth-guard."""

import pytest

from auth_guard import (
    ALL_ROLES,
    DEV_ROLE,
    PERMISSION_MATRIX,
    AccessLevel,
    ModuleCode,
    RoleCode,
    effective_level,
    get_access_level,
    has_access,
    level_satisfies,
    validate_matrix,
)


def test_role_and_module_counts():
    assert len(ALL_ROLES) == 22
    assert len(ModuleCode) == 13
    assert DEV_ROLE == RoleCode.DEV
    assert len(PERMISSION_MATRIX) == 23  # 22 operational roles + DEV


def test_matrix_complete_and_valid():
    validate_matrix()
    for role in [*ALL_ROLES, RoleCode.DEV]:
        assert role in PERMISSION_MATRIX
        assert set(PERMISSION_MATRIX[role].keys()) == set(ModuleCode)


def test_matches_ts_source_key_entries():
    # Verified directly against libs/auth-guard/src/permission-matrix.ts
    assert get_access_level(RoleCode.NDMA_APEX, ModuleCode.M3_APPROVAL) == AccessLevel.FULL
    assert get_access_level(RoleCode.NDMA_APEX, ModuleCode.M12_PLATFORM_ADMIN) == AccessLevel.READ
    assert get_access_level(RoleCode.NDMA_MON, ModuleCode.M4_SWARM_OPS) == AccessLevel.NONE
    assert get_access_level(RoleCode.NDMA_AUD, ModuleCode.M11_AUDIT_XAI) == AccessLevel.FULL
    assert get_access_level(RoleCode.SDMA_COM, ModuleCode.M4_SWARM_OPS) == AccessLevel.FULL
    assert get_access_level(RoleCode.SEOC_DUTY, ModuleCode.M1_INTAKE) == AccessLevel.WRITE
    assert get_access_level(RoleCode.SEOC_DUTY, ModuleCode.M2_TRIAGE) == AccessLevel.FULL
    assert get_access_level(RoleCode.SEOC_DUTY, ModuleCode.M12_PLATFORM_ADMIN) == AccessLevel.NONE
    assert get_access_level(RoleCode.SEOC_MISSN, ModuleCode.M3_APPROVAL) == AccessLevel.FULL
    assert get_access_level(RoleCode.DEOC_OPS, ModuleCode.M1_INTAKE) == AccessLevel.FULL
    assert get_access_level(RoleCode.BC_SWARM, ModuleCode.M1_INTAKE) == AccessLevel.NONE
    assert get_access_level(RoleCode.BC_SWARM, ModuleCode.M4_SWARM_OPS) == AccessLevel.FULL
    assert get_access_level(RoleCode.POL_112, ModuleCode.M1_INTAKE) == AccessLevel.FULL
    assert get_access_level(RoleCode.POL_112, ModuleCode.M2_TRIAGE) == AccessLevel.NONE
    assert get_access_level(RoleCode.CDAC_ADMIN, ModuleCode.M12_PLATFORM_ADMIN) == AccessLevel.FULL
    assert get_access_level(RoleCode.NIC_INFRA, ModuleCode.M12_PLATFORM_ADMIN) == AccessLevel.WRITE
    assert get_access_level(RoleCode.DGCA_AUD, ModuleCode.M4_SWARM_OPS) == AccessLevel.READ
    assert get_access_level(RoleCode.WPC_AUD, ModuleCode.M9_COMMS_MESH) == AccessLevel.READ
    assert get_access_level(RoleCode.FLD_RES, ModuleCode.M5_COP_TWIN) == AccessLevel.SCOPED
    assert get_access_level(RoleCode.MED_COORD, ModuleCode.M8_MEDICAL) == AccessLevel.FULL
    assert get_access_level(RoleCode.MED_COORD, ModuleCode.M4_SWARM_OPS) == AccessLevel.NONE
    # Explicit §4.6 spot-checks verified against TS MASTER_PERMISSION_MATRIX
    assert has_access(RoleCode.BC_SWARM, ModuleCode.M4_SWARM_OPS, AccessLevel.WRITE) is True
    assert has_access(RoleCode.BC_SWARM, ModuleCode.M3_APPROVAL, AccessLevel.WRITE) is False
    assert has_access(RoleCode.SEOC_DUTY, ModuleCode.M1_INTAKE, AccessLevel.WRITE) is True
    assert has_access(RoleCode.SEOC_DUTY, ModuleCode.M12_PLATFORM_ADMIN, AccessLevel.READ) is False
    assert has_access(RoleCode.POL_112, ModuleCode.M1_INTAKE, AccessLevel.WRITE) is True
    assert has_access(RoleCode.POL_112, ModuleCode.M4_SWARM_OPS, AccessLevel.READ) is False


def test_scoped_downgraded_to_read():
    assert effective_level(AccessLevel.SCOPED) == AccessLevel.READ
    assert effective_level(AccessLevel.FULL) == AccessLevel.FULL
    assert has_access(RoleCode.FLD_RES, ModuleCode.M5_COP_TWIN, AccessLevel.READ) is True
    assert has_access(RoleCode.FLD_RES, ModuleCode.M5_COP_TWIN, AccessLevel.WRITE) is False


def test_dev_has_full_access_everywhere():
    for module in ModuleCode:
        for level in AccessLevel:
            assert has_access(RoleCode.DEV, module, level) is True


@pytest.mark.parametrize(
    ("actual", "required", "expected"),
    [
        (AccessLevel.FULL, AccessLevel.WRITE, True),
        (AccessLevel.FULL, AccessLevel.READ, True),
        (AccessLevel.WRITE, AccessLevel.READ, True),
        (AccessLevel.WRITE, AccessLevel.FULL, False),
        (AccessLevel.READ, AccessLevel.WRITE, False),
        (AccessLevel.NONE, AccessLevel.READ, False),
    ],
)
def test_level_satisfies(actual, required, expected):
    assert level_satisfies(actual, required) is expected


def test_ts_matrix_exact_parity():
    """Verify every single one of the 22*13=286 cells matches permission-matrix.ts."""
    import pathlib
    import re

    ts_path = (
        pathlib.Path(__file__).resolve().parents[2] / "auth-guard" / "src" / "permission-matrix.ts"
    )
    text = ts_path.read_text(encoding="utf-8")
    role_blocks = re.findall(r"\[ROLE_CODES\.([A-Z0-9_]+)\]:\s*\{([^}]+)\}", text)
    assert len(role_blocks) == 22

    checked = 0
    for role_key, body in role_blocks:
        role = RoleCode[role_key]
        pairs = re.findall(r"(M\d+_[A-Z0-9_]+):\s*'([FWRS-])'", body)
        assert len(pairs) == 13, f"{role_key} had {len(pairs)} modules"
        for mod_key, lvl_val in pairs:
            assert PERMISSION_MATRIX[role][ModuleCode(mod_key)].value == lvl_val, (
                f"Mismatch at ({role.value}, {mod_key}): "
                f"py={PERMISSION_MATRIX[role][ModuleCode(mod_key)].value} ts={lvl_val}"
            )
            checked += 1
    assert checked == 286
