export const DURABLE_TOPICS = {
  INCIDENT_CREATED: 'incident.created',
  REPORT_VERIFIED: 'report.verified',
  TRIAGE_COMPLETED: 'triage.completed',
  MISSION_DRAFTED: 'mission.drafted',
  MISSION_APPROVED: 'mission.approved',
  MISSION_AUTOAPPROVED: 'mission.autoapproved',
  ENVELOPE_UPDATED: 'envelope.updated',
  ENVELOPE_BREAK_REQUESTED: 'envelope.break.requested',
  SWARM_LAUNCHED: 'swarm.launched',
  SWARM_ABORTED: 'swarm.aborted',
  LEGION_RETASKED: 'legion.retasked',
  DETECTION_RAISED: 'detection.raised',
  DETECTION_CONFIRMED: 'detection.confirmed',
  SURVIVOR_ADDED: 'survivor.added',
  SURVIVOR_CONFIRMED: 'survivor.confirmed',
  TASK_ASSIGNED: 'task.assigned',
  ROUTE_APPROVED: 'route.approved',
  MEDICAL_HANDOVER: 'medical.handover',
  INTERVENTION_RAISED: 'intervention.raised',
  INTERVENTION_RESOLVED: 'intervention.resolved',
  SITREP_PUBLISHED: 'sitrep.published',
} as const;

export const VOLATILE_TOPICS = {
  DRONE_TELEMETRY: 'drone.telemetry',
  MESH_LINKQUALITY: 'mesh.linkquality',
  DEVICE_HEARTBEAT: 'device.heartbeat',
} as const;

export type DurableTopic = (typeof DURABLE_TOPICS)[keyof typeof DURABLE_TOPICS];
export type VolatileTopic = (typeof VOLATILE_TOPICS)[keyof typeof VOLATILE_TOPICS];
