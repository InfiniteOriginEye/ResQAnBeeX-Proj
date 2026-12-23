export type DisasterType =
  | 'FLASH_FLOOD'
  | 'RIVERINE_FLOOD'
  | 'URBAN_FLOOD'
  | 'LANDSLIDE'
  | 'GLOF'
  | 'EARTHQUAKE'
  | 'CYCLONE'
  | 'BUILDING_COLLAPSE'
  | 'INDUSTRIAL_GAS_LEAK'
  | 'TRANSPORT_MASS_CASUALTY';

export type IncidentSeverity = 'LEVEL_1' | 'LEVEL_2' | 'LEVEL_3';

export type IncidentPhase =
  | 'INTAKE'
  | 'TRIAGE'
  | 'MISSION_APPROVAL'
  | 'SWARM_DEPLOYMENT'
  | 'SEARCH_AND_RESCUE'
  | 'HANDOVER'
  | 'CLOSED';

export interface GeoCoordinate {
  latitude: number;
  longitude: number;
  altitudeMeters?: number;
}

export interface Incident {
  id: string;
  tenantId: string;
  sourceChannel: 'ERSS_112' | 'DEOC_FORM' | 'IMD_ALERT' | 'FIELD_REPORT' | 'CITIZEN_APP';
  disasterType: DisasterType;
  severity: IncidentSeverity;
  phase: IncidentPhase;
  title: string;
  locationName: string;
  epicenter: GeoCoordinate;
  affectedRadiusMeters: number;
  estimatedCasualties?: number;
  triageScore?: number;
  aiBrief?: string;
  createdAt: string;
  updatedAt: string;
  approvedBy?: string;
}
