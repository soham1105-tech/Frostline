import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Cloud,
  CloudRain,
  Package,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Truck,
} from "lucide-react";
import { AreaMessagesPanel } from "@/components/AreaMessagesPanel";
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
  fetchAwsPipelineStatus,
  generateSituationBrief,
  transitionAction,
  triggerAwsPipelineCycle,
  triggerWeatherSync,
  updatePassStatus,
  upsertSettlementDemographics,
  upsertSettlementInventory,
  verifyCommunityReport,
  type AwsPipelineStatusResponse,
  type CommunityReportItem,
  type IsolationItem,
  type MountainPassItem,
  type OperationalActionItem,
  type OperationalAlertItem,
  type PriorityItem,
  type SettlementSurvivalItem,
  type SituationBriefResponse,
  type StagingPlanResponse,
  type UserRole,
  type WeatherLatestItem,
} from "@/lib/api";

interface OperationsWorkspaceProps {
  accessToken: string;
  currentUserId: string;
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
  liveTick?: number;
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

function friendlyActionStatus(st: OperationalActionItem["status"]): string {
  switch (st) {
    case "open":
      return "New";
    case "acknowledged":
      return "Seen";
    case "dispatched":
      return "Team Sent";
    case "verified":
      return "Done";
    case "closed":
      return "Closed";
  }
}

function friendlyVerifyStatus(st: string): string {
  switch (st) {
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

function friendlyEventName(raw: string): string {
  switch (raw) {
    case "pass.status_changed":
      return "Road status updated";
    case "weather.synced":
      return "Weather updated";
    case "visual.incident_reported":
      return "New photo report";
    case "visual.incident_verified":
      return "Photo report checked";
    case "emergency.report_submitted":
      return "New villager report";
    case "emergency.report_verified":
      return "Villager report checked";
    case "operations.action_transitioned":
    case "operational.action_drafted_from_intelligence":
      return "Rescue task updated";
    case "resource.inventory_updated":
      return "Village stock updated";
    default:
      return "District update";
  }
}

function cleanHumanBrief(raw: string): string {
  return raw
    .replace(/\*\*/g, "")
    .replace(/\s*\(source:\s*`[^`]+`\)/gi, "")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/\bIN-HP-LS\b/g, "Lahaul-Spiti")
    .trim();
}

export function OperationsAndResourcesWorkspace({
  accessToken,
  currentUserId,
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
  liveTick = 0,
  onRefreshAll,
}: OperationsWorkspaceProps) {
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [contactCitizenId, setContactCitizenId] = useState<string | null>(null);

  const [actionSettlement, setActionSettlement] = useState("LS-LOSAR");
  const [actionTitle, setActionTitle] = useState("");
  const [actionDesc, setActionDesc] = useState("");

  // Quick Village Stock & Population entry state (solves Supplies tab dead-end!)
  const [entryOpen, setEntryOpen] = useState(false);
  const [entrySettlement, setEntrySettlement] = useState("LS-LOSAR");
  const [entryTotalPop, setEntryTotalPop] = useState("350");
  const [entryElderly, setEntryElderly] = useState("45");
  const [entryChildren, setEntryChildren] = useState("30");
  const [entryStockCategory, setEntryStockCategory] = useState("food");
  const [entryStockQty, setEntryStockQty] = useState("500");

  const stockUnits: Record<string, string> = {
    food: "kg",
    drinking_water: "liters",
    heating_fuel: "kwh_equiv",
    essential_medicine: "patient_days",
  };

  async function handleSaveVillageInfo(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const pop = Number(entryTotalPop);
    const elderly = Number(entryElderly);
    const children = Number(entryChildren);
    const qty = Number(entryStockQty);
    const villageName =
      isolation.find((i) => i.settlement_code === entrySettlement)?.settlement_name ??
      entrySettlement;
    await runTask(`Saved population and stock for ${villageName}.`, async () => {
      if (!Number.isNaN(pop) && pop > 0) {
        await upsertSettlementDemographics(accessToken, entrySettlement, {
          total_population: pop,
          households: Math.max(1, Math.round(pop / 4)),
          elderly_count: Math.max(0, Number.isNaN(elderly) ? 0 : elderly),
          children_under_5_count: Math.max(0, Number.isNaN(children) ? 0 : children),
          persons_with_disabilities_count: 0,
          chronic_medical_dependent_count: 0,
          provenance: "verified",
          source: "District Control Room Entry",
        });
      }
      if (!Number.isNaN(qty) && qty >= 0) {
        await upsertSettlementInventory(accessToken, entrySettlement, {
          items: [{ category: entryStockCategory, quantity: qty, unit: stockUnits[entryStockCategory] }],
          provenance: "verified",
          source: "District Control Room Entry",
          reason: "District supplies update",
        });
      }
    });
  }

  const [awsPipeline, setAwsPipeline] = useState<AwsPipelineStatusResponse | null>(null);
  const [awsBusy, setAwsBusy] = useState(false);
  const [brief, setBrief] = useState<SituationBriefResponse | null>(null);
  const [briefBusy, setBriefBusy] = useState(false);

  const isCommanderOrAdmin = role === "commander" || role === "admin";

  async function handleGenerateBedrockBrief() {
    setBriefBusy(true);
    setError(null);
    try {
      const res = await generateSituationBrief(accessToken, districtCode, {
        preferBedrock: true,
      });
      setBrief(res);
    } catch (err) {
      setError(
        err instanceof ApiClientError ? err.message : "Could not generate situation brief."
      );
    } finally {
      setBriefBusy(false);
    }
  }

  const refreshAwsPipeline = useCallback(async () => {
    if (!isCommanderOrAdmin || section !== "operations") return;
    try {
      const st = await fetchAwsPipelineStatus(accessToken, districtCode);
      setAwsPipeline(st);
    } catch {
      // Keep previous status if probe fails transiently
    }
  }, [accessToken, districtCode, isCommanderOrAdmin, section]);

  useEffect(() => {
    void refreshAwsPipeline();
  }, [refreshAwsPipeline, reports.length, actions.length, passes.length]);

  async function handleRunAwsCycle() {
    setAwsBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await triggerAwsPipelineCycle(accessToken, districtCode);
      await refreshAwsPipeline();
      await onRefreshAll();
      setNotice(
        `All updates synced: sent ${res.outbox_publish.published} update(s) and handled ${res.sqs_consume.processed} alert(s).`
      );
    } catch (err) {
      setError(
        err instanceof ApiClientError ? err.message : "Could not sync right now. Please try again."
      );
    } finally {
      setAwsBusy(false);
    }
  }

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
                      Village Weather
                    </h2>
                    <p className="text-xs text-ink-secondary">
                      Latest mountain weather forecast for each village
                    </p>
                  </div>
                </div>
                <PrimaryButton
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    void runTask("Weather forecast updated.", async () => {
                      await triggerWeatherSync(accessToken, districtCode);
                    })
                  }
                  className="min-h-[42px] px-3.5 text-xs"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${busy ? "animate-spin" : ""}`} />
                  Update Weather
                </PrimaryButton>
              </div>

              <div className="mt-3 divide-y divide-canvas-border">
                {weather.map((w) => (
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
                        <span className="text-ink-muted">Not updated yet</span>
                      )}
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                          w.freshness_status === "fresh"
                            ? "border-signal-verifiedBorder bg-signal-verifiedBg text-signal-verified"
                            : "border-signal-amberBorder bg-signal-amberBg text-signal-amber"
                        }`}
                      >
                        {w.freshness_status === "fresh" ? "Up to date" : "Needs update"}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </section>

            <section className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument lg:col-span-6">
              <div className="border-b border-canvas-border pb-4">
                <h2 className="text-base font-semibold text-ink-primary">
                  Mountain Passes &amp; Main Roads
                </h2>
                <p className="mt-0.5 text-xs text-ink-secondary">
                  Roads stay marked &ldquo;unknown&rdquo; until an officer confirms them on the ground.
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
                        <strong className="text-ink-primary">
                          {mp.operational_status === "open"
                            ? "Open"
                            : mp.operational_status === "closed"
                              ? "Closed"
                              : mp.operational_status === "restricted"
                                ? "Caution"
                                : "Unchecked"}
                        </strong>
                      </p>
                    </div>
                    <div className="flex gap-1.5">
                      {(
                        [
                          { id: "open", label: "Open", activeCls: "border-emerald-700 bg-emerald-700 text-white" },
                          { id: "restricted", label: "Caution", activeCls: "border-amber-600 bg-amber-600 text-white" },
                          { id: "closed", label: "Closed", activeCls: "border-red-700 bg-red-700 text-white" },
                        ] as const
                      ).map((st) => (
                        <button
                          key={st.id}
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            void runTask(`Updated ${mp.name} to ${st.label}.`, async () => {
                              await updatePassStatus(accessToken, mp.code, {
                                operational_status: st.id,
                                status_provenance: "verified",
                                status_source: "District Control Room",
                              });
                            })
                          }
                          className={`btn-press min-h-[38px] rounded-lg border px-2.5 text-[11px] font-semibold transition-colors ${
                            mp.operational_status === st.id
                              ? st.activeCls
                              : "border-canvas-border bg-canvas-ground text-ink-primary hover:bg-sepal-soft"
                          }`}
                        >
                          {st.label}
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
                    District Alerts{" "}
                    <span className="font-mono text-xs font-normal tabular-nums text-ink-muted">
                      ({alerts.length})
                    </span>
                  </h2>
                </div>
                <PrimaryButton
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    void runTask("Checked district alerts.", async () => {
                      await evaluateAlerts(accessToken, districtCode);
                    })
                  }
                  className="min-h-[42px] px-3.5 text-xs"
                >
                  Check Alerts
                </PrimaryButton>
              </div>
              <div className="mt-4 space-y-2.5">
                {alerts.length === 0 ? (
                  <EmptyInstrumentState
                    icon={<ShieldAlert className="h-5 w-5" />}
                    title="No active alerts"
                    description="Tap Check Alerts after updating weather or village stock to see if any village needs help."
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
                  Response Tasks
                </h2>
                <p className="mt-0.5 text-xs text-ink-secondary">
                  Steps: New → Seen → Team Sent (Officer approval) → Done → Closed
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
                    placeholder="Task title (e.g. Send ration truck)..."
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
                    placeholder="What needs to be sent or cleared..."
                    className="min-h-[44px] flex-1 rounded-xl border border-canvas-border bg-white px-3 text-xs text-ink-primary"
                  />
                  <PrimaryButton type="submit" disabled={busy} className="min-h-[44px] px-4 text-xs">
                    Add Task
                  </PrimaryButton>
                </div>
              </form>

              <div className="mt-4 space-y-2.5">
                {actions.length === 0 ? (
                  <EmptyInstrumentState
                    icon={<CheckCircle2 className="h-5 w-5" />}
                    title="No response tasks yet"
                    description="Add a supply delivery or road clearance task above to track progress step by step."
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
                          <span className="rounded-full border border-sepal/35 bg-sepal-soft px-2.5 py-0.5 text-[11px] font-semibold text-sepal-ink">
                            {friendlyActionStatus(act.status)}
                          </span>
                        </div>
                        <p className="mt-1 text-ink-secondary">
                          {act.description
                            .replace(/Human-verified visual incident [0-9a-f-]{36} \([^)]*\)\.\s*/i, "Verified photo report. ")
                            .replace(/Reviewed by \w+ in Visual Intelligence workspace\./i, "Reviewed in Photo Reports.")}
                        </p>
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
                            {next === "acknowledged"
                              ? "Mark as Seen"
                              : next === "dispatched"
                                ? "Approve & Send Team"
                                : next === "verified"
                                  ? "Confirm Work Done"
                                  : "Approve & Close Task"}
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
                Citizen Reports to Check{" "}
                <span className="font-mono text-xs font-normal tabular-nums text-ink-muted">
                  ({reports.length})
                </span>
              </h2>
              <p className="mt-0.5 text-xs text-ink-secondary">
                Reports sent by locals stay marked unconfirmed until an officer checks them.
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
                        {isolation.find((i) => i.settlement_code === rep.settlement_code)?.settlement_name
                          ? `${isolation.find((i) => i.settlement_code === rep.settlement_code)?.settlement_name} · `
                          : ""}
                        {rep.category.replace(/_/g, " ")} ·{" "}
                        <strong className="text-ink-primary">
                          {friendlyVerifyStatus(rep.verification_status)}
                        </strong>{" "}
                        · Locals confirmed: <strong className="tabular-nums">{rep.confirm_count}</strong>{" "}
                        · {new Date(rep.created_at).toLocaleDateString()}
                      </p>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <SecondaryButton
                        type="button"
                        onClick={() => {
                          setContactCitizenId(rep.reporter_user_id);
                          document
                            .getElementById("area-messages-panel")
                            ?.scrollIntoView({ behavior: "smooth", block: "center" });
                        }}
                        className="min-h-[40px] px-3 text-xs"
                      >
                        Message
                      </SecondaryButton>
                      {rep.verification_status !== "responder_verified" &&
                        rep.verification_status !== "rejected" && (
                          <>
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
                          </>
                        )}
                    </div>
                  </div>
                ))
              )}
            </div>
          </section>

          {/* Contact Citizens in Your Area */}
          <AreaMessagesPanel
            accessToken={accessToken}
            districtCode={districtCode}
            currentUserId={currentUserId}
            mode="officer"
            villages={isolation.map((i) => ({ code: i.settlement_code, name: i.settlement_name }))}
            liveTick={liveTick}
            preselectedCitizenId={contactCitizenId}
          />

          {/* Live Backup & Alert Sync Status */}
          {isCommanderOrAdmin && awsPipeline && (
            <section className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-canvas-border pb-4">
                <div className="flex items-center gap-2.5">
                  <Cloud className="h-5 w-5 text-sepal-ink" />
                  <div>
                    <h2 className="text-base font-semibold text-ink-primary">
                      Live Backup &amp; Alert Sync{" "}
                      <span className="ml-1.5 rounded-full bg-sepal-soft px-2.5 py-0.5 text-[11px] font-semibold text-sepal-ink">
                        {awsPipeline.mode === "aws_cloud"
                          ? "Connected (Mumbai)"
                          : "Connected (Local)"}
                      </span>
                    </h2>
                    <p className="mt-0.5 text-xs text-ink-secondary">
                      Checks that villager photos and emergency road updates are safely saved and
                      delivered.
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <SecondaryButton
                    type="button"
                    disabled={awsBusy}
                    onClick={() => void refreshAwsPipeline()}
                    className="min-h-[40px] px-3 text-xs"
                  >
                    <RefreshCw className={`h-3.5 w-3.5 ${awsBusy ? "animate-spin" : ""}`} />
                    Check Status
                  </SecondaryButton>
                  <PrimaryButton
                    type="button"
                    disabled={awsBusy}
                    onClick={() => void handleRunAwsCycle()}
                    className="min-h-[40px] px-3.5 text-xs"
                  >
                    Sync Now
                  </PrimaryButton>
                </div>
              </div>

              <div className="mt-4 grid gap-3 text-xs sm:grid-cols-2 lg:grid-cols-4">
                <div className="rounded-xl border border-canvas-border bg-canvas-ground p-3.5">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-ink-primary">Saved Photos</span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                        awsPipeline.s3.status === "connected"
                          ? "bg-emerald-50 text-emerald-900"
                          : "bg-amber-50 text-amber-900"
                      }`}
                    >
                      {awsPipeline.s3.status === "connected" ? "Connected" : "Checking"}
                    </span>
                  </div>
                  <p className="mt-1.5 text-[11px] text-ink-secondary">
                    {awsPipeline.s3.object_count ?? 0} photo(s) backed up privately
                  </p>
                </div>

                <div className="rounded-xl border border-canvas-border bg-canvas-ground p-3.5">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-ink-primary">Alert Delivery</span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                        awsPipeline.eventbridge.status === "connected"
                          ? "bg-emerald-50 text-emerald-900"
                          : "bg-amber-50 text-amber-900"
                      }`}
                    >
                      {awsPipeline.eventbridge.status === "connected" ? "Connected" : "Checking"}
                    </span>
                  </div>
                  <p className="mt-1.5 text-[11px] text-ink-secondary">
                    Active · ready to deliver district alerts
                  </p>
                </div>

                <div className="rounded-xl border border-canvas-border bg-canvas-ground p-3.5">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-ink-primary">Pending Alerts</span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                        awsPipeline.sqs.status === "connected"
                          ? "bg-emerald-50 text-emerald-900"
                          : "bg-amber-50 text-amber-900"
                      }`}
                    >
                      {awsPipeline.sqs.status === "connected" ? "Connected" : "Checking"}
                    </span>
                  </div>
                  <p className="mt-1.5 text-[11px] text-ink-secondary">
                    Waiting: {awsPipeline.sqs.messages_available ?? 0} · Failed:{" "}
                    {awsPipeline.sqs.dlq_messages ?? 0}
                  </p>
                </div>

                <div className="rounded-xl border border-canvas-border bg-canvas-ground p-3.5">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-ink-primary">Updates Handled</span>
                    <span className="rounded-full bg-sepal-soft px-2 py-0.5 font-mono text-[10px] font-semibold text-sepal-ink">
                      {awsPipeline.processed_events_total}
                    </span>
                  </div>
                  <p className="mt-1.5 text-[11px] text-ink-secondary">
                    Waiting: {awsPipeline.outbox_counts.pending ?? 0} · Sent:{" "}
                    {awsPipeline.outbox_counts.published ?? 0}
                  </p>
                </div>
              </div>

              {awsPipeline.recent_processed_events.length > 0 && (
                <div className="mt-3 border-t border-canvas-border pt-3">
                  <p className="text-[11px] font-semibold text-ink-muted">
                    Recent Updates Handled
                  </p>
                  <div className="mt-1.5 flex flex-wrap gap-1.5">
                    {awsPipeline.recent_processed_events.slice(0, 5).map((ev) => (
                      <span
                        key={ev.event_id}
                        className="inline-flex items-center gap-1 rounded-full border border-canvas-border bg-canvas-ground px-2.5 py-0.5 text-[11px] text-ink-secondary"
                      >
                        <CheckCircle2 className="h-3 w-3 text-signal-verified" />
                        <span>{friendlyEventName(ev.event_type)}</span>
                      </span>
                    ))}
                  </div>
                </div>
              )}

              {/* Quick District Summary */}
              <div className="mt-4 rounded-xl border border-sepal-rule bg-canvas-ground p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Sparkles className="h-4 w-4 text-sepal-ink" />
                    <div>
                      <p className="text-xs font-semibold text-ink-primary">
                        Quick District Summary
                      </p>
                      <p className="text-[11px] text-ink-secondary">
                        Reads latest weather, closed roads, and village risk — officers always make
                        the final decision.
                      </p>
                    </div>
                  </div>
                  <PrimaryButton
                    type="button"
                    disabled={briefBusy}
                    onClick={() => void handleGenerateBedrockBrief()}
                    className="min-h-[38px] px-3.5 text-xs"
                  >
                    <Sparkles className={`h-3.5 w-3.5 ${briefBusy ? "animate-pulse" : ""}`} />
                    {briefBusy ? "Preparing..." : "Get Live Summary"}
                  </PrimaryButton>
                </div>

                {brief && (
                  <div className="mt-3 rounded-xl border border-canvas-border bg-white p-3.5 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-canvas-border pb-2">
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-[10.5px] font-semibold ${
                          brief.generation_mode === "bedrock_ai"
                            ? "bg-emerald-50 text-emerald-900"
                            : "bg-amber-50 text-amber-950"
                        }`}
                      >
                        {brief.generation_mode === "bedrock_ai"
                          ? "Live Smart Summary"
                          : "Offline Summary"}
                      </span>
                      <span className="font-mono text-[10.5px] text-ink-muted">
                        Based on {brief.evidence.length} live check(s)
                      </span>
                    </div>
                    <p className="mt-2.5 whitespace-pre-line leading-relaxed text-ink-primary">
                      {cleanHumanBrief(brief.executive_summary)}
                    </p>
                    <p className="mt-2 text-[11px] font-medium text-ink-secondary">
                      An officer must always approve before sending a rescue team or closing a road.
                    </p>
                  </div>
                )}
              </div>
            </section>
          )}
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
                    Village Supply Needs
                  </h2>
                  <p className="text-xs text-ink-secondary">
                    Villages ranked by road risk, days of food/fuel left, and elderly or vulnerable
                    residents.
                  </p>
                </div>
              </div>
              <div className="flex items-center gap-2">
                <PrimaryButton
                  type="button"
                  onClick={() => setEntryOpen((v) => !v)}
                  className="min-h-[40px] px-3.5 text-xs"
                >
                  {entryOpen ? "Hide Entry Form" : "+ Enter Village Stock / Population"}
                </PrimaryButton>
                <ProvenanceBadge provenance="estimated" />
              </div>
            </div>

            {entryOpen && (
              <form
                onSubmit={handleSaveVillageInfo}
                className="mt-4 space-y-3 rounded-xl border border-canvas-border bg-canvas-ground p-4 text-xs"
              >
                <p className="font-semibold text-ink-primary">
                  Update Village Population &amp; Available Supplies
                </p>
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
                  <div>
                    <label className="block font-medium text-ink-secondary">Village</label>
                    <select
                      value={entrySettlement}
                      onChange={(e) => setEntrySettlement(e.target.value)}
                      className="mt-1 min-h-[42px] w-full rounded-lg border border-canvas-border bg-white px-2.5 text-xs"
                    >
                      {isolation.map((i) => (
                        <option key={i.settlement_code} value={i.settlement_code}>
                          {i.settlement_name}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="block font-medium text-ink-secondary">Total People</label>
                    <input
                      type="number"
                      min={0}
                      value={entryTotalPop}
                      onChange={(e) => setEntryTotalPop(e.target.value)}
                      className="mt-1 min-h-[42px] w-full rounded-lg border border-canvas-border bg-white px-2.5 font-mono text-xs"
                    />
                  </div>
                  <div>
                    <label className="block font-medium text-ink-secondary">Elderly / Under 5</label>
                    <div className="mt-1 grid grid-cols-2 gap-1.5">
                      <input
                        type="number"
                        min={0}
                        aria-label="Elderly count"
                        value={entryElderly}
                        onChange={(e) => setEntryElderly(e.target.value)}
                        className="min-h-[42px] w-full rounded-lg border border-canvas-border bg-white px-2 font-mono text-xs"
                      />
                      <input
                        type="number"
                        min={0}
                        aria-label="Children under 5"
                        value={entryChildren}
                        onChange={(e) => setEntryChildren(e.target.value)}
                        className="min-h-[42px] w-full rounded-lg border border-canvas-border bg-white px-2 font-mono text-xs"
                      />
                    </div>
                  </div>
                  <div>
                    <label className="block font-medium text-ink-secondary">Supply Type</label>
                    <select
                      value={entryStockCategory}
                      onChange={(e) => setEntryStockCategory(e.target.value)}
                      className="mt-1 min-h-[42px] w-full rounded-lg border border-canvas-border bg-white px-2.5 text-xs"
                    >
                      <option value="food">Food / Ration (kg)</option>
                      <option value="drinking_water">Water (litres)</option>
                      <option value="heating_fuel">Heating Fuel (units)</option>
                      <option value="essential_medicine">Medicine (days)</option>
                    </select>
                  </div>
                  <div>
                    <label className="block font-medium text-ink-secondary">Available Stock</label>
                    <input
                      type="number"
                      min={0}
                      value={entryStockQty}
                      onChange={(e) => setEntryStockQty(e.target.value)}
                      className="mt-1 min-h-[42px] w-full rounded-lg border border-canvas-border bg-white px-2.5 font-mono text-xs"
                    />
                  </div>
                </div>
                <div className="flex justify-end">
                  <PrimaryButton type="submit" disabled={busy} className="min-h-[40px] px-4 text-xs">
                    Save Village Info
                  </PrimaryButton>
                </div>
              </form>
            )}

            <div className="mt-4 overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-canvas-border text-[11px] uppercase tracking-wider text-ink-secondary">
                    <th className="py-2.5 pr-3 font-semibold">Rank</th>
                    <th className="py-2.5 pr-3 font-semibold">Village</th>
                    <th className="py-2.5 pr-3 font-semibold">Cut-off Risk</th>
                    <th className="py-2.5 pr-3 font-semibold">Days of Stock Left</th>
                    <th className="py-2.5 pr-3 font-semibold">Elderly / Vulnerable</th>
                    <th className="py-2.5 font-semibold">Missing Info</th>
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
                          {Math.round(p.isolation_risk_score)}/100
                        </td>
                        <td className="py-3 pr-3 tabular-nums">
                          {p.min_days_of_supply !== null
                            ? `${p.min_days_of_supply} days`
                            : surv?.overall_status && surv.overall_status !== "insufficient_data"
                              ? surv.overall_status
                              : "Not entered"}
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
                    Suggested Supply Plan (Next 14 Days)
                  </h2>
                  <p className="text-xs text-ink-secondary">
                    Recommended food, fuel, and medicine to send from nearby district depots.
                  </p>
                </div>
              </div>
              <span className="rounded-full border border-signal-amberBorder bg-signal-amberBg px-3 py-1 text-xs font-semibold text-signal-amber">
                Suggestion Only · Needs Officer Approval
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
                  title="No shortages calculated yet"
                  description="Enter village population, village stock, and depot stock to see suggested supply deliveries."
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
