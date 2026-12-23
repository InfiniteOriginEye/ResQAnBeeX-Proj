export const ROLE_CODES = {
  // National & State Command Roles
  NDMA_APEX: 'NDMA-APEX',
  NDMA_MON: 'NDMA-MON',
  NDMA_AUD: 'NDMA-AUD',
  SDMA_COM: 'SDMA-COM',
  SEOC_DUTY: 'SEOC-DUTY',
  SEOC_MISSN: 'SEOC-MISSN',

  // District, Camp & Field Roles
  DEOC_OPS: 'DEOC-OPS',
  BC_IC: 'BC-IC',
  BC_SWARM: 'BC-SWARM',
  BC_RESCUE: 'BC-RESCUE',
  BC_ROUTE: 'BC-ROUTE',
  BC_COMMS: 'BC-COMMS',
  BC_LIAISON: 'BC-LIAISON',
  FLD_CMDR: 'FLD-CMDR',
  FLD_RES: 'FLD-RES',
  MED_COORD: 'MED-COORD',

  // Support & Technical Roles
  IMD_OPS: 'IMD-OPS',
  POL_112: 'POL-112',
  CDAC_ADMIN: 'CDAC-ADMIN',
  NIC_INFRA: 'NIC-INFRA',
  DGCA_AUD: 'DGCA-AUD',
  WPC_AUD: 'WPC-AUD',
} as const;

export type RoleCode = (typeof ROLE_CODES)[keyof typeof ROLE_CODES];
