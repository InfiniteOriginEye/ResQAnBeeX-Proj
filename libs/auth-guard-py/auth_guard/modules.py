"""Module codes ported from libs/auth-guard/src/permission-matrix.ts."""

from enum import Enum


class ModuleCode(str, Enum):
    """The 13 ResQAnBeeX authorization modules."""

    M1_INTAKE = "M1_INTAKE"
    M2_TRIAGE = "M2_TRIAGE"
    M3_APPROVAL = "M3_APPROVAL"
    M4_SWARM_OPS = "M4_SWARM_OPS"
    M5_COP_TWIN = "M5_COP_TWIN"
    M6_SURVIVOR_BOARD = "M6_SURVIVOR_BOARD"
    M7_TASKING_ROUTES = "M7_TASKING_ROUTES"
    M8_MEDICAL = "M8_MEDICAL"
    M9_COMMS_MESH = "M9_COMMS_MESH"
    M10_REPORTING_SITREP = "M10_REPORTING_SITREP"
    M11_AUDIT_XAI = "M11_AUDIT_XAI"
    M12_PLATFORM_ADMIN = "M12_PLATFORM_ADMIN"
    M13_SIMULATION_TRAINING = "M13_SIMULATION_TRAINING"
