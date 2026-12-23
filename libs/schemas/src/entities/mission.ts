import { GeoCoordinate } from './incident';

export type MissionStatus = 'DRAFT' | 'APPROVED' | 'ACTIVE' | 'RECALLING' | 'CONCLUDED' | 'ABORTED';

export interface MissionEnvelope {
  maxDronesAllocated: number;
  allowedTaskTypes: string[];
  geofencePolygon: GeoCoordinate[];
  safeZoneRadiusMeters: number;
  warningRadiusMeters: number;
  maxMissionDurationHours: number;
  autoApproveSlaMinutes: number;
}

export interface Mission {
  id: string;
  incidentId: string;
  stateTenant: string;
  assignedBaseCampId: string;
  status: MissionStatus;
  envelope: MissionEnvelope;
  roeTemplateId: string;
  assignedSwarms: string[];
  assignedHumanTeams: string[];
  approvingOfficerId?: string;
  approvedAt?: string;
  nationalOverrideFlag: boolean;
  overrideReason?: string;
}
