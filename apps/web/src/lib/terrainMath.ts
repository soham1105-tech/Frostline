/**
 * Pure geographic-to-3D projection, bilinear AWS DEM sampling, and Survey-of-India
 * hypsometric + freezing-level color calculations for the 3D Himalayan Terrain Board.
 */

import type { DemGridResponse } from "@/lib/api";

export const BOARD_WIDTH = 24.0;
export const BOARD_DEPTH = 13.9;
export const BASE_ELEVATION_M = 800.0;
// True horizontal scale: ~188 km across 24 world units => 1000m vertical = 0.128 world units
export const TRUE_VERTICAL_UNIT_PER_M = 0.000128;

export interface WorldPoint3D {
  x: number;
  y: number;
  z: number;
}

/** Map geographic (lat, lon) to normalized UV in [0, 1] across DEM bounds. */
export function latLonToUv(
  lat: number,
  lon: number,
  bounds: DemGridResponse["bounds"]
): { u: number; v: number } {
  const u = (lon - bounds.west) / (bounds.east - bounds.west);
  // v=0 at north (row 0), v=1 at south (row rows-1)
  const v = (bounds.north - lat) / (bounds.north - bounds.south);
  return {
    u: Math.max(0, Math.min(1, u)),
    v: Math.max(0, Math.min(1, v)),
  };
}

/** Bilinear elevation interpolation (meters) directly from the verified AWS DEM matrix. */
export function sampleDemElevation(dem: DemGridResponse, lat: number, lon: number): number {
  const { u, v } = latLonToUv(lat, lon, dem.bounds);
  const colF = u * (dem.cols - 1);
  const rowF = v * (dem.rows - 1);

  const c0 = Math.floor(colF);
  const r0 = Math.floor(rowF);
  const c1 = Math.min(dem.cols - 1, c0 + 1);
  const r1 = Math.min(dem.rows - 1, r0 + 1);

  const dc = colF - c0;
  const dr = rowF - r0;

  const e00 = dem.elevations_m[r0 * dem.cols + c0] ?? BASE_ELEVATION_M;
  const e10 = dem.elevations_m[r0 * dem.cols + c1] ?? e00;
  const e01 = dem.elevations_m[r1 * dem.cols + c0] ?? e00;
  const e11 = dem.elevations_m[r1 * dem.cols + c1] ?? e00;

  const top = e00 * (1 - dc) + e10 * dc;
  const bot = e01 * (1 - dc) + e11 * dc;
  return top * (1 - dr) + bot * dr;
}

/** Convert elevation in meters to Three.js world Y height given vertical exaggeration. */
export function elevationToWorldY(elevationM: number, exaggeration: number): number {
  const relM = Math.max(0, elevationM - BASE_ELEVATION_M);
  return relM * TRUE_VERTICAL_UNIT_PER_M * exaggeration;
}

/** Project geographic (lat, lon, optional elevation) onto the 3D terrain surface. */
export function latLonToWorld3D(
  dem: DemGridResponse,
  lat: number,
  lon: number,
  exaggeration: number,
  yOffset = 0,
  overrideElevationM?: number
): WorldPoint3D {
  const { u, v } = latLonToUv(lat, lon, dem.bounds);
  const x = (u - 0.5) * BOARD_WIDTH;
  const z = (v - 0.5) * BOARD_DEPTH;
  const elev = overrideElevationM ?? sampleDemElevation(dem, lat, lon);
  const y = elevationToWorldY(elev, exaggeration) + yOffset;
  return { x, y, z };
}

function lerp(a: number, b: number, t: number): number {
  return a + (b - a) * Math.max(0, Math.min(1, t));
}

function lerpRgb(
  c1: [number, number, number],
  c2: [number, number, number],
  t: number
): [number, number, number] {
  return [lerp(c1[0], c2[0], t), lerp(c1[1], c2[1], t), lerp(c1[2], c2[2], t)];
}

// Light-Theme Alpine Field Intelligence Hypsometric Stops (RGB 0..255)
const STOP_DEEP_VALLEY: [number, number, number] = [146, 156, 130]; // warm alpine sage
const STOP_VALLEY_FLOOR: [number, number, number] = [184, 190, 170]; // Sepal L447 mist
const STOP_MID_SLOPE: [number, number, number] = [204, 199, 185]; // warm Himalayan sandstone
const STOP_HIGH_RIDGE: [number, number, number] = [168, 169, 163]; // alpine granite slate
const STOP_ALPINE_SNOW: [number, number, number] = [226, 232, 236]; // high snowfield
const STOP_GLACIAL_PEAK: [number, number, number] = [248, 250, 252]; // summit snow
const STOP_FREEZE_BAND: [number, number, number] = [3, 105, 161]; // crisp telemetry cyan-blue
const STOP_CONTOUR_SEPAL: [number, number, number] = [108, 112, 90]; // deep Sepal contour ink

/**
 * Compute sunlit Survey-of-India hypsometric RGB [0..255] with optional 250m contours
 * and dynamic freezing-level snowline overlay.
 */
export function computeTerrainPixelRgb(
  elevationM: number,
  options: {
    showContours: boolean;
    showSnowline: boolean;
    freezingLevelM: number | null;
    stormSnowfallCm: number;
  }
): [number, number, number] {
  let rgb: [number, number, number];
  if (elevationM < 2600) {
    rgb = lerpRgb(STOP_DEEP_VALLEY, STOP_VALLEY_FLOOR, (elevationM - 1200) / 1400);
  } else if (elevationM < 3500) {
    rgb = lerpRgb(STOP_VALLEY_FLOOR, STOP_MID_SLOPE, (elevationM - 2600) / 900);
  } else if (elevationM < 4400) {
    rgb = lerpRgb(STOP_MID_SLOPE, STOP_HIGH_RIDGE, (elevationM - 3500) / 900);
  } else if (elevationM < 5200) {
    rgb = lerpRgb(STOP_HIGH_RIDGE, STOP_ALPINE_SNOW, (elevationM - 4400) / 800);
  } else {
    rgb = lerpRgb(STOP_ALPINE_SNOW, STOP_GLACIAL_PEAK, (elevationM - 5200) / 1100);
  }

  // Dynamic Freezing-Level Snowpack Overlay (live Open-Meteo or Digital Twin storm)
  if (options.showSnowline && options.freezingLevelM !== null) {
    const delta = elevationM - options.freezingLevelM;
    if (Math.abs(delta) <= 28) {
      // Razor-sharp freezing-level iso-line
      rgb = lerpRgb(rgb, STOP_FREEZE_BAND, 0.72);
    } else if (delta > 28) {
      const snowBlend = Math.min(
        0.78,
        0.22 + (delta / 1600) * 0.4 + Math.min(0.28, options.stormSnowfallCm / 120)
      );
      rgb = lerpRgb(rgb, STOP_GLACIAL_PEAK, snowBlend);
    }
  }

  // Survey-of-India 250m / 1000m Topographic Contour Lines
  if (options.showContours) {
    const mod1000 = Math.abs(elevationM % 1000);
    const mod250 = Math.abs(elevationM % 250);
    if (mod1000 < 14 || mod1000 > 986) {
      rgb = lerpRgb(rgb, STOP_CONTOUR_SEPAL, 0.42);
    } else if (mod250 < 10 || mod250 > 240) {
      rgb = lerpRgb(rgb, STOP_CONTOUR_SEPAL, 0.19);
    }
  }

  return [Math.round(rgb[0]), Math.round(rgb[1]), Math.round(rgb[2])];
}
