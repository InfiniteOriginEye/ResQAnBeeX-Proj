export type AuditActionType =
  | 'LOGIN_SUCCESS'
  | 'LOGIN_DENIED'
  | 'ROLE_ELEVATED_BREAK_GLASS'
  | 'TRIAGE_SCORED'
  | 'MISSION_DRAFTED'
  | 'MISSION_APPROVED'
  | 'MISSION_AUTOAPPROVED'
  | 'NDMA_OBSERVE'
  | 'NDMA_ADVISE'
  | 'NDMA_OVERRIDE'
  | 'NDMA_LOCK'
  | 'SWARM_LAUNCH'
  | 'SWARM_ABORT'
  | 'SURVIVOR_DETECTED'
  | 'SURVIVOR_FIELD_CONFIRMED'
  | 'TASK_ASSIGNED'
  | 'MEDICAL_HANDOVER';

export interface AuditEvent {
  eventId: string;
  timestamp: string;
  actorId: string;
  actorRole: string;
  tenantId: string;
  scope: string;
  action: AuditActionType;
  targetEntityId: string;
  targetEntityType: string;
  payloadSummary: Record<string, unknown>;
  previousEventHash: string;
  currentEventHash: string; // SHA-256 of canonical representation + previous hash
}
