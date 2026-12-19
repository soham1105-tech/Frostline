import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { GeospatialIntelligencePanel } from "@/components/GeospatialIntelligencePanel";
import type { DistrictGeospatialIntelligence, SettlementEvacuationPlan } from "@/lib/api";

const mockIntelligence: DistrictGeospatialIntelligence = {
  district_code: "IN-HP-LS",
  evaluated_at: "2026-12-19T12:00:00Z",
  methodology_version: "frostline-geospatial-intelligence-v1.0",
  deterministic_offline_capable: true,
  requires_human_approval: true,
  advisory_notice: "Human approval mandatory.",
  total_verified_or_census_population_exposed: 340,
  verified_population_settlements: 1,
  census_fallback_settlements: 0,
  confirmed_blocked_roads: 1,
  suspected_blocked_roads: 1,
  cut_off_settlements: 0,
  blocked_roads: [
    {
      segment_code: "RD-LOSAR-KAZA",
      segment_name: "Losar – Kaza NH-505",
      highway_ref: "NH-505",
      from_node_code: "LS-LOSAR",
      to_node_code: "LS-KAZA",
      pass_code: null,
      official_status: "unknown",
      detection_state: "suspected_blocked_unverified",
      is_bridge_corridor: true,
      matched_report_count: 1,
      matched_visual_cluster_count: 0,
      corroborated_report_count: 0,
      nearest_report_distance_m: 120,
      evidence_summary: "1 community report within 3 km; requires field verification.",
      provenance: "estimated",
      requires_field_verification: true,
    },
  ],
  settlement_risk_zones: [
    {
      settlement_code: "LS-LOSAR",
      settlement_name: "Losar",
      valley: "Spiti",
      latitude: 32.44,
      longitude: 77.75,
      elevation_m: 4085,
      composite_geospatial_risk_score: 76.5,
      risk_band: "critical",
      isolation_risk_score: 72,
      active_incidents_within_10km: 2,
      high_priority_incidents_within_10km: 1,
      suspected_corridor_blockages: 1,
      confirmed_corridor_blockages: 0,
      evacuation_feasibility: "detour_only",
      primary_evacuation_hub: "Kaza Sub-Divisional Depot",
      primary_evacuation_km: 58.0,
      alternative_route_count: 1,
      exposed_population: 340,
      vulnerable_population: 141,
      vulnerable_share_pct: 41.5,
      exposure_basis: "verified_demographics",
      exposure_provenance: "verified",
      risk_radius_m: 4200,
      key_risk_drivers: ["1 P0/P1 emergency incident(s) within 10 km"],
      data_limitations: [],
    },
  ],
  prioritised_incidents: {
    district_code: "IN-HP-LS",
    methodology_version: "frostline-emergency-prioritisation-v1.0",
    evaluated_at: "2026-12-19T12:00:00Z",
    weights: { hazard_severity: 0.3 },
    total_incidents: 1,
    p0_count: 1,
    p1_count: 0,
    p2_count: 0,
    p3_count: 0,
    requires_human_approval: true,
    advisory_notice: "Human approval mandatory.",
    items: [
      {
        rank: 1,
        source_type: "community_report",
        source_id: "11111111-1111-1111-1111-111111111111",
        district_code: "IN-HP-LS",
        title: "Elderly patient trapped with hypothermia in Losar",
        raw_category: "emergency_assistance",
        unified_hazard_class: "life_safety_rescue",
        verification_status: "responder_verified",
        provenance: "verified",
        priority_score: 84.5,
        priority_tier: "P0",
        confidence: 0.92,
        latitude: 32.44,
        longitude: 77.75,
        nearest_settlement_code: "LS-LOSAR",
        nearest_settlement_name: "Losar",
        nearest_road_segment_code: "RD-LOSAR-KAZA",
        corridor_is_bridge: true,
        estimated_exposed_population: 340,
        exposure_basis: "verified_demographics",
        corroboration_count: 2,
        created_at: "2026-12-19T11:30:00Z",
        factors: [
          {
            factor: "hazard_severity",
            weight: 0.3,
            raw_score_0_100: 100,
            weighted_contribution: 30,
            data_available: true,
            explanation: "Life-safety hypothermia keyword detected.",
          },
        ],
        recommended_action: "Commander review & approval required: prioritize rescue readiness.",
        requires_human_approval: true,
        data_limitations: [],
      },
    ],
  },
  resource_allocations: {
    district_code: "IN-HP-LS",
    methodology_version: "frostline-resource-allocation-v2.0",
    target_days_coverage: 10,
    avoid_suspected_blockages: false,
    evaluated_at: "2026-12-19T12:00:00Z",
    weights: { supply_urgency: 0.35 },
    decision_status: "recommendation_only",
    requires_human_approval: true,
    advisory_notice: "Human approval mandatory.",
    provenance: "estimated",
    total_recommendations: 1,
    unmet_critical_count: 0,
    items: [
      {
        rank: 1,
        settlement_code: "LS-LOSAR",
        settlement_name: "Losar",
        valley: "Spiti",
        category: "food",
        unit: "kg",
        allocation_urgency_score: 81.2,
        priority_tier: "P0",
        deficit_quantity: 600,
        recommended_quantity: 600,
        unmet_quantity: 0,
        source_depot_code: "DEPOT-KAZA",
        source_depot_name: "Kaza Sub-Divisional Depot",
        dispatch_mode: "ground_convoy",
        route_passable: true,
        route_distance_km: 58,
        estimated_travel_minutes: 132.5,
        route_nodes: ["LS-KAZA", "LS-LOSAR"],
        route_segments: ["RD-LOSAR-KAZA"],
        active_incident_severity_boost: 84.5,
        score_factors: [],
        action_note: "Stage 600 kg from Kaza Sub-Divisional Depot; pending commander approval.",
        decision_status: "recommendation_only",
        requires_human_approval: true,
      },
    ],
  },
  assumptions: ["Mountain convoy speed 32 km/h open."],
};

const mockEvacuation: SettlementEvacuationPlan = {
  district_code: "IN-HP-LS",
  origin_settlement_code: "LS-LOSAR",
  origin_settlement_name: "Losar",
  origin_valley: "Spiti",
  origin_elevation_m: 4085,
  evaluated_at: "2026-12-19T12:00:00Z",
  avoid_suspected_blockages: false,
  evacuation_feasibility: "detour_only",
  primary_route: {
    rank: 1,
    destination_code: "LS-KAZA",
    destination_name: "Kaza Sub-Divisional Depot",
    destination_type: "supply_depot_hub",
    is_primary: true,
    node_codes: ["LS-LOSAR", "LS-KAZA"],
    segment_codes: ["RD-LOSAR-KAZA"],
    passes_traversed: [],
    restricted_segments: [],
    suspected_blocked_segments: ["RD-LOSAR-KAZA"],
    total_distance_km: 58,
    detour_delta_km: 0,
    max_elevation_m: 4085,
    estimated_travel_minutes: 132.5,
    route_risk_score: 48,
    route_status: "suspected_hazard",
    explanation: "58.0 km to Kaza Sub-Divisional Depot; 1 unverified blockage report.",
  },
  alternative_routes: [],
  blocked_corridors_affecting_origin: [],
  provenance: "estimated",
  assumptions: [],
  data_limitations: ["1 corridor has unverified blockage report."],
  requires_human_approval: true,
  advisory_notice: "Human approval mandatory.",
};

describe("Stage 7 GeospatialIntelligencePanel", () => {
  it("renders evacuation corridors, suspected blockages, P0-P3 priorities, and human-approved draft creation", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          action_id: "22222222-2222-2222-2222-222222222222",
          district_code: "IN-HP-LS",
          settlement_code: "LS-LOSAR",
          status: "open",
          title: "Stage 600 kg food to Losar",
          requires_dispatch_approval: true,
          audit_recorded: true,
          advisory_notice: "Action created in OPEN status.",
        }),
        { status: 201, headers: { "Content-Type": "application/json" } }
      )
    );
    const onDraftCreated = vi.fn().mockResolvedValue(undefined);
    const onToggleAvoid = vi.fn();

    render(
      <GeospatialIntelligencePanel
        accessToken="test-token"
        districtCode="IN-HP-LS"
        intelligence={mockIntelligence}
        evacuationPlan={mockEvacuation}
        loading={false}
        error={null}
        avoidSuspectedBlockages={false}
        onToggleAvoidSuspected={onToggleAvoid}
        showRiskHalos={true}
        onToggleRiskHalos={vi.fn()}
        onSelectSettlement={vi.fn()}
        onDraftCreated={onDraftCreated}
      />
    );

    // Tab 1: Evacuation & Blocked Roads visible by default
    expect(screen.getByText(/Evacuation Corridors — Losar/i)).toBeInTheDocument();
    expect(screen.getByText(/Losar – Kaza NH-505/i)).toBeInTheDocument();
    expect(screen.getByText(/Suspected \(Unverified\)/i)).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText(/Avoid Suspected Blockages/i));
    expect(onToggleAvoid).toHaveBeenCalledWith(true);

    // Tab 2: Prioritised Emergencies P0-P3
    fireEvent.click(screen.getByRole("tab", { name: /Prioritised Emergencies/i }));
    expect(
      screen.getByText(/Elderly patient trapped with hypothermia in Losar/i)
    ).toBeInTheDocument();
    expect(screen.getByText(/P0 · 84.5\/100/i)).toBeInTheDocument();

    // Tab 3: Exposure & Resource Allocation + Human Approval Draft
    fireEvent.click(screen.getByRole("tab", { name: /Exposure & Resource Allocation/i }));
    expect(screen.getByText(/41.5%/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Approve Draft/i }));

    await waitFor(() => {
      expect(onDraftCreated).toHaveBeenCalledTimes(1);
    });
    expect(screen.getByRole("status")).toHaveTextContent(/explicit dispatch approval still required/i);
    fetchSpy.mockRestore();
  });
});
