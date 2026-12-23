export type DisplayDensity = 'NORMAL' | 'FATIGUE_LOW_DENSITY';

export const DENSITY_SETTINGS = {
  NORMAL: {
    fontScale: 1.0,
    spacingMultiplier: 1.0,
    maxSimultaneousWidgets: 8,
  },
  FATIGUE_LOW_DENSITY: {
    fontScale: 1.3,
    spacingMultiplier: 1.5,
    maxSimultaneousWidgets: 4,
  },
} as const;
