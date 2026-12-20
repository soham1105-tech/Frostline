import { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Compass,
  Navigation,
  PackageCheck,
  Route,
  ShieldCheck,
  Users,
} from "lucide-react";
import { ProvenanceBadge } from "@/components/ProvenanceBadge";
import { PrimaryButton, SecondaryButton } from "@/components/ui/Primitives";
import {
  approveRecommendationDraft,
  type DistrictGeospatialIntelligence,
  type SettlementEvacuationPlan,
} from "@/lib/api";

interface GeospatialIntelligencePanelProps {
  accessToken: string;
  districtCode: string;
  intelligence: DistrictGeospatialIntelligence | null;
  evacuationPlan: SettlementEvacuationPlan | null;
  loading: boolean;
  error: string | null;
  avoidSuspectedBlockages: boolean;
  onToggleAvoidSuspected: (value: boolean) => void;
  showRiskHalos: boolean;
  onToggleRiskHalos: (value: boolean) => void;
  onSelectSettlement: (code: string) => void;
  onDraftCreated: () => Promise<void>;
}

type IntelTab = "evacuation" | "priorities" | "allocation";

function tierClasses(tier: "P0" | "P1" | "P2" | "P3"): string {
  switch (tier) {
    case "P0":
      return "border-signal-critical/30 bg-signal-critical/10 text-signal-critical";
    case "P1":
      return "border-signal-amber/30 bg-signal-amber/10 text-signal-amber";
    case "P2":
      return "border-sepal/40 bg-sepal-tint text-sepal-deep";
    default:
      return "border-canvas-border bg-canvas-ground text-ink-secondary";
  }
}

function friendlyNodeName(code: string): string {
  const map: Record<string, string> = {
    "LS-KEYLONG": "Keylong",
    "LS-KAZA": "Kaza",
    "LS-LOSAR": "Losar",
    "LS-TABO": "Tabo",
    "LS-KIBBER": "Kibber",
    "LS-SISSU": "Sissu",
    "LS-UDAIPUR": "Udaipur",
    "LS-JISPA": "Jispa",
    "LS-DARCHA": "Darcha",
    "PASS-ATAL-NORTH": "Atal Tunnel",
    "PASS-ROHTANG": "Rohtang Pass",
    "PASS-KUNZUM": "Kunzum Pass",
    "PASS-BARALACHA": "Baralacha La",
    "PASS-SHINKU": "Shinku La",
  };
  return map[code] ?? code.replace(/^(LS|PASS)-/, "").replaceAll("-", " ");
}

function shortFeasibility(feasibility: SettlementEvacuationPlan["evacuation_feasibility"]): string {
  switch (feasibility) {
    case "direct_passable":
      return "Road Open";
    case "detour_only":
      return "Alternate Road";
    case "restricted_caution":
      return "Caution";
    default:
      return "Cut Off";
  }
}

function friendlyVerify(status: string): string {
  switch (status) {
    case "responder_verified":
      return "Confirmed";
    case "community_corroborated":
      return "Confirmed by Locals";
    case "rejected":
      return "Dismissed";
    default:
      return "Needs Check";
  }
}

function feasibilityLabel(
  feasibility: SettlementEvacuationPlan["evacuation_feasibility"]
): { text: string; tone: string } {
  switch (feasibility) {
    case "direct_passable":
      return { text: "Road Open", tone: "text-emerald-800 bg-emerald-50 border-emerald-200" };
    case "detour_only":
      return { text: "Use Alternate Road", tone: "text-signal-amber bg-amber-50 border-amber-200" };
    case "restricted_caution":
      return { text: "Drive with Caution", tone: "text-signal-amber bg-amber-50 border-amber-200" };
    default:
      return {
        text: "Road Cut Off — Needs Clearance / Helicopter",
        tone: "text-signal-critical bg-red-50 border-red-200",
      };
  }
}

export function GeospatialIntelligencePanel({
  accessToken,
  districtCode,
  intelligence,
  evacuationPlan,
  loading,
  error,
  avoidSuspectedBlockages,
  onToggleAvoidSuspected,
  showRiskHalos,
  onToggleRiskHalos,
  onSelectSettlement,
  onDraftCreated,
}: GeospatialIntelligencePanelProps) {
  const [activeTab, setActiveTab] = useState<IntelTab>("evacuation");
  const [draftStatus, setDraftStatus] = useState<string | null>(null);
  const [draftBusyKey, setDraftBusyKey] = useState<string | null>(null);

  async function handleApproveDraft(
    key: string,
    payload: {
      settlement_code: string;
      recommendation_type: "evacuation_corridor" | "resource_staging" | "incident_triage";
      title: string;
      rationale: string;
      priority: "P0" | "P1" | "P2" | "P3";
      source_reference?: string;
      estimated_quantity_note?: string;
    }
  ) {
    setDraftBusyKey(key);
    setDraftStatus(null);
    try {
      const res = await approveRecommendationDraft(accessToken, districtCode, payload);
      setDraftStatus(
        `Added to Task List for ${res.settlement_code} — officer approval is still required before sending a team.`
      );
      await onDraftCreated();
    } catch (err) {
      setDraftStatus(
        err instanceof Error ? err.message : "Could not create operational action draft."
      );
    } finally {
      setDraftBusyKey(null);
    }
  }

  return (
    <section
      aria-label="Safe Routes, Urgent Reports and Supplies"
      className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument"
    >
      {/* Header & Controls */}
      <div className="flex flex-col gap-3 border-b border-canvas-border pb-4 md:flex-row md:items-center md:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Compass className="h-4 w-4 text-sepal-deep" />
            <h2 className="text-base font-semibold text-ink-primary">
              Safe Routes, Urgent Reports &amp; Supplies
            </h2>
            <ProvenanceBadge provenance="estimated" />
          </div>
          <p className="mt-1 text-xs text-ink-secondary">
            Road and supply guide · Works without internet ·{" "}
            <strong className="text-ink-primary">Officer approval required</strong> before sending
            help.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 rounded-xl border border-canvas-border bg-canvas-ground px-3 py-1.5 font-medium text-ink-primary focus-within:outline focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-[#0D0F0E]">
            <input
              type="checkbox"
              checked={showRiskHalos}
              onChange={(e) => onToggleRiskHalos(e.target.checked)}
              className="h-4 w-4 accent-[#0D0F0E]"
            />
            Show Risk Circles
          </label>
          <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-2 rounded-xl border border-canvas-border bg-canvas-ground px-3 py-1.5 font-medium text-ink-primary focus-within:outline focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-[#0D0F0E]">
            <input
              type="checkbox"
              checked={avoidSuspectedBlockages}
              onChange={(e) => onToggleAvoidSuspected(e.target.checked)}
              className="h-4 w-4 accent-[#0D0F0E]"
            />
            Skip Reported Roadblocks
          </label>
        </div>
      </div>

      {/* Sub-navigation Tabs (WCAG 2.2 AA WAI-ARIA tablist with >=44px touch targets) */}
      <div
        role="tablist"
        aria-label="Route and Supply Views"
        className="mt-4 flex flex-wrap gap-2"
      >
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "evacuation"}
          onClick={() => setActiveTab("evacuation")}
          className={`btn-press inline-flex min-h-[44px] items-center gap-1.5 rounded-xl px-3.5 text-xs font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#0D0F0E] ${
            activeTab === "evacuation"
              ? "bg-[#0D0F0E] text-white"
              : "border border-canvas-border bg-canvas-ground text-ink-secondary hover:text-ink-primary"
          }`}
        >
          <Route className="h-3.5 w-3.5" aria-hidden="true" />
          Safe Routes &amp; Roadblocks
          {intelligence && (intelligence.confirmed_blocked_roads + intelligence.suspected_blocked_roads) > 0 && (
            <span className="ml-1 rounded-full bg-signal-amber/20 px-1.5 py-0.5 font-mono text-[10px] text-inherit">
              {intelligence.confirmed_blocked_roads + intelligence.suspected_blocked_roads}
            </span>
          )}
        </button>

        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "priorities"}
          onClick={() => setActiveTab("priorities")}
          className={`btn-press inline-flex min-h-[44px] items-center gap-1.5 rounded-xl px-3.5 text-xs font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#0D0F0E] ${
            activeTab === "priorities"
              ? "bg-[#0D0F0E] text-white"
              : "border border-canvas-border bg-canvas-ground text-ink-secondary hover:text-ink-primary"
          }`}
        >
          <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
          Urgent Reports
          {intelligence && (
            <span className="ml-1 rounded-full bg-white/20 px-1.5 py-0.5 font-mono text-[10px]">
              {intelligence.prioritised_incidents.total_incidents}
            </span>
          )}
        </button>

        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "allocation"}
          onClick={() => setActiveTab("allocation")}
          className={`btn-press inline-flex min-h-[44px] items-center gap-1.5 rounded-xl px-3.5 text-xs font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#0D0F0E] ${
            activeTab === "allocation"
              ? "bg-[#0D0F0E] text-white"
              : "border border-canvas-border bg-canvas-ground text-ink-secondary hover:text-ink-primary"
          }`}
        >
          <PackageCheck className="h-3.5 w-3.5" aria-hidden="true" />
          Villages &amp; Supply Plan
          {intelligence && intelligence.resource_allocations.total_recommendations > 0 && (
            <span className="ml-1 rounded-full bg-white/20 px-1.5 py-0.5 font-mono text-[10px]">
              {intelligence.resource_allocations.total_recommendations}
            </span>
          )}
        </button>
      </div>

      {draftStatus && (
        <div
          role="status"
          aria-live="polite"
          className="mt-3 flex items-center gap-2 rounded-xl border border-sepal/40 bg-sepal-tint px-3.5 py-2.5 text-xs text-ink-primary"
        >
          <ShieldCheck className="h-4 w-4 shrink-0 text-sepal-deep" />
          <span>{draftStatus}</span>
        </div>
      )}

      {error && (
        <p className="mt-3 rounded-xl border border-signal-critical/30 bg-red-50 px-3.5 py-2.5 text-xs text-signal-critical">
          {error}
        </p>
      )}

      {loading && !intelligence ? (
        <p className="mt-4 text-xs text-ink-secondary">
          Checking road blocks, safe routes, and urgent reports…
        </p>
      ) : null}

      {/* TAB 1: EVACUATION & BLOCKED ROADS */}
      {activeTab === "evacuation" && (
        <div className="mt-4 grid gap-4 lg:grid-cols-12">
          <div className="space-y-3 lg:col-span-7">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="flex items-center gap-1.5 text-sm font-semibold text-ink-primary">
                <Navigation className="h-4 w-4 text-sepal-deep" />
                Safe Exit Routes — {evacuationPlan?.origin_settlement_name ?? "Select a Village"}
              </h3>
              {evacuationPlan && (
                <span
                  className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                    feasibilityLabel(evacuationPlan.evacuation_feasibility).tone
                  }`}
                >
                  {feasibilityLabel(evacuationPlan.evacuation_feasibility).text}
                </span>
              )}
            </div>

            {evacuationPlan ? (
              <>
                {evacuationPlan.primary_route ? (
                  <div className="space-y-2.5">
                    {[evacuationPlan.primary_route, ...evacuationPlan.alternative_routes].map(
                      (route) => (
                        <div
                          key={`${route.rank}-${route.segment_codes.join("-")}`}
                          className={`rounded-xl border p-3.5 ${
                            route.is_primary
                              ? "border-[#0D0F0E]/30 bg-canvas-ground"
                              : "border-canvas-border bg-white"
                          }`}
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex items-center gap-2">
                              <span
                                className={`rounded-md px-2 py-0.5 font-mono text-[11px] font-semibold ${
                                  route.is_primary
                                    ? "bg-[#0D0F0E] text-white"
                                    : "bg-blue-50 text-blue-800"
                                }`}
                              >
                                {route.is_primary ? "Primary" : `Alt #${route.rank - 1}`}
                              </span>
                              <span className="text-xs font-semibold text-ink-primary">
                                → {route.destination_name}
                              </span>
                            </div>
                            <span className="font-mono text-xs font-semibold tabular-nums text-ink-primary">
                              {route.total_distance_km} km · ~{Math.round(route.estimated_travel_minutes)} min
                              {route.detour_delta_km > 0 ? ` (+${route.detour_delta_km} km)` : ""}
                            </span>
                          </div>
                          <p className="mt-1.5 text-xs text-ink-secondary">{route.explanation}</p>
                          <div className="mt-2 flex flex-wrap gap-2 text-[11px] text-ink-muted">
                            <span>Via: {route.node_codes.map(friendlyNodeName).join(" → ")}</span>
                            <span>· Highest point {route.max_elevation_m} m</span>
                          </div>
                        </div>
                      )
                    )}
                  </div>
                ) : (
                  <div className="rounded-xl border border-signal-critical/30 bg-red-50 p-4 text-xs text-signal-critical">
                    <p className="font-semibold">
                      No open road out of {evacuationPlan.origin_settlement_name}.
                    </p>
                    <p className="mt-1">
                      Contact BRO for snow clearance or plan a helicopter check. Officer approval is
                      required.
                    </p>
                  </div>
                )}

                {evacuationPlan.data_limitations.length > 0 && (
                  <p className="rounded-xl bg-canvas-rail px-3 py-2 text-[11px] text-ink-secondary">
                    <strong>Note:</strong> {evacuationPlan.data_limitations.join(" · ")}
                  </p>
                )}
              </>
            ) : (
              <p className="text-xs text-ink-secondary">
                Tap a village on the map to see safe exit routes.
              </p>
            )}
          </div>

          {/* Blocked-Road List */}
          <div className="space-y-2.5 lg:col-span-5">
            <h3 className="text-sm font-semibold text-ink-primary">
              Blocked &amp; Reported Roads
            </h3>
            <div className="space-y-2">
              {(intelligence?.blocked_roads ?? [])
                .filter((b) => b.detection_state !== "passable_or_unknown")
                .map((b) => (
                  <div
                    key={b.segment_code}
                    className="rounded-xl border border-canvas-border bg-canvas-ground p-3 text-xs"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-ink-primary">{b.segment_name}</span>
                      <span
                        className={`rounded-full px-2 py-0.5 font-mono text-[10px] font-semibold ${
                          b.detection_state === "confirmed_blocked"
                            ? "bg-signal-critical/10 text-signal-critical"
                            : "bg-signal-amber/15 text-signal-amber"
                        }`}
                      >
                        {b.detection_state === "confirmed_blocked"
                          ? "Confirmed Closed"
                          : b.detection_state === "suspected_blocked_unverified"
                            ? "Suspected (Unverified)"
                            : "Restricted"}
                      </span>
                    </div>
                    <p className="mt-1 text-[11px] text-ink-secondary">{b.evidence_summary}</p>
                    <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[10px] text-ink-muted">
                      <span className="font-mono">{b.highway_ref}</span>
                      {b.is_bridge_corridor && (
                        <span className="font-semibold text-signal-critical">
                          Only road to village
                        </span>
                      )}
                      {b.requires_field_verification && (
                        <span className="font-medium text-signal-amber">
                          Needs officer check
                        </span>
                      )}
                    </div>
                  </div>
                ))}
              {intelligence &&
                intelligence.blocked_roads.every(
                  (b) => b.detection_state === "passable_or_unknown"
                ) && (
                  <p className="rounded-xl border border-canvas-border bg-canvas-ground p-3 text-xs text-ink-secondary">
                    No confirmed closures or citizen blockage reports detected across district road
                    segments.
                  </p>
                )}
            </div>
          </div>
        </div>
      )}

      {/* TAB 2: PRIORITISED EMERGENCIES */}
      {activeTab === "priorities" && (
        <div className="mt-4 space-y-3">
          {intelligence && intelligence.prioritised_incidents.items.length === 0 ? (
            <p className="rounded-xl border border-canvas-border bg-canvas-ground p-4 text-xs text-ink-secondary">
              No active community reports or visual incident clusters in the current window.
            </p>
          ) : (
            (intelligence?.prioritised_incidents.items ?? []).slice(0, 8).map((inc) => (
              <div
                key={`${inc.source_type}-${inc.source_id}`}
                className="rounded-xl border border-canvas-border bg-canvas-ground p-4"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={`rounded-md border px-2 py-0.5 font-mono text-[11px] font-bold ${tierClasses(
                          inc.priority_tier
                        )}`}
                      >
                        {inc.priority_tier} · {inc.priority_score}/100
                      </span>
                      <h3 className="text-sm font-semibold text-ink-primary">{inc.title}</h3>
                      <ProvenanceBadge provenance={inc.provenance} />
                    </div>
                    <p className="mt-1 text-xs text-ink-secondary">
                      {inc.unified_hazard_class.replaceAll("_", " ")} ·{" "}
                      {inc.nearest_settlement_name ?? "Lahaul-Spiti"} ·{" "}
                      <strong className="text-ink-primary">
                        {friendlyVerify(inc.verification_status)}
                      </strong>
                    </p>
                  </div>

                  {inc.nearest_settlement_code && (
                    <SecondaryButton
                      type="button"
                      disabled={draftBusyKey === inc.source_id}
                      onClick={() =>
                        void handleApproveDraft(inc.source_id, {
                          settlement_code: inc.nearest_settlement_code!,
                          recommendation_type: "incident_triage",
                          title: `[${inc.priority_tier}] Triage: ${inc.title}`.slice(0, 190),
                          rationale: inc.recommended_action,
                          priority: inc.priority_tier,
                          source_reference: `${inc.source_type}:${inc.source_id}`,
                        })
                      }
                      className="min-h-[36px] px-3 text-xs"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      Add to Task List
                    </SecondaryButton>
                  )}
                </div>

                {/* Explainable 5-factor breakdown */}
                <div className="mt-3 grid gap-2 sm:grid-cols-5">
                  {inc.factors.map((f) => (
                    <div
                      key={f.factor}
                      className="rounded-lg border border-canvas-border bg-white px-2.5 py-1.5 text-[11px]"
                    >
                      <div className="flex items-center justify-between gap-1 text-ink-muted">
                        <span className="truncate capitalize">
                          {f.factor.replaceAll("_", " ")}
                        </span>
                        <span className="font-mono font-semibold text-ink-primary">
                          +{f.weighted_contribution}
                        </span>
                      </div>
                      <p className="mt-0.5 line-clamp-2 text-[10px] text-ink-secondary">
                        {f.explanation}
                      </p>
                    </div>
                  ))}
                </div>
                <p className="mt-2 text-xs text-ink-primary">
                  <strong>Recommended next step (pending approval):</strong>{" "}
                  {inc.recommended_action}
                </p>
              </div>
            ))
          )}
        </div>
      )}

      {/* TAB 3: VULNERABLE EXPOSURE & ENHANCED RESOURCE ALLOCATION */}
      {activeTab === "allocation" && (
        <div className="mt-4 space-y-5">
          {/* Vulnerable Settlements Exposure Matrix */}
          <div>
            <h3 className="flex items-center gap-1.5 text-sm font-semibold text-ink-primary">
              <Users className="h-4 w-4 text-sepal-deep" />
              Villages &amp; People Affected
            </h3>
            <div className="mt-2.5 overflow-x-auto">
              <table className="w-full min-w-[600px] border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-canvas-border text-[11px] text-ink-muted">
                    <th className="py-2 pr-3 font-medium">Village</th>
                    <th className="py-2 pr-3 font-medium">Area Risk</th>
                    <th className="py-2 pr-3 font-medium">People</th>
                    <th className="py-2 pr-3 font-medium">Elderly / Children</th>
                    <th className="py-2 pr-3 font-medium">Road Exit</th>
                    <th className="py-2 font-medium">Main Reason</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-canvas-border/70">
                  {(intelligence?.settlement_risk_zones ?? []).slice(0, 6).map((z) => (
                    <tr
                      key={z.settlement_code}
                      onClick={() => onSelectSettlement(z.settlement_code)}
                      className="cursor-pointer hover:bg-canvas-ground"
                    >
                      <td className="py-2 pr-3 font-semibold text-ink-primary">
                        {z.settlement_name}
                        <span className="ml-1.5 font-mono text-[10px] font-normal text-ink-muted">
                          {z.elevation_m}m
                        </span>
                      </td>
                      <td className="py-2 pr-3 font-mono font-semibold tabular-nums">
                        {Math.round(z.composite_geospatial_risk_score)}/100
                      </td>
                      <td className="py-2 pr-3 font-mono tabular-nums">
                        {z.exposed_population !== null ? (
                          <>
                            {z.exposed_population}{" "}
                            <span className="text-[10px] text-ink-muted">
                              ({z.exposure_basis === "verified_demographics" ? "confirmed" : "census est."})
                            </span>
                          </>
                        ) : (
                          <span className="text-ink-muted">Not entered</span>
                        )}
                      </td>
                      <td className="py-2 pr-3 font-mono tabular-nums">
                        {z.vulnerable_population !== null
                          ? `${z.vulnerable_population} (${z.vulnerable_share_pct}%)`
                          : "—"}
                      </td>
                      <td className="py-2 pr-3">
                        <span>{shortFeasibility(z.evacuation_feasibility)}</span>
                      </td>
                      <td className="py-2 text-ink-secondary">{z.key_risk_drivers[0]}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {/* Severity + Distance + Availability Resource Allocation Recommendations */}
          <div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-ink-primary">
                Suggested Supply Dispatch
              </h3>
              <span className="text-[11px] font-medium text-ink-muted">
                Suggestion only · Needs officer approval
              </span>
            </div>

            {intelligence && intelligence.resource_allocations.items.length === 0 ? (
              <p className="mt-2 rounded-xl border border-canvas-border bg-canvas-ground p-3.5 text-xs text-ink-secondary">
                No shortages found yet. Enter village population and stock details to see supply
                suggestions.
              </p>
            ) : (
              <div className="mt-2.5 space-y-2.5">
                {(intelligence?.resource_allocations.items ?? []).slice(0, 6).map((item) => {
                  const rowKey = `${item.settlement_code}-${item.category}-${item.source_depot_code ?? "none"}`;
                  return (
                    <div
                      key={rowKey}
                      className="flex flex-col gap-3 rounded-xl border border-canvas-border bg-canvas-ground p-3.5 sm:flex-row sm:items-center sm:justify-between"
                    >
                      <div className="min-w-0 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span
                            className={`rounded-md border px-2 py-0.5 font-mono text-[11px] font-bold ${tierClasses(
                              item.priority_tier
                            )}`}
                          >
                            {item.priority_tier} · {item.allocation_urgency_score}/100
                          </span>
                          <span className="text-xs font-semibold text-ink-primary">
                            {item.settlement_name} — {item.category.replaceAll("_", " ")}
                          </span>
                          <span className="rounded bg-white px-2 py-0.5 font-mono text-[10px] text-ink-secondary">
                            {item.dispatch_mode.replaceAll("_", " ")}
                          </span>
                        </div>
                        <p className="text-xs text-ink-secondary">{item.action_note}</p>
                        <p className="font-mono text-[11px] text-ink-muted">
                          Deficit {item.deficit_quantity} {item.unit} · Stage{" "}
                          {item.recommended_quantity} {item.unit}
                          {item.source_depot_name ? ` from ${item.source_depot_name}` : ""}
                          {item.route_distance_km !== null
                            ? ` (${item.route_distance_km} km · ~${item.estimated_travel_minutes}m)`
                            : ""}
                        </p>
                      </div>

                      <PrimaryButton
                        type="button"
                        disabled={draftBusyKey === rowKey}
                        onClick={() =>
                          void handleApproveDraft(rowKey, {
                            settlement_code: item.settlement_code,
                            recommendation_type: "resource_staging",
                            title: `Stage ${item.recommended_quantity || item.deficit_quantity} ${item.unit} ${item.category} to ${item.settlement_name}`.slice(
                              0,
                              190
                            ),
                            rationale: item.action_note,
                            priority: item.priority_tier,
                            source_reference: `allocation:${item.settlement_code}:${item.category}`,
                            estimated_quantity_note: `${item.recommended_quantity} ${item.unit} via ${item.source_depot_code ?? "airlift/external"}`,
                          })
                        }
                        className="min-h-[38px] shrink-0 px-3.5 text-xs"
                      >
                        Add to Task List
                      </PrimaryButton>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
