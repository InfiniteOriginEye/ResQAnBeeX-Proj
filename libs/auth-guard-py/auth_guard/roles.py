"""Role codes ported from libs/auth-guard/src/roles.ts."""

from enum import Enum


class RoleCode(str, Enum):
    """22 operational roles plus DEV fallback for backward compatibility."""

    # National & State Command Roles (Table 5.2)
    NDMA_APEX = "NDMA-APEX"
    NDMA_MON = "NDMA-MON"
    NDMA_AUD = "NDMA-AUD"
    SDMA_COM = "SDMA-COM"
    SEOC_DUTY = "SEOC-DUTY"
    SEOC_MISSN = "SEOC-MISSN"

    # District, Camp & Field Roles (Table 5.3)
    DEOC_OPS = "DEOC-OPS"
    BC_IC = "BC-IC"
    BC_SWARM = "BC-SWARM"
    BC_RESCUE = "BC-RESCUE"
    BC_ROUTE = "BC-ROUTE"
    BC_COMMS = "BC-COMMS"
    BC_LIAISON = "BC-LIAISON"
    FLD_CMDR = "FLD-CMDR"
    FLD_RES = "FLD-RES"
    MED_COORD = "MED-COORD"

    # Support & Technical Roles (Table 5.4)
    IMD_OPS = "IMD-OPS"
    POL_112 = "POL-112"
    CDAC_ADMIN = "CDAC-ADMIN"
    NIC_INFRA = "NIC-INFRA"
    DGCA_AUD = "DGCA-AUD"
    WPC_AUD = "WPC-AUD"

    # Special fallback when no X-Role header is supplied (Phase 27 backward compat)
    DEV = "DEV"


DEV_ROLE = RoleCode.DEV
ALL_ROLES: list[RoleCode] = [r for r in RoleCode if r != RoleCode.DEV]
