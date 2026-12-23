import { GeoCoordinate } from './incident';

export type DroneKind = 'ANT' | 'BEE' | 'MEDICATION' | 'COMMS_RELAY' | 'MAINTENANCE';

export type DroneOperationalState =
  | 'STAGED'
  | 'SORTIE_ACTIVE'
  | 'DOCKED_CHARGING'
  | 'ASSISTANCE_REQUIRED'
  | 'MAINTENANCE_OFFLINE'
  | 'LOST_CONTACT';

export interface Drone {
  id: string;
  legionId: string;
  kind: DroneKind;
  batteryPercentage: number;
  position: GeoCoordinate;
  state: DroneOperationalState;
  flightHours: number;
  lastTelemetryTimestamp: string;
}

export interface Legion {
  id: string;
  swarmId: string;
  specialization: 'SEARCH_AND_RESCUE' | 'ASSESSMENT' | 'MEDICAL' | 'LOGISTICS';
  assignedSectorGeo: GeoCoordinate[];
  activeDroneCount: number;
  legionCommanderAgentId: string;
}

export interface Swarm {
  id: string;
  motherDroneId: string;
  missionId: string;
  motherDronePosition: GeoCoordinate;
  motherDroneBattery: number;
  carrierHealthStatus: 'OPTIMAL' | 'DEGRADED' | 'CRITICAL';
  legions: Legion[];
}
