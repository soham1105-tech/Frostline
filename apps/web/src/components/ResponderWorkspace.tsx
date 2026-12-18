import { useState, type FormEvent } from "react";
import {
  CheckCircle2,
  ClipboardCheck,
  Compass,
  Package,
  RefreshCw,
  Route,
} from "lucide-react";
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
  districtCode: string;
  passes: MountainPassItem[];
  isolation: IsolationItem[];
  actions: OperationalActionItem[];
  reports: CommunityReportItem[];
  onRefreshAll: () => Promise<void>;
}

/** Dedicated high-contrast, gloved-hand Field Responder interface for outdoor mountain work. */
export function ResponderWorkspace({
  accessToken,
  districtCode,
  passes,
  isolation,
  actions,
  reports,
  onRefreshAll,
}: ResponderWorkspaceProps) {
  const [busy, setBusy] = useState(false);
  const [banner, setBanner] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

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
            <h1 className="text-lg font-bold text-ink-primary">Field Operations Console</h1>
            <p className="text-xs text-ink-secondary">
              District {districtCode} · {pendingReports.length} unverified reports ·{" "}
              {actionableTasks.length} field tasks ready
            </p>
          </div>
        </div>
        <PrimaryButton
          type="button"
          disabled={busy}
          onClick={() =>
            void exec("Synced latest Open-Meteo forecasts.", async () => {
              await triggerWeatherSync(accessToken, districtCode);
            })
          }
        >
          <RefreshCw className={`h-4 w-4 ${busy ? "animate-spin" : ""}`} />
          Sync Weather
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
          <h2 className="text-base font-semibold text-ink-primary">Mountain Pass Status Updates</h2>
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
                {(["open", "restricted", "closed"] as const).map((st) => (
                  <button
                    key={st}
                    type="button"
                    disabled={busy}
                    onClick={() =>
                      void exec(`Pass ${mp.name} marked ${st}.`, async () => {
                        await updatePassStatus(accessToken, mp.code, {
                          operational_status: st,
                          status_provenance: "verified",
                          status_source: "Field Responder Visual Check",
                        });
                      })
                    }
                    className={`btn-press min-h-[48px] rounded-xl border px-3 text-xs font-semibold capitalize ${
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

      {/* 2. Field Tasks (Acknowledge Open / Verify Dispatched) */}
      <section className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument">
        <div className="flex items-center gap-2">
          <ClipboardCheck className="h-5 w-5 text-sepal-ink" />
          <h2 className="text-base font-semibold text-ink-primary">
            Assigned Field Tasks ({actionableTasks.length})
          </h2>
        </div>
        {actionableTasks.length === 0 ? (
          <p className="mt-3 text-sm text-ink-secondary">
            No open or dispatched field tasks awaiting responder confirmation right now.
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
                      {act.settlement_code} · Status: <strong>{act.status}</strong>
                    </p>
                  </div>
                  <PrimaryButton
                    type="button"
                    disabled={busy}
                    onClick={() =>
                      void exec(`Task marked ${nextStatus}.`, async () => {
                        await transitionAction(accessToken, act.id, {
                          to_status: nextStatus,
                          expected_version: act.version,
                          notes: `Confirmed on-site by field responder (${nextStatus}).`,
                          human_approval_confirmed: false,
                        });
                      })
                    }
                    className="min-h-[48px]"
                  >
                    <CheckCircle2 className="h-4 w-4" />
                    {nextStatus === "acknowledged" ? "Acknowledge Task" : "Verify Field Delivery"}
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
            Unverified Citizen Reports ({pendingReports.length})
          </h2>
          {pendingReports.length === 0 ? (
            <p className="mt-3 text-sm text-ink-secondary">All citizen reports have been reviewed.</p>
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
                      Verify Incident
                    </PrimaryButton>
                    <SecondaryButton
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void exec("Report closed as unconfirmed.", async () => {
                          await verifyCommunityReport(accessToken, rep.id, {
                            verification_status: "rejected",
                            expected_version: rep.version,
                            notes: "Not observed on site.",
                          });
                        })
                      }
                      className="min-h-[46px] text-xs"
                    >
                      Reject
                    </SecondaryButton>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument">
          <div className="flex items-center gap-2">
            <Package className="h-5 w-5 text-sepal-ink" />
            <h2 className="text-base font-semibold text-ink-primary">Quick Village Stock Log</h2>
          </div>
          <p className="mt-1 text-xs text-ink-secondary">
            Record physically counted survival supplies to keep burn-rate runways accurate.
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
                <option value="food">Food (kg)</option>
                <option value="drinking_water">Water (liters)</option>
                <option value="heating_fuel">Heating Fuel (kWh)</option>
                <option value="essential_medicine">Medicine (patient-days)</option>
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
            <PrimaryButton type="submit" disabled={busy} className="min-h-[48px] w-full">
              Save Verified Stock Count
            </PrimaryButton>
          </form>
        </section>
      </div>
    </div>
  );
}
