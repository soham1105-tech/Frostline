import { useState, type FormEvent } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  CloudRain,
  Package,
  RefreshCw,
  ShieldAlert,
  Truck,
} from "lucide-react";
import { ProvenanceBadge } from "@/components/ProvenanceBadge";
import {
  EmptyInstrumentState,
  PrimaryButton,
  SecondaryButton,
} from "@/components/ui/Primitives";
import {
  ApiClientError,
  createAction,
  evaluateAlerts,
  transitionAction,
  triggerWeatherSync,
  updatePassStatus,
  verifyCommunityReport,
  type CommunityReportItem,
  type IsolationItem,
  type MountainPassItem,
  type OperationalActionItem,
  type OperationalAlertItem,
  type PriorityItem,
  type SettlementSurvivalItem,
  type StagingPlanResponse,
  type UserRole,
  type WeatherLatestItem,
} from "@/lib/api";

interface OperationsWorkspaceProps {
  accessToken: string;
  role: UserRole;
  districtCode: string;
  section: "operations" | "resources";
  passes: MountainPassItem[];
  weather: WeatherLatestItem[];
  isolation: IsolationItem[];
  priorities: PriorityItem[];
  shortages: SettlementSurvivalItem[];
  stagingPlan: StagingPlanResponse | null;
  alerts: OperationalAlertItem[];
  actions: OperationalActionItem[];
  reports: CommunityReportItem[];
  onRefreshAll: () => Promise<void>;
}

const NEXT_STATUS: Record<
  OperationalActionItem["status"],
  OperationalActionItem["status"] | null
> = {
  open: "acknowledged",
  acknowledged: "dispatched",
  dispatched: "verified",
  verified: "closed",
  closed: null,
};

export function OperationsAndResourcesWorkspace({
  accessToken,
  role,
  districtCode,
  section,
  passes,
  weather,
  isolation,
  priorities,
  shortages,
  stagingPlan,
  alerts,
  actions,
  reports,
  onRefreshAll,
}: OperationsWorkspaceProps) {
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [actionSettlement, setActionSettlement] = useState("LS-LOSAR");
  const [actionTitle, setActionTitle] = useState("");
  const [actionDesc, setActionDesc] = useState("");

  const isCommanderOrAdmin = role === "commander" || role === "admin";

  async function runTask(label: string, fn: () => Promise<void>) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await fn();
      await onRefreshAll();
      setNotice(label);
    } catch (err) {
      setError(err instanceof ApiClientError ? `${err.message} (${err.code})` : "Operation failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCreateAction(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    await runTask("Operational action created in OPEN status.", async () => {
      await createAction(accessToken, {
        district_code: districtCode,
        settlement_code: actionSettlement,
        action_type: "supply_dispatch",
        title: actionTitle.trim(),
        description: actionDesc.trim(),
      });
      setActionTitle("");
      setActionDesc("");
    });
  }

  return (
    <div className="space-y-6">
      {notice && (
        <div className="rounded-xl border border-signal-verifiedBorder bg-signal-verifiedBg px-4 py-3 text-xs font-semibold text-signal-verified">
          {notice}
        </div>
      )}
      {error && (
        <div className="rounded-xl border border-signal-criticalBorder bg-signal-criticalBg px-4 py-3 text-xs font-semibold text-signal-critical">
          {error}
        </div>
      )}

      {section === "operations" && (
        <>
          {/* Weather & Mountain Pass Controls */}
          <div className="grid gap-6 lg:grid-cols-12">
            <section className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument lg:col-span-6">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-canvas-border pb-4">
                <div className="flex items-center gap-2">
                  <CloudRain className="h-5 w-5 text-sepal-ink" />
                  <div>
                    <h2 className="text-base font-semibold text-ink-primary">
                      Live Weather Intelligence
                    </h2>
                    <p className="text-xs text-ink-secondary">
                      Elevation-downscaled Open-Meteo model forecasts
                    </p>
                  </div>
                </div>
                <PrimaryButton
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    void runTask("Synced Open-Meteo elevation forecasts.", async () => {
                      await triggerWeatherSync(accessToken, districtCode);
                    })
                  }
                  className="min-h-[42px] px-3.5 text-xs"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${busy ? "animate-spin" : ""}`} />
                  Sync Open-Meteo
                </PrimaryButton>
              </div>

              <div className="mt-3 divide-y divide-canvas-border">
                {weather.slice(0, 7).map((w) => (
                  <div
                    key={w.settlement_code}
                    className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-xs"
                  >
                    <div>
                      <span className="font-semibold text-ink-primary">{w.settlement_name}</span>
                      <span className="ml-1.5 font-mono tabular-nums text-ink-muted">
                        {w.elevation_m}m
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      {w.latest_snapshot ? (
                        <span className="font-mono tabular-nums text-ink-primary">
                          {w.latest_snapshot.temperature_c.toFixed(1)}°C ·{" "}
                          {w.latest_snapshot.next_24h_snowfall_cm ?? 0} cm/24h
                        </span>
                      ) : (
                        <span className="text-ink-muted">No forecast synced</span>
                      )}
                      <span
                        className={`rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold uppercase ${
                          w.freshness_status === "fresh"
                            ? "border-signal-verifiedBorder bg-signal-verifiedBg text-signal-verified"
                            : "border-signal-amberBorder bg-signal-amberBg text-signal-amber"
                        }`}
                      >
                        {w.freshness_status}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </section>

            <section className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument lg:col-span-6">
              <div className="border-b border-canvas-border pb-4">
                <h2 className="text-base font-semibold text-ink-primary">
                  Mountain Pass & Corridor Status
                </h2>
                <p className="mt-0.5 text-xs text-ink-secondary">
                  All corridors default to unverified (&ldquo;unknown&rdquo;) until confirmed by
                  field responders.
                </p>
              </div>
              <div className="mt-3 divide-y divide-canvas-border">
                {passes.map((mp) => (
                  <div
                    key={mp.code}
                    className="flex flex-wrap items-center justify-between gap-3 py-3 text-xs"
                  >
                    <div>
                      <p className="font-semibold text-ink-primary">
                        {mp.name}{" "}
                        <span className="font-mono tabular-nums text-ink-muted">
                          ({mp.elevation_m}m)
                        </span>
                      </p>
                      <p className="text-[11px] text-ink-secondary">
                        {mp.highway_ref} · Status:{" "}
                        <strong className="uppercase">{mp.operational_status}</strong>
                      </p>
                    </div>
                    <div className="flex gap-1.5">
                      {(["open", "restricted", "closed"] as const).map((st) => (
                        <button
                          key={st}
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            void runTask(`Updated ${mp.name} to ${st}.`, async () => {
                              await updatePassStatus(accessToken, mp.code, {
                                operational_status: st,
                                status_provenance: "verified",
                                status_source: `${role} command update`,
                              });
                            })
                          }
                          className={`btn-press min-h-[38px] rounded-lg border px-2.5 text-[11px] font-semibold capitalize transition-colors ${
                            mp.operational_status === st
                              ? "border-[#0D0F0E] bg-[#0D0F0E] text-white"
                              : "border-canvas-border bg-canvas-ground text-ink-primary hover:bg-sepal-soft"
                          }`}
                        >
                          {st}
                        </button>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </div>

          {/* Alerts & 5-Stage Operational Action Lifecycle */}
          <div className="grid gap-6 lg:grid-cols-12">
            <section className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument lg:col-span-5">
              <div className="flex items-center justify-between gap-2 border-b border-canvas-border pb-4">
                <div className="flex items-center gap-2">
                  <ShieldAlert className="h-5 w-5 text-signal-critical" />
                  <h2 className="text-base font-semibold text-ink-primary">
                    Operational Alerts{" "}
                    <span className="font-mono text-xs font-normal tabular-nums text-ink-muted">
                      ({alerts.length})
                    </span>
                  </h2>
                </div>
                <PrimaryButton
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    void runTask("Evaluated district operational alerts.", async () => {
                      await evaluateAlerts(accessToken, districtCode);
                    })
                  }
                  className="min-h-[42px] px-3.5 text-xs"
                >
                  Evaluate Alerts
                </PrimaryButton>
              </div>
              <div className="mt-4 space-y-2.5">
                {alerts.length === 0 ? (
                  <EmptyInstrumentState
                    icon={<ShieldAlert className="h-5 w-5" />}
                    title="No active operational alerts"
                    description="Run alert evaluation after syncing weather or recording village inventories to surface threshold breaches."
                  />
                ) : (
                  alerts.map((a) => (
                    <div
                      key={a.id}
                      className="rounded-xl border border-signal-amberBorder bg-signal-amberBg/75 p-3.5 text-xs"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-ink-primary">{a.title}</span>
                        <ProvenanceBadge provenance={a.provenance} />
                      </div>
                      <p className="mt-1 text-ink-secondary">{a.explanation}</p>
                    </div>
                  ))
                )}
              </div>
            </section>

            <section className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument lg:col-span-7">
              <div className="border-b border-canvas-border pb-4">
                <h2 className="text-base font-semibold text-ink-primary">
                  Command Action Lifecycle
                </h2>
                <p className="mt-0.5 font-mono text-[11px] text-ink-secondary">
                  open → acknowledged → dispatched (Commander approval) → verified → closed
                </p>
              </div>

              <form onSubmit={handleCreateAction} className="mt-4 space-y-2.5">
                <div className="grid gap-2 sm:grid-cols-2">
                  <select
                    value={actionSettlement}
                    onChange={(e) => setActionSettlement(e.target.value)}
                    className="min-h-[44px] rounded-xl border border-canvas-border bg-white px-3 text-xs text-ink-primary"
                  >
                    {isolation.map((i) => (
                      <option key={i.settlement_code} value={i.settlement_code}>
                        {i.settlement_name}
                      </option>
                    ))}
                  </select>
                  <input
                    type="text"
                    required
                    minLength={3}
                    value={actionTitle}
                    onChange={(e) => setActionTitle(e.target.value)}
                    placeholder="Action title..."
                    className="min-h-[44px] rounded-xl border border-canvas-border bg-white px-3 text-xs text-ink-primary"
                  />
                </div>
                <div className="flex flex-col gap-2 sm:flex-row">
                  <input
                    type="text"
                    required
                    minLength={5}
                    value={actionDesc}
                    onChange={(e) => setActionDesc(e.target.value)}
                    placeholder="Operational scope and delivery target..."
                    className="min-h-[44px] flex-1 rounded-xl border border-canvas-border bg-white px-3 text-xs text-ink-primary"
                  />
                  <PrimaryButton type="submit" disabled={busy} className="min-h-[44px] px-4 text-xs">
                    Create Action
                  </PrimaryButton>
                </div>
              </form>

              <div className="mt-4 space-y-2.5">
                {actions.length === 0 ? (
                  <EmptyInstrumentState
                    icon={<CheckCircle2 className="h-5 w-5" />}
                    title="No operational actions logged"
                    description="Create a dispatch, clearance, or relief action above to track human-approved lifecycle transitions."
                  />
                ) : (
                  actions.map((act) => {
                    const next = NEXT_STATUS[act.status];
                    const needsCmd = next === "dispatched" || next === "closed";
                    return (
                      <div
                        key={act.id}
                        className="rounded-xl border border-canvas-border bg-canvas-ground p-3.5 text-xs"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-semibold text-ink-primary">{act.title}</span>
                          <span className="rounded-full border border-sepal/35 bg-sepal-soft px-2.5 py-0.5 font-mono text-[11px] font-semibold uppercase text-sepal-ink">
                            {act.status} · v{act.version}
                          </span>
                        </div>
                        <p className="mt-1 text-ink-secondary">{act.description}</p>
                        {next && (
                          <PrimaryButton
                            type="button"
                            disabled={busy || (needsCmd && !isCommanderOrAdmin)}
                            onClick={() =>
                              void runTask(`Transitioned action to ${next}.`, async () => {
                                await transitionAction(accessToken, act.id, {
                                  to_status: next,
                                  expected_version: act.version,
                                  notes: `Advanced to ${next} via FROSTLINE Command Centre.`,
                                  human_approval_confirmed: needsCmd,
                                });
                              })
                            }
                            className="mt-3 min-h-[40px] px-3.5 text-xs"
                          >
                            {needsCmd
                              ? `Human Approve & Mark ${next}`
                              : `Advance to ${next}`}
                          </PrimaryButton>
                        )}
                      </div>
                    );
                  })
                )}
              </div>
            </section>
          </div>

          {/* Community Report Verification Queue */}
          <section className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument">
            <div className="border-b border-canvas-border pb-4">
              <h2 className="text-base font-semibold text-ink-primary">
                Community Field Reports Verification Queue{" "}
                <span className="font-mono text-xs font-normal tabular-nums text-ink-muted">
                  ({reports.length})
                </span>
              </h2>
              <p className="mt-0.5 text-xs text-ink-secondary">
                Unverified citizen submissions remain strictly separated until confirmed by a field
                responder or commander.
              </p>
            </div>
            <div className="mt-4 space-y-2.5">
              {reports.length === 0 ? (
                <EmptyInstrumentState
                  icon={<AlertTriangle className="h-5 w-5" />}
                  title="No citizen reports waiting in queue"
                  description="Community road blockages, snowfall hazards, and shortage notices appear here with neighbor confirmation counts."
                />
              ) : (
                reports.map((rep) => (
                  <div
                    key={rep.id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-canvas-border bg-canvas-ground p-3.5 text-xs"
                  >
                    <div>
                      <p className="font-semibold text-ink-primary">{rep.title}</p>
                      <p className="mt-0.5 text-ink-secondary">
                        {rep.category.replace(/_/g, " ")} ·{" "}
                        <span className="font-mono uppercase">{rep.verification_status}</span> ·
                        Confirmations: <strong className="tabular-nums">{rep.confirm_count}</strong>
                      </p>
                    </div>
                    {rep.verification_status !== "responder_verified" &&
                      rep.verification_status !== "rejected" && (
                        <div className="flex gap-2">
                          <PrimaryButton
                            type="button"
                            disabled={busy}
                            onClick={() =>
                              void runTask("Verified community report.", async () => {
                                await verifyCommunityReport(accessToken, rep.id, {
                                  verification_status: "responder_verified",
                                  expected_version: rep.version,
                                  notes: `Verified by ${role} in Command Centre.`,
                                });
                              })
                            }
                            className="min-h-[40px] px-3.5 text-xs"
                          >
                            <CheckCircle2 className="h-3.5 w-3.5" />
                            Verify
                          </PrimaryButton>
                          <SecondaryButton
                            type="button"
                            disabled={busy}
                            onClick={() =>
                              void runTask("Rejected community report.", async () => {
                                await verifyCommunityReport(accessToken, rep.id, {
                                  verification_status: "rejected",
                                  expected_version: rep.version,
                                  notes: "Unable to corroborate on field check.",
                                });
                              })
                            }
                            className="min-h-[40px] px-3.5 text-xs"
                          >
                            Reject
                          </SecondaryButton>
                        </div>
                      )}
                  </div>
                ))
              )}
            </div>
          </section>
        </>
      )}

      {section === "resources" && (
        <>
          {/* Isolation & Vulnerability Priority Rankings */}
          <section className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument sm:p-6">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-canvas-border pb-4">
              <div className="flex items-center gap-2.5">
                <Package className="h-5 w-5 text-sepal-ink" />
                <div>
                  <h2 className="font-serif text-2xl font-medium tracking-tight text-ink-primary">
                    Survival Resources & Vulnerability Priority
                  </h2>
                  <p className="text-xs text-ink-secondary">
                    Deterministic priority ranking combining isolation risk, supply runway, and
                    verified vulnerable population counts.
                  </p>
                </div>
              </div>
              <ProvenanceBadge provenance="estimated" />
            </div>

            <div className="mt-4 overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-canvas-border text-[11px] uppercase tracking-wider text-ink-secondary">
                    <th className="py-2.5 pr-3 font-semibold">Rank</th>
                    <th className="py-2.5 pr-3 font-semibold">Settlement</th>
                    <th className="py-2.5 pr-3 font-semibold">Isolation Risk</th>
                    <th className="py-2.5 pr-3 font-semibold">Min Supply Runway</th>
                    <th className="py-2.5 pr-3 font-semibold">Vulnerable Residents</th>
                    <th className="py-2.5 font-semibold">Data Limitations</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-canvas-border/70">
                  {priorities.map((p) => {
                    const surv = shortages.find((s) => s.settlement_code === p.settlement_code);
                    return (
                      <tr key={p.settlement_code} className="hover:bg-canvas-ground/60">
                        <td className="py-3 pr-3 font-mono font-semibold tabular-nums text-sepal-ink">
                          #{p.rank}
                        </td>
                        <td className="py-3 pr-3 font-semibold text-ink-primary">
                          {p.settlement_name}{" "}
                          <span className="font-normal text-ink-secondary">({p.valley})</span>
                        </td>
                        <td className="py-3 pr-3 font-mono font-semibold tabular-nums">
                          {p.isolation_risk_score}/100
                        </td>
                        <td className="py-3 pr-3 tabular-nums">
                          {p.min_days_of_supply !== null
                            ? `${p.min_days_of_supply} days (${p.overall_survival_status})`
                            : surv?.overall_status ?? "insufficient_data"}
                        </td>
                        <td className="py-3 pr-3 tabular-nums">
                          {p.vulnerable_population_count !== null
                            ? `${p.vulnerable_population_count} / ${p.total_population}`
                            : "Not recorded"}
                        </td>
                        <td className="py-3 text-ink-secondary">
                          {p.data_limitations.length > 0 ? p.data_limitations[0] : "Complete"}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>

          {/* Depot Staging Recommendations (Human Approval Boundary) */}
          <section className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument sm:p-6">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-canvas-border pb-4">
              <div className="flex items-center gap-2.5">
                <Truck className="h-5 w-5 text-sepal-ink" />
                <div>
                  <h2 className="text-base font-semibold text-ink-primary">
                    Depot Staging Recommendations (14-Day Horizon)
                  </h2>
                  <p className="text-xs text-ink-secondary">
                    Connectivity-aware resupply routing from verified district depots.
                  </p>
                </div>
              </div>
              <span className="rounded-full border border-signal-amberBorder bg-signal-amberBg px-3 py-1 text-xs font-semibold text-signal-amber">
                Recommendation Only · Human Approval Required
              </span>
            </div>
            {stagingPlan && (
              <p className="mt-3 flex items-center gap-1.5 text-xs text-ink-secondary">
                <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-signal-amber" />
                {stagingPlan.advisory_notice}
              </p>
            )}
            <div className="mt-4 space-y-2.5">
              {!stagingPlan || stagingPlan.recommendations.length === 0 ? (
                <EmptyInstrumentState
                  icon={<Truck className="h-5 w-5" />}
                  title="No calculated supply deficits yet"
                  description="Record verified settlement demographics, village inventories, and depot stock to generate connectivity-aware staging recommendations."
                />
              ) : (
                stagingPlan.recommendations.map((rec, idx) => (
                  <div
                    key={`${rec.settlement_code}-${rec.category}-${idx}`}
                    className="rounded-xl border border-canvas-border bg-canvas-ground p-3.5 text-xs"
                  >
                    <p className="font-semibold text-ink-primary">
                      {rec.settlement_name} — {rec.category}: recommend{" "}
                      <span className="font-mono tabular-nums">
                        {rec.recommended_quantity} {rec.unit}
                      </span>{" "}
                      from {rec.source_depot_name ?? "Airlift / Pass Clearance Needed"}
                    </p>
                    <p className="mt-1 text-ink-secondary">{rec.action_note}</p>
                  </div>
                ))
              )}
            </div>
          </section>
        </>
      )}
    </div>
  );
}
