import { useState, type FormEvent } from "react";
import {
  CheckCircle2,
  ClipboardCheck,
  Compass,
  Package,
  RefreshCw,
  Route,
} from "lucide-react";
import { AreaMessagesPanel } from "@/components/AreaMessagesPanel";
import { PrimaryButton, SecondaryButton } from "@/components/ui/Primitives";
import {
  ApiClientError,
  transitionAction,
  triggerWeatherSync,
  updatePassStatus,
  upsertSettlementInventory,
  verifyCommunityReport,
  type CommunityReportItem,
  type IsolationItem,
  type MountainPassItem,
  type OperationalActionItem,
} from "@/lib/api";

interface ResponderWorkspaceProps {
  accessToken: string;
  currentUserId: string;
  districtCode: string;
  passes: MountainPassItem[];
  isolation: IsolationItem[];
  actions: OperationalActionItem[];
  reports: CommunityReportItem[];
  liveTick?: number;
  onRefreshAll: () => Promise<void>;
}

/** Dedicated high-contrast, gloved-hand Field Responder interface for outdoor mountain work. */
export function ResponderWorkspace({
  accessToken,
  currentUserId,
  districtCode,
  passes,
  isolation,
  actions,
  reports,
  liveTick = 0,
  onRefreshAll,
}: ResponderWorkspaceProps) {
  const [busy, setBusy] = useState(false);
  const [banner, setBanner] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const [contactCitizenId, setContactCitizenId] = useState<string | null>(null);

  // Quick field stock update state
  const [stockSettlement, setStockSettlement] = useState("LS-LOSAR");
  const [stockCategory, setStockCategory] = useState("food");
  const [stockQty, setStockQty] = useState("500");

  const unitMap: Record<string, string> = {
    food: "kg",
    drinking_water: "liters",
    heating_fuel: "kwh_equiv",
    essential_medicine: "patient_days",
  };

  async function exec(label: string, fn: () => Promise<void>) {
    setBusy(true);
    setBanner(null);
    try {
      await fn();
      await onRefreshAll();
      setBanner({ kind: "ok", text: label });
    } catch (err) {
      setBanner({
        kind: "err",
        text: err instanceof ApiClientError ? `${err.message} (${err.code})` : "Field update failed.",
      });
    } finally {
      setBusy(false);
    }
  }

  async function handleStockSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const qty = Number(stockQty);
    if (Number.isNaN(qty) || qty < 0) return;
    await exec(`Recorded verified ${stockCategory.replace("_", " ")} stock for ${stockSettlement}.`, async () => {
      await upsertSettlementInventory(accessToken, stockSettlement, {
        items: [{ category: stockCategory, quantity: qty, unit: unitMap[stockCategory] }],
        provenance: "verified",
        source: "Field Responder Physical Verification",
        reason: "On-site winter stock check",
      });
    });
  }

  const actionableTasks = actions.filter(
    (a) => a.status === "open" || a.status === "dispatched"
  );
  const pendingReports = reports.filter(
    (r) => r.verification_status === "unverified" || r.verification_status === "community_corroborated"
  );

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      {/* High-Contrast Field Dispatch Header */}
      <section className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument">
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-sepal text-white">
            <Compass className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-lg font-bold text-ink-primary">Field Officer Dashboard</h1>
            <p className="text-xs text-ink-secondary">
              {pendingReports.length} {pendingReports.length === 1 ? "report" : "reports"} to check
              {" · "}
              {actionableTasks.length} {actionableTasks.length === 1 ? "task" : "tasks"} assigned
            </p>
          </div>
        </div>
        <PrimaryButton
          type="button"
          disabled={busy}
          onClick={() =>
            void exec("Weather forecast updated.", async () => {
              await triggerWeatherSync(accessToken, districtCode);
            })
          }
        >
          <RefreshCw className={`h-4 w-4 ${busy ? "animate-spin" : ""}`} />
          Update Weather
        </PrimaryButton>
      </section>

      {banner && (
        <div
          role="status"
          className={`rounded-xl border px-4 py-3 text-sm font-semibold ${
            banner.kind === "ok"
              ? "border-signal-verifiedBorder bg-signal-verifiedBg text-signal-verified"
              : "border-signal-criticalBorder bg-signal-criticalBg text-signal-critical"
          }`}
        >
          {banner.text}
        </div>
      )}

      {/* 1. Large-Control Mountain Pass Status */}
      <section className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument">
        <div className="flex items-center gap-2">
          <Route className="h-5 w-5 text-sepal-ink" />
          <h2 className="text-base font-semibold text-ink-primary">Update Road &amp; Pass Status</h2>
        </div>
        <div className="mt-4 divide-y divide-canvas-border">
          {passes.map((mp) => (
            <div key={mp.code} className="flex flex-col gap-3 py-3.5 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <p className="text-sm font-semibold text-ink-primary">
                  {mp.name}{" "}
                  <span className="font-mono text-xs font-normal tabular-nums text-ink-muted">
                    {mp.elevation_m}m
                  </span>
                </p>
                <p className="text-xs text-ink-secondary">
                  {mp.highway_ref} · Current: <strong className="capitalize">{mp.operational_status}</strong>
                </p>
              </div>
              <div className="grid grid-cols-3 gap-2">
                {(
                  [
                    { id: "open", label: "Open", activeClass: "border-emerald-700 bg-emerald-700 text-white" },
                    { id: "restricted", label: "Caution", activeClass: "border-amber-600 bg-amber-600 text-white" },
                    { id: "closed", label: "Closed", activeClass: "border-red-700 bg-red-700 text-white" },
                  ] as const
                ).map((st) => (
                  <button
                    key={st.id}
                    type="button"
                    disabled={busy}
                    onClick={() =>
                      void exec(`Road ${mp.name} marked ${st.label}.`, async () => {
                        await updatePassStatus(accessToken, mp.code, {
                          operational_status: st.id,
                          status_provenance: "verified",
                          status_source: "Field Officer Visual Check",
                        });
                      })
                    }
                    className={`btn-press min-h-[48px] rounded-xl border px-3 text-xs font-semibold transition-colors ${
                      mp.operational_status === st.id
                        ? st.activeClass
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

      {/* 2. Field Tasks (Acknowledge Open / Verify Dispatched) */}
      <section className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument">
        <div className="flex items-center gap-2">
          <ClipboardCheck className="h-5 w-5 text-sepal-ink" />
          <h2 className="text-base font-semibold text-ink-primary">
            Your Tasks ({actionableTasks.length})
          </h2>
        </div>
        {actionableTasks.length === 0 ? (
          <p className="mt-3 text-sm text-ink-secondary">
            No tasks waiting for you right now.
          </p>
        ) : (
          <div className="mt-4 divide-y divide-canvas-border">
            {actionableTasks.map((act) => {
              const nextStatus = act.status === "open" ? "acknowledged" : "verified";
              return (
                <div key={act.id} className="flex flex-col gap-3 py-4 sm:flex-row sm:items-center sm:justify-between">
                  <div>
                    <p className="text-sm font-semibold text-ink-primary">{act.title}</p>
                    <p className="mt-0.5 text-xs text-ink-secondary">
                      {isolation.find((i) => i.settlement_code === act.settlement_code)?.settlement_name ??
                        act.settlement_code}{" "}
                      · Status:{" "}
                      <strong>
                        {act.status === "open"
                          ? "New"
                          : act.status === "dispatched"
                            ? "Team Sent"
                            : act.status}
                      </strong>
                    </p>
                  </div>
                  <PrimaryButton
                    type="button"
                    disabled={busy}
                    onClick={() =>
                      void exec(
                        nextStatus === "acknowledged" ? "Task marked Seen." : "Task marked Done.",
                        async () => {
                          await transitionAction(accessToken, act.id, {
                            to_status: nextStatus,
                            expected_version: act.version,
                            notes: `Confirmed on-site by Field Officer.`,
                            human_approval_confirmed: false,
                          });
                        }
                      )
                    }
                    className="min-h-[48px]"
                  >
                    <CheckCircle2 className="h-4 w-4" />
                    {nextStatus === "acknowledged" ? "Mark Task Seen" : "Confirm Work Done"}
                  </PrimaryButton>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* 3. Citizen Field Report Verification + Quick Stock Check */}
      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument">
          <h2 className="text-base font-semibold text-ink-primary">
            Citizen Reports to Check ({pendingReports.length})
          </h2>
          {pendingReports.length === 0 ? (
            <p className="mt-3 text-sm text-ink-secondary">All citizen reports have been checked.</p>
          ) : (
            <div className="mt-4 space-y-3">
              {pendingReports.map((rep) => (
                <div key={rep.id} className="rounded-xl border border-canvas-border bg-canvas-ground p-4">
                  <p className="text-sm font-semibold text-ink-primary">{rep.title}</p>
                  <p className="mt-1 text-xs text-ink-secondary">{rep.description}</p>
                  <div className="mt-3 grid grid-cols-2 gap-2">
                    <PrimaryButton
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void exec("Report verified on-site.", async () => {
                          await verifyCommunityReport(accessToken, rep.id, {
                            verification_status: "responder_verified",
                            expected_version: rep.version,
                            notes: "Confirmed by field responder.",
                          });
                        })
                      }
                      className="min-h-[46px] text-xs"
                    >
                      Confirm Report
                    </PrimaryButton>
                    <SecondaryButton
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void exec("Report closed as not confirmed.", async () => {
                          await verifyCommunityReport(accessToken, rep.id, {
                            verification_status: "rejected",
                            expected_version: rep.version,
                            notes: "Not observed on site.",
                          });
                        })
                      }
                      className="min-h-[46px] text-xs"
                    >
                      Not Found
                    </SecondaryButton>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setContactCitizenId(rep.reporter_user_id);
                      document
                        .getElementById("area-messages-panel")
                        ?.scrollIntoView({ behavior: "smooth", block: "center" });
                    }}
                    className="mt-2 inline-flex min-h-[36px] items-center rounded-lg border border-canvas-border bg-white px-3 text-xs font-semibold text-sepal-ink hover:bg-sepal-soft"
                  >
                    Message Citizen
                  </button>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument">
          <div className="flex items-center gap-2">
            <Package className="h-5 w-5 text-sepal-ink" />
            <h2 className="text-base font-semibold text-ink-primary">Update Village Stock</h2>
          </div>
          <p className="mt-1 text-xs text-ink-secondary">
            Enter actual food, water, heating fuel, or medicine available in the village.
          </p>
          <form onSubmit={handleStockSubmit} className="mt-4 space-y-3">
            <select
              value={stockSettlement}
              onChange={(e) => setStockSettlement(e.target.value)}
              className="min-h-[48px] w-full rounded-xl border border-canvas-border bg-white px-3.5 text-sm"
            >
              {isolation.map((i) => (
                <option key={i.settlement_code} value={i.settlement_code}>
                  {i.settlement_name} ({i.valley})
                </option>
              ))}
            </select>
            <div className="grid grid-cols-2 gap-2">
              <select
                value={stockCategory}
                onChange={(e) => setStockCategory(e.target.value)}
                className="min-h-[48px] rounded-xl border border-canvas-border bg-white px-3 text-sm"
              >
                <option value="food">Food / Ration (kg)</option>
                <option value="drinking_water">Drinking Water (liters)</option>
                <option value="heating_fuel">Heating Fuel (litres / units)</option>
                <option value="essential_medicine">Medicine (days of supply)</option>
              </select>
              <input
                type="number"
                min={0}
                required
                value={stockQty}
                onChange={(e) => setStockQty(e.target.value)}
                className="min-h-[48px] rounded-xl border border-canvas-border bg-white px-3 text-sm font-mono tabular-nums"
              />
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[11px] text-ink-muted">Quick set:</span>
              {[100, 250, 500, 1000].map((preset) => (
                <button
                  key={preset}
                  type="button"
                  onClick={() => setStockQty(String(preset))}
                  className="btn-press min-h-[34px] rounded-lg border border-canvas-border bg-canvas-ground px-2.5 text-xs font-semibold text-ink-primary hover:bg-sepal-soft"
                >
                  {preset}
                </button>
              ))}
            </div>
            <PrimaryButton type="submit" disabled={busy} className="min-h-[48px] w-full">
              Save Village Stock
            </PrimaryButton>
          </form>
        </section>
      </div>

      {/* 4. Contact Citizens in Your Area */}
      <AreaMessagesPanel
        accessToken={accessToken}
        districtCode={districtCode}
        currentUserId={currentUserId}
        mode="officer"
        villages={isolation.map((i) => ({ code: i.settlement_code, name: i.settlement_name }))}
        liveTick={liveTick}
        preselectedCitizenId={contactCitizenId}
      />
    </div>
  );
}
