import { lazy, Suspense, useEffect, useState } from "react";
import {
  AlertTriangle,
  Box,
  Clock,
  Map as MapIcon,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";
import { GeospatialIntelligencePanel } from "@/components/GeospatialIntelligencePanel";
import { HimalayanMap } from "@/components/HimalayanMap";
import { ProvenanceBadge } from "@/components/ProvenanceBadge";
import { DepletionBar, PrimaryButton, SecondaryButton } from "@/components/ui/Primitives";

const HimalayanTerrain3D = lazy(() => import("@/components/HimalayanTerrain3D"));
import {
  evaluateAlerts,
  fetchDistrictGeospatialIntelligence,
  fetchSettlementEvacuationRoutes,
  triggerWeatherSync,
  type CommunityReportItem,
  type DistrictGeospatialIntelligence,
  type DistrictNetworkGeoJson,
  type IsolationItem,
  type MountainPassItem,
  type OperationalActionItem,
  type OperationalAlertItem,
  type SettlementEvacuationPlan,
  type SettlementSurvivalItem,
  type SimulationRunItem,
  type WeatherLatestItem,
} from "@/lib/api";

interface CommanderOverviewProps {
  accessToken: string;
  districtCode: string;
  geojson: DistrictNetworkGeoJson | null;
  passes: MountainPassItem[];
  weather: WeatherLatestItem[];
  isolation: IsolationItem[];
  shortages: SettlementSurvivalItem[];
  alerts: OperationalAlertItem[];
  actions: OperationalActionItem[];
  reports: CommunityReportItem[];
  scenarios?: SimulationRunItem[];
  liveTick?: number;
  onRefreshAll: () => Promise<void>;
}

function friendlyRiskBand(band: string): string {
  switch (band) {
    case "critical":
      return "High Danger";
    case "high":
      return "At Risk";
    case "moderate":
      return "Watch";
    default:
      return "Safe";
  }
}

/** Asymmetric 8/4 Alpine Field Intelligence Command Centre (no generic 4-card KPI grid). */
export function CommanderOverview({
  accessToken,
  districtCode,
  geojson,
  passes,
  weather,
  isolation,
  shortages,
  alerts,
  actions,
  reports,
  scenarios = [],
  liveTick = 0,
  onRefreshAll,
}: CommanderOverviewProps) {
  const [selectedCode, setSelectedCode] = useState<string | null>(
    isolation[0]?.settlement_code ?? "LS-LOSAR"
  );
  const [mapMode, setMapMode] = useState<"2d" | "3d">("2d");
  const [active3dScenarioId, setActive3dScenarioId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [avoidSuspectedBlockages, setAvoidSuspectedBlockages] = useState(false);
  const [showRiskHalos, setShowRiskHalos] = useState(true);
  const [intelligence, setIntelligence] = useState<DistrictGeospatialIntelligence | null>(null);
  const [evacuationPlan, setEvacuationPlan] = useState<SettlementEvacuationPlan | null>(null);
  const [intelLoading, setIntelLoading] = useState(false);
  const [intelError, setIntelError] = useState<string | null>(null);

  const selectedIso =
    isolation.find((i) => i.settlement_code === selectedCode) ?? isolation[0] ?? null;
  const selectedSurvival =
    shortages.find((s) => s.settlement_code === selectedIso?.settlement_code) ?? null;
  const selectedWeather =
    weather.find((w) => w.settlement_code === selectedIso?.settlement_code) ?? null;

  useEffect(() => {
    let cancelled = false;
    async function loadIntel() {
      if (!accessToken || !districtCode) return;
      setIntelLoading(true);
      setIntelError(null);
      try {
        const summary = await fetchDistrictGeospatialIntelligence(accessToken, districtCode, {
          avoidSuspectedBlockages,
        });
        if (!cancelled) setIntelligence(summary);
      } catch (err) {
        if (!cancelled) {
          setIntelError(
            err instanceof Error ? err.message : "Geospatial intelligence temporarily unavailable."
          );
        }
      } finally {
        if (!cancelled) setIntelLoading(false);
      }
    }
    void loadIntel();
    return () => {
      cancelled = true;
    };
  }, [accessToken, districtCode, avoidSuspectedBlockages, passes, reports, liveTick]);

  useEffect(() => {
    let cancelled = false;
    const originCode = selectedIso?.settlement_code;
    if (!accessToken || !districtCode || !originCode) return;
    fetchSettlementEvacuationRoutes(accessToken, districtCode, originCode, avoidSuspectedBlockages)
      .then((plan) => {
        if (!cancelled) setEvacuationPlan(plan);
      })
      .catch(() => {
        if (!cancelled) setEvacuationPlan(null);
      });
    return () => {
      cancelled = true;
    };
  }, [accessToken, districtCode, selectedIso?.settlement_code, avoidSuspectedBlockages, passes, liveTick]);

  const highlightedRouteSegments = evacuationPlan
    ? {
        primary: evacuationPlan.primary_route?.segment_codes ?? [],
        alternative: evacuationPlan.alternative_routes.flatMap((r) => r.segment_codes),
      }
    : null;

  const closedPassCount = passes.filter((p) => p.operational_status === "closed").length;
  const freshWeatherCount = weather.filter((w) => w.freshness_status === "fresh").length;
  const unverifiedReportsCount = reports.filter(
    (r) => r.verification_status === "unverified"
  ).length;

  // Unified chronological timeline with friendly village names & task statuses
  const villageNameByCode = new Map(isolation.map((i) => [i.settlement_code, i.settlement_name]));
  const statusLabels: Record<string, string> = {
    open: "New",
    acknowledged: "Seen",
    dispatched: "Team Sent",
    verified: "Done",
    closed: "Closed",
  };
  const timeline = [
    ...actions.slice(0, 4).map((a) => ({
      id: `act-${a.id}`,
      time: a.updated_at,
      kind: `Task · ${statusLabels[a.status] ?? a.status}`,
      title: a.title,
      settlement: villageNameByCode.get(a.settlement_code) ?? a.settlement_code,
    })),
    ...reports.slice(0, 4).map((r) => ({
      id: `rep-${r.id}`,
      time: r.created_at,
      kind: r.verification_status === "responder_verified" ? "Confirmed Report" : "New Report",
      title: r.title,
      settlement:
        (r.settlement_code && villageNameByCode.get(r.settlement_code)) || "Lahaul-Spiti",
    })),
  ]
    .sort((a, b) => new Date(b.time).getTime() - new Date(a.time).getTime())
    .slice(0, 6);

  async function handleQuickSync() {
    setBusy(true);
    try {
      await triggerWeatherSync(accessToken, districtCode);
      await onRefreshAll();
    } finally {
      setBusy(false);
    }
  }

  async function handleEvalAlerts() {
    setBusy(true);
    try {
      await evaluateAlerts(accessToken, districtCode);
      await onRefreshAll();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-5">
      {/* Compact Instrument Telemetry Ribbon (replaces generic 4-card KPI grid) */}
      <div className="flex flex-col gap-3 rounded-2xl border border-canvas-border bg-white px-4 py-3.5 shadow-instrument lg:flex-row lg:items-center lg:justify-between">
        <div className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-4 sm:gap-0 sm:divide-x sm:divide-canvas-border">
          <div className="sm:pr-5">
            <span className="text-ink-muted">Weather</span>
            <p className="mt-0.5 font-mono font-semibold tabular-nums text-ink-primary">
              {freshWeatherCount}/{weather.length} updated
            </p>
          </div>
          <div className="sm:px-5">
            <span className="text-ink-muted">Closed Roads</span>
            <p
              className={`mt-0.5 font-mono font-semibold tabular-nums ${
                closedPassCount > 0 ? "text-signal-critical" : "text-ink-primary"
              }`}
            >
              {closedPassCount}/{passes.length}
            </p>
          </div>
          <div className="sm:px-5">
            <span className="text-ink-muted">Active Alerts</span>
            <p
              className={`mt-0.5 font-mono font-semibold tabular-nums ${
                alerts.length > 0 ? "text-signal-critical" : "text-ink-primary"
              }`}
            >
              {alerts.length}
            </p>
          </div>
          <div className="sm:pl-5">
            <span className="text-ink-muted">New Reports</span>
            <p
              className={`mt-0.5 font-mono font-semibold tabular-nums ${
                unverifiedReportsCount > 0 ? "text-signal-amber" : "text-ink-primary"
              }`}
            >
              {unverifiedReportsCount}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex rounded-xl border border-canvas-border bg-canvas-ground p-0.5">
            <button
              type="button"
              onClick={() => setMapMode("2d")}
              className={`btn-press inline-flex min-h-[36px] items-center gap-1.5 rounded-lg px-3 text-xs font-semibold ${
                mapMode === "2d"
                  ? "bg-[#0D0F0E] text-white"
                  : "text-ink-secondary hover:text-ink-primary"
              }`}
            >
              <MapIcon className="h-3.5 w-3.5" />
              2D Map
            </button>
            <button
              type="button"
              onClick={() => setMapMode("3d")}
              className={`btn-press inline-flex min-h-[36px] items-center gap-1.5 rounded-lg px-3 text-xs font-semibold ${
                mapMode === "3d"
                  ? "bg-[#0D0F0E] text-white"
                  : "text-ink-secondary hover:text-ink-primary"
              }`}
            >
              <Box className="h-3.5 w-3.5" />
              3D View
            </button>
          </div>
          <SecondaryButton
            type="button"
            disabled={busy}
            onClick={() => void handleQuickSync()}
            className="min-h-[40px] px-3.5 text-xs"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${busy ? "animate-spin" : ""}`} />
            Update Weather
          </SecondaryButton>
          <PrimaryButton
            type="button"
            disabled={busy}
            onClick={() => void handleEvalAlerts()}
            className="min-h-[40px] px-3.5 text-xs"
          >
            Check Alerts
          </PrimaryButton>
        </div>
      </div>

      {/* Asymmetric 8/4 Dominant Map / 3D Terrain + Operational Intelligence Rail */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="min-w-0 space-y-5 lg:col-span-8">
          {mapMode === "2d" ? (
            <HimalayanMap
              geojson={geojson}
              isolation={isolation}
              weather={weather}
              reports={reports}
              riskZones={intelligence?.settlement_risk_zones ?? []}
              blockedRoads={intelligence?.blocked_roads ?? []}
              highlightedRouteSegments={highlightedRouteSegments}
              showRiskHalos={showRiskHalos}
              selectedSettlementCode={selectedIso?.settlement_code}
              onSelectSettlement={setSelectedCode}
              liveTick={liveTick}
            />
          ) : (
            <Suspense
              fallback={
                <div className="flex h-[460px] items-center justify-center rounded-2xl border border-canvas-border bg-white text-xs text-ink-secondary shadow-instrument sm:h-[540px]">
                  Loading 3D Mountain View...
                </div>
              }
            >
              <HimalayanTerrain3D
                districtCode={districtCode}
                geojson={geojson}
                passes={passes}
                weather={weather}
                isolation={isolation}
                scenarios={scenarios}
                activeScenarioId={active3dScenarioId}
                onSelectScenarioId={setActive3dScenarioId}
                selectedSettlementCode={selectedIso?.settlement_code}
                onSelectSettlement={setSelectedCode}
              />
            </Suspense>
          )}

          {/* Selected Settlement Dossier — Survival Depletion Indicators */}
          {selectedIso && (
            <section className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument">
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-canvas-border pb-4">
                <div>
                  <div className="flex items-center gap-2">
                    <h2 className="text-base font-semibold text-ink-primary">
                      {selectedIso.settlement_name}
                    </h2>
                    <span className="font-mono text-xs tabular-nums text-ink-muted">
                      {selectedIso.elevation_m} m · {selectedIso.valley} Valley
                    </span>
                  </div>
                  <p className="mt-1 text-xs text-ink-secondary">
                    Cut-Off Risk:{" "}
                    <strong className="text-ink-primary">
                      {friendlyRiskBand(selectedIso.risk_band)} ({Math.round(selectedIso.risk_score)}/100)
                    </strong>
                    {selectedWeather?.latest_snapshot && (
                      <>
                        {" "}
                        · Weather{" "}
                        <strong className="font-mono tabular-nums">
                          {selectedWeather.latest_snapshot.temperature_c.toFixed(1)}°C
                        </strong>
                      </>
                    )}
                  </p>
                </div>
                <ProvenanceBadge provenance="estimated" />
              </div>

              <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                {(selectedSurvival?.categories ?? []).map((cat) => (
                  <DepletionBar
                    key={cat.category}
                    label={cat.category}
                    daysRemaining={cat.days_of_supply_remaining}
                    status={cat.shortage_status}
                    freezeRisk={cat.freeze_risk}
                    unitSummary={
                      cat.current_quantity !== null
                        ? `${cat.current_quantity} ${cat.unit}`
                        : "Stock not entered yet"
                    }
                  />
                ))}
              </div>

              {selectedIso.data_limitations.length > 0 && (
                <p className="mt-4 rounded-xl bg-canvas-rail px-3.5 py-2.5 text-xs text-ink-secondary">
                  <strong>Missing info:</strong> {selectedIso.data_limitations.join(" · ")}
                </p>
              )}
            </section>
          )}

          {/* Stage 7: Actionable Geospatial Intelligence, Evacuation Routes & Prioritised Triage */}
          <GeospatialIntelligencePanel
            accessToken={accessToken}
            districtCode={districtCode}
            intelligence={intelligence}
            evacuationPlan={evacuationPlan}
            loading={intelLoading}
            error={intelError}
            avoidSuspectedBlockages={avoidSuspectedBlockages}
            onToggleAvoidSuspected={setAvoidSuspectedBlockages}
            showRiskHalos={showRiskHalos}
            onToggleRiskHalos={setShowRiskHalos}
            onSelectSettlement={setSelectedCode}
            onDraftCreated={onRefreshAll}
          />
        </div>

        {/* Right Operational Intelligence Rail (Warm Stone Neutral Surface) */}
        <aside className="min-w-0 space-y-5 lg:col-span-4">
          {/* Critical Alert Area */}
          <section className="rounded-2xl border border-canvas-border bg-white p-4 shadow-instrument">
            <div className="flex items-center justify-between gap-2">
              <h2 className="flex items-center gap-1.5 text-sm font-semibold text-ink-primary">
                <ShieldAlert className="h-4 w-4 text-signal-critical" />
                Critical Alerts
              </h2>
              <span className="font-mono text-xs tabular-nums text-ink-muted">
                {alerts.length} active
              </span>
            </div>
            {alerts.length === 0 ? (
              <p className="mt-3 text-xs leading-relaxed text-ink-secondary">
                No urgent alerts right now. Tap &ldquo;Check Alerts&rdquo; after updating weather or
                village stock.
              </p>
            ) : (
              <div className="mt-3 divide-y divide-canvas-border">
                {alerts.slice(0, 4).map((a) => (
                  <div key={a.id} className="py-2.5 first:pt-0 last:pb-0">
                    <div className="flex items-start gap-2">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-signal-critical" />
                      <div className="min-w-0">
                        <p className="text-xs font-semibold text-ink-primary">{a.title}</p>
                        <p className="mt-0.5 text-[11px] text-ink-secondary">{a.explanation}</p>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* Settlement Isolation Overview (Click to inspect on map) */}
          <section className="rounded-2xl border border-canvas-border bg-canvas-rail p-4">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-ink-primary">Villages at Risk</h2>
              <span className="text-[11px] text-ink-muted">Tap a village</span>
            </div>
            <div className="mt-3 space-y-1.5">
              {isolation.map((item) => {
                const active = item.settlement_code === selectedIso?.settlement_code;
                return (
                  <button
                    key={item.settlement_code}
                    type="button"
                    onClick={() => setSelectedCode(item.settlement_code)}
                    className={`btn-press flex min-h-[42px] w-full items-center justify-between gap-2 rounded-xl border px-3 text-left text-xs ${
                      active
                        ? "border-sepal bg-white shadow-sm"
                        : "border-transparent bg-white/75 hover:bg-white"
                    }`}
                  >
                    <div className="min-w-0">
                      <span className="font-semibold text-ink-primary">{item.settlement_name}</span>
                      <span className="ml-1.5 text-[11px] text-ink-muted">{item.valley}</span>
                    </div>
                    <div className="flex items-center gap-2">
                      <div className="h-1.5 w-14 overflow-hidden rounded-full bg-canvas-subtle">
                        <div
                          className={`h-full rounded-full ${
                            item.risk_band === "critical"
                              ? "bg-signal-critical"
                              : item.risk_band === "high"
                                ? "bg-amber-600"
                                : "bg-sepal"
                          }`}
                          style={{ width: `${Math.min(100, Math.round(item.risk_score))}%` }}
                        />
                      </div>
                      <span className="w-8 text-right font-mono font-semibold tabular-nums text-ink-primary">
                        {Math.round(item.risk_score)}
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>
          </section>

          {/* Operational Timeline */}
          <section className="rounded-2xl border border-canvas-border bg-white p-4 shadow-instrument">
            <h2 className="flex items-center gap-1.5 text-sm font-semibold text-ink-primary">
              <Clock className="h-4 w-4 text-sepal-ink" />
              Recent Updates
            </h2>
            {timeline.length === 0 ? (
              <p className="mt-3 text-xs text-ink-secondary">
                No reports or tasks added yet today.
              </p>
            ) : (
              <ol className="mt-3 space-y-3 border-l border-sepal-rule pl-3.5">
                {timeline.map((ev) => (
                  <li key={ev.id} className="text-xs">
                    <p className="font-semibold text-ink-primary">{ev.title}</p>
                    <p className="mt-0.5 text-[11px] text-ink-muted">
                      {ev.kind} · {ev.settlement} ·{" "}
                      {new Date(ev.time).toLocaleTimeString([], {
                        hour: "2-digit",
                        minute: "2-digit",
                      })}
                    </p>
                  </li>
                ))}
              </ol>
            )}
          </section>
        </aside>
      </div>
    </div>
  );
}
