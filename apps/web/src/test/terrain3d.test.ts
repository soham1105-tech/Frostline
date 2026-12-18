import { describe, expect, it } from "vitest";
import type { DemGridResponse } from "@/lib/api";
import {
  BOARD_DEPTH,
  BOARD_WIDTH,
  computeTerrainPixelRgb,
  elevationToWorldY,
  latLonToWorld3D,
  sampleDemElevation,
} from "@/lib/terrainMath";

const MOCK_DEM: DemGridResponse = {
  district_code: "IN-HP-LS",
  provenance: "verified",
  source: "Registry of Open Data on AWS",
  dataset_url: "https://registry.opendata.aws/terrain-tiles/",
  zoom: 9,
  rows: 2,
  cols: 2,
  bounds: { south: 32.0, north: 33.0, west: 76.5, east: 78.5 },
  min_elevation_m: 2000,
  max_elevation_m: 6000,
  sha256: "a".repeat(64),
  fetched_at: "2026-12-18T00:00:00Z",
  // Row 0 (north): west=3000, east=5000; Row 1 (south): west=2000, east=4000
  elevations_m: [3000, 5000, 2000, 4000],
};

describe("3D Himalayan Terrain Math & Hypsometric Shading", () => {
  it("performs exact bilinear elevation sampling across geographic bounds", () => {
    expect(sampleDemElevation(MOCK_DEM, 33.0, 76.5)).toBeCloseTo(3000, 3);
    expect(sampleDemElevation(MOCK_DEM, 32.0, 78.5)).toBeCloseTo(4000, 3);
    // Exact center of the 4 corners: average of 3000, 5000, 2000, 4000 = 3500
    expect(sampleDemElevation(MOCK_DEM, 32.5, 77.5)).toBeCloseTo(3500, 3);
  });

  it("projects geographic coordinates onto centered 3D board world coordinates", () => {
    const center = latLonToWorld3D(MOCK_DEM, 32.5, 77.5, 2.0);
    expect(center.x).toBeCloseTo(0, 4);
    expect(center.z).toBeCloseTo(0, 4);
    expect(center.y).toBeCloseTo(elevationToWorldY(3500, 2.0), 4);

    const nw = latLonToWorld3D(MOCK_DEM, 33.0, 76.5, 1.0);
    expect(nw.x).toBeCloseTo(-BOARD_WIDTH / 2, 4);
    expect(nw.z).toBeCloseTo(-BOARD_DEPTH / 2, 4);
  });

  it("highlights freezing-level iso-band and brightens snowpack above freezing level", () => {
    const bare = computeTerrainPixelRgb(4200, {
      showContours: false,
      showSnowline: false,
      freezingLevelM: 3800,
      stormSnowfallCm: 40,
    });
    const snowed = computeTerrainPixelRgb(4200, {
      showContours: false,
      showSnowline: true,
      freezingLevelM: 3800,
      stormSnowfallCm: 40,
    });
    // Snowpack overlay increases luminance significantly above the freezing level
    expect(snowed[0] + snowed[1] + snowed[2]).toBeGreaterThan(bare[0] + bare[1] + bare[2] + 60);

    // At the exact freezing level (3800m), blue channel dominates the telemetry iso-line
    const isoLine = computeTerrainPixelRgb(3800, {
      showContours: false,
      showSnowline: true,
      freezingLevelM: 3800,
      stormSnowfallCm: 0,
    });
    expect(isoLine[2]).toBeGreaterThan(isoLine[0] + 40);
  });
});
