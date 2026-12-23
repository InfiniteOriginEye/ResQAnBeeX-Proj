import { RoleCode, ROLE_CODES } from './roles';
import { AccessLevel, ModuleCode, MASTER_PERMISSION_MATRIX } from './permission-matrix';

export type ScopeType = 'NATIONAL' | 'STATE' | 'DISTRICT' | 'INCIDENT' | 'SECTOR' | 'UNIT' | 'SELF';

export interface UserContext {
  userId: string;
  role: RoleCode;
  tenantId: string; // 'NDMA_ROOT' or state code e.g. 'STATE_KERALA'
  activeIncidentId?: string;
  assignedUnitId?: string;
  assignedSectorId?: string;
  isBreakGlassElevated?: boolean;
}

export interface ResourceContext {
  tenantId: string;
  incidentId?: string;
  unitId?: string;
  sectorId?: string;
  ownerId?: string;
}

export class ScopeChecker {
  /**
   * Evaluates coarse-grained RBAC permission matrix
   */
  static getRoleModuleAccess(role: RoleCode, module: ModuleCode): AccessLevel {
    return MASTER_PERMISSION_MATRIX[role]?.[module] ?? '-';
  }

  /**
   * Evaluates fine-grained ABAC scope attributes
   */
  static isAllowed(
    user: UserContext,
    resource: ResourceContext,
    module: ModuleCode,
    requiredAccess: 'READ' | 'WRITE'
  ): boolean {
    const roleAccess = this.getRoleModuleAccess(user.role, module);

    if (roleAccess === '-') {
      return false;
    }

    // National Apex holds override rights across all tenants
    if (user.role === ROLE_CODES.NDMA_APEX) {
      return true;
    }

    // Tenant boundary: states cannot see each other's data
    if (user.tenantId !== 'NDMA_ROOT' && user.tenantId !== resource.tenantId) {
      return false;
    }

    // Self-scoping rules for rescuers (FLD-RES)
    if (roleAccess === 'S') {
      if (resource.ownerId && resource.ownerId !== user.userId) {
        return false;
      }
    }

    // Unit-scoping rules for Field Commanders (FLD-CMDR)
    if (user.role === ROLE_CODES.FLD_CMDR && resource.unitId) {
      if (resource.unitId !== user.assignedUnitId) {
        return false;
      }
    }

    // Write access verification
    if (requiredAccess === 'WRITE' && roleAccess !== 'F' && roleAccess !== 'W' && roleAccess !== 'S') {
      return false;
    }

    return true;
  }
}
