import { GeoCoordinate } from './incident';

export type TaskStatus = 'PENDING_APPROVAL' | 'ASSIGNED' | 'EN_ROUTE' | 'ON_SCENE' | 'COMPLETED' | 'BLOCKED';

export interface RouteWaypoint {
  coordinate: GeoCoordinate;
  order: number;
  safetyScore: number;
  hazardWarnings: string[];
}

export interface ApprovedRoute {
  version: number;
  waypoints: RouteWaypoint[];
  estimatedTransitMinutes: number;
  approvedByOfficerId: string;
}

export interface RescueTask {
  id: string;
  missionId: string;
  survivorId: string;
  assignedTeamId: string;
  leadRescuerId: string;
  status: TaskStatus;
  approvedRoute: ApprovedRoute;
  createdAt: string;
  updatedAt: string;
  completedAt?: string;
  fieldConfirmationGeoStamped?: GeoCoordinate;
}
