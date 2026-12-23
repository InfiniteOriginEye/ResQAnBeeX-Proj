import { GeoCoordinate } from './incident';

export type SurvivorConfidenceTier = 'CONFIRMED' | 'LIKELY' | 'POSSIBLE';
export type SurvivorStatus = 'DETECTED' | 'ASSIGNED' | 'IN_RESCUE' | 'IN_SAFE_ZONE' | 'CONFIRMED_SAFE' | 'DECEASED';

export interface DetectionSensorHits {
  computerVisionConfidence?: number;
  thermalHeatDeltaCelsius?: number;
  acousticDistressScore?: number;
}

export interface Survivor {
  id: string;
  incidentId: string;
  legionId: string;
  location: GeoCoordinate;
  confidenceTier: SurvivorConfidenceTier;
  status: SurvivorStatus;
  detectedAt: string;
  detectionHits: DetectionSensorHits;
  preferredLanguage?: string;
  medicalUrgency: 'RED_CRITICAL' | 'YELLOW_INJURED' | 'GREY_DECEASED' | 'GREEN_UNINJURED';
  assignedRescueTeamId?: string;
  fieldConfirmationTimestamp?: string;
  fieldConfirmingRescuerId?: string;
}
