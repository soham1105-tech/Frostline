import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { HimalayanMap } from "@/components/HimalayanMap";

describe("HimalayanMap — Free Real-Time Multi-Layer Map", () => {
  it("renders all four free zero-key basemap modes plus Live Radar and My GPS controls", () => {
    render(
      <HimalayanMap
        geojson={{
          type: "FeatureCollection",
          metadata: {
            district_code: "IN-HP-LS",
            district_name: "Lahaul-Spiti",
            feature_count: 1,
            geometry_provenance: "verified",
          },
          features: [
            {
              type: "Feature",
              id: "settlement:LS-KEYLONG",
              geometry: { type: "Point", coordinates: [77.0317, 32.5708] },
              properties: {
                layer: "settlement",
                code: "LS-KEYLONG",
                name: "Keylong",
                elevation_m: 3080,
                valley: "Chandra-Bhaga",
              },
            },
          ],
        }}
        isolation={[]}
        weather={[
          {
            settlement_code: "LS-KEYLONG",
            settlement_name: "Keylong",
            valley: "Chandra-Bhaga",
            elevation_m: 3080,
            freshness_status: "fresh",
            age_minutes: 5,
            latest_snapshot: {
              provenance: "live",
              observation_type: "forecast",
              is_forecast: true,
              temperature_c: -4.2,
              apparent_temperature_c: -8.1,
              snowfall_cm: 1.4,
              snow_depth_m: 0.2,
              wind_speed_kmh: 18,
              wind_gusts_kmh: 28,
              freezing_level_m: 2600,
              next_24h_snowfall_cm: 3.5,
              next_24h_min_temp_c: -9.0,
              fetched_at: new Date().toISOString(),
            },
          },
        ]}
        reports={[]}
        liveTick={1}
      />
    );

    expect(screen.getByRole("button", { name: "Terrain" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Satellite" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Hills" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Roads" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Rain & Snow/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /My Location/i })).toBeInTheDocument();

    // Switching basemaps must work cleanly without requiring any API key
    fireEvent.click(screen.getByRole("button", { name: "Satellite" }));
    fireEvent.click(screen.getByRole("button", { name: "Hills" }));
    fireEvent.click(screen.getByRole("button", { name: "Roads" }));

    expect(screen.getByRole("button", { name: "Roads" }).className).toContain("bg-[#0D0F0E]");
  });

  it("handles missing browser geolocation gracefully without fabricating coordinates", () => {
    const originalGeo = navigator.geolocation;
    Object.defineProperty(navigator, "geolocation", {
      value: undefined,
      configurable: true,
    });

    render(<HimalayanMap geojson={null} isolation={[]} reports={[]} />);
    fireEvent.click(screen.getByRole("button", { name: /My Location/i }));
    expect(screen.getByText(/Location is not available on this device/i)).toBeInTheDocument();

    Object.defineProperty(navigator, "geolocation", {
      value: originalGeo,
      configurable: true,
    });
    vi.restoreAllMocks();
  });
});
