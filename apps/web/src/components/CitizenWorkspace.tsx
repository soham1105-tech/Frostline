import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import {
  AlertTriangle,
  Camera,
  CheckCircle2,
  CloudOff,
  PhoneCall,
  Radio,
  RefreshCw,
  Send,
  ThumbsDown,
  ThumbsUp,
  Volume2,
  VolumeX,
} from "lucide-react";
import { CitizenVisualSnapPanel } from "@/components/CitizenVisualSnapPanel";
import { OfflinePackPanel } from "@/components/OfflinePackPanel";
import { PrimaryButton, SecondaryButton, TopographicBackdrop } from "@/components/ui/Primitives";
import { VoiceMicButton } from "@/components/ui/VoiceMicButton";
import { isSpeechSynthesisSupported, speakText, stopSpeaking } from "@/lib/voice";
import {
  ApiClientError,
  fetchCitizenWarnings,
  fetchSettlements,
  listCommunityReports,
  submitCommunityReport,
  validateCommunityReport,
  type CitizenWarningItem,
  type CommunityReportItem,
  type SettlementItem,
} from "@/lib/api";
import {
  OfflineStorageExhaustedError,
  clearSubmittedOutboxItems,
  enqueueOfflineReport,
  listOutboxItems,
  readOfflineCache,
  reconcileOutboxAcknowledgements,
  recoverInterruptedOutboxItems,
  subscribeOfflineStateChanged,
  syncOutbox,
  writeOfflineCache,
  type DeliveryStage,
  type OutboxItem,
} from "@/lib/offlineOutbox";

function deliveryStageBadge(stage: DeliveryStage): { label: string; className: string } {
  switch (stage) {
    case "acknowledged":
      return {
        label: "Acknowledged",
        className: "bg-signal-verifiedBg text-signal-verified",
      };
    case "server_received":
      return {
        label: "Server Received",
        className: "bg-sepal-soft text-sepal-ink",
      };
    case "synchronising":
      return {
        label: "Synchronising",
        className: "bg-sky-50 text-sky-900",
      };
    case "permanent_failure":
      return {
        label: "Permanent Error",
        className: "bg-signal-criticalBg text-signal-critical",
      };
    case "conflict":
      return {
        label: "Conflict",
        className: "bg-signal-criticalBg text-signal-critical",
      };
    case "local_only":
      return {
        label: "Local Only",
        className: "bg-signal-amberBg text-signal-amber",
      };
    default:
      return {
        label: "Queued",
        className: "bg-signal-amberBg text-signal-amber",
      };
  }
}

interface CitizenWorkspaceProps {
  accessToken: string;
  userId: string;
  districtCode: string;
  activeTab: "warnings" | "report" | "myReports";
  onChangeTab: (tab: "warnings" | "report" | "myReports") => void;
}

const REPORT_CATEGORIES = [
  "blocked_road",
  "snowfall_hazard",
  "infrastructure_damage",
  "food_shortage",
  "water_shortage",
  "fuel_shortage",
  "medicine_shortage",
  "emergency_assistance",
] as const;

export function CitizenWorkspace({
  accessToken,
  userId,
  districtCode,
  activeTab,
  onChangeTab,
}: CitizenWorkspaceProps) {
  const { t, i18n } = useTranslation();
  const [speakingWarningId, setSpeakingWarningId] = useState<string | null>(null);
  const ttsSupported = isSpeechSynthesisSupported();
  const [settlements, setSettlements] = useState<SettlementItem[]>([]);
  const [warnings, setWarnings] = useState<CitizenWarningItem[]>([]);
  const [warningsCachedAt, setWarningsCachedAt] = useState<string | null>(null);
  const [reports, setReports] = useState<CommunityReportItem[]>([]);
  const [outbox, setOutbox] = useState<OutboxItem[]>([]);
  const [syncing, setSyncing] = useState(false);

  const [category, setCategory] = useState<string>("blocked_road");
  const [settlementCode, setSettlementCode] = useState<string>("LS-KEYLONG");
  const [severity, setSeverity] = useState<string>("high");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [submitMessage, setSubmitMessage] = useState<string | null>(null);
  const [reportMode, setReportMode] = useState<"photo" | "text">("photo");

  const refreshOutbox = useCallback(async () => {
    setOutbox(await listOutboxItems());
  }, []);

  const loadRemoteOrCache = useCallback(async () => {
    try {
      const [sRes, wRes, rRes] = await Promise.all([
        fetchSettlements(districtCode),
        fetchCitizenWarnings(accessToken, districtCode),
        listCommunityReports(accessToken, districtCode, false),
      ]);
      setSettlements(sRes.items);
      setWarnings(wRes.items);
      setWarningsCachedAt(null);
      setReports(rRes);
      await reconcileOutboxAcknowledgements(rRes);
      await refreshOutbox();
      await Promise.all([
        writeOfflineCache(`settlements:${districtCode}`, sRes.items),
        writeOfflineCache(`warnings:${districtCode}`, wRes.items),
        writeOfflineCache(`reports:${districtCode}`, rRes),
      ]);
    } catch {
      const [cs, cw, cr] = await Promise.all([
        readOfflineCache<SettlementItem[]>(`settlements:${districtCode}`),
        readOfflineCache<CitizenWarningItem[]>(`warnings:${districtCode}`),
        readOfflineCache<CommunityReportItem[]>(`reports:${districtCode}`),
      ]);
      if (cs) setSettlements(cs.data);
      if (cw) {
        setWarnings(cw.data);
        setWarningsCachedAt(cw.cachedAt);
      }
      if (cr) setReports(cr.data);
    }
  }, [accessToken, districtCode, refreshOutbox]);

  const runSync = useCallback(
    async (forceRetry = false) => {
      setSyncing(true);
      try {
        const res = await syncOutbox(
          async (payload, key) => {
            try {
              const saved = await submitCommunityReport(accessToken, payload, key);
              return {
                ok: true,
                status: saved.idempotent_replay ? 200 : 201,
                reportId: saved.id,
                idempotentReplay: saved.idempotent_replay,
              };
            } catch (err) {
              if (err instanceof ApiClientError) {
                return { ok: false, status: err.status, errorMessage: err.message };
              }
              throw err;
            }
          },
          { forceRetry }
        );
        await refreshOutbox();
        if (res.submitted > 0) await loadRemoteOrCache();
      } finally {
        setSyncing(false);
      }
    },
    [accessToken, loadRemoteOrCache, refreshOutbox]
  );

  useEffect(() => {
    void (async () => {
      await recoverInterruptedOutboxItems();
      await refreshOutbox();
      await loadRemoteOrCache();
      if (typeof navigator === "undefined" || navigator.onLine) {
        await runSync(false);
      }
    })();

    const onOnline = () => void runSync(true);
    window.addEventListener("online", onOnline);
    const unsubQueue = subscribeOfflineStateChanged(() => void refreshOutbox());
    return () => {
      window.removeEventListener("online", onOnline);
      unsubQueue();
      stopSpeaking();
    };
  }, [loadRemoteOrCache, refreshOutbox, runSync]);

  function toggleReadWarning(warningId: string, textToRead: string) {
    if (speakingWarningId === warningId) {
      stopSpeaking();
      setSpeakingWarningId(null);
      return;
    }
    setSpeakingWarningId(warningId);
    const started = speakText(textToRead, i18n.language, () => {
      setSpeakingWarningId((cur) => (cur === warningId ? null : cur));
    });
    if (!started) setSpeakingWarningId(null);
  }

  function openEmergencyHelp() {
    setCategory("emergency_assistance");
    setSeverity("critical");
    setTitle("Emergency winter assistance needed");
    onChangeTab("report");
  }

  async function handleReportSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setSubmitMessage(null);
    const chosen = settlements.find((s) => s.code === settlementCode);
    try {
      await enqueueOfflineReport({
        district_code: districtCode,
        settlement_code: chosen?.code ?? null,
        category,
        severity,
        title: title.trim(),
        description: description.trim(),
        latitude: chosen?.latitude ?? 32.5708,
        longitude: chosen?.longitude ?? 77.0317,
      });
    } catch (err) {
      setSubmitMessage(
        err instanceof OfflineStorageExhaustedError
          ? err.message
          : "Unable to save report offline on this device."
      );
      return;
    }
    setTitle("");
    setDescription("");
    await refreshOutbox();

    if (typeof navigator === "undefined" || navigator.onLine) {
      const res = await syncOutbox(
        async (payload, key) => {
          try {
            const saved = await submitCommunityReport(accessToken, payload, key);
            return {
              ok: true,
              status: saved.idempotent_replay ? 200 : 201,
              reportId: saved.id,
              idempotentReplay: saved.idempotent_replay,
            };
          } catch (err) {
            if (err instanceof ApiClientError) {
              return { ok: false, status: err.status, errorMessage: err.message };
            }
            throw err;
          }
        },
        { forceRetry: true }
      );
      await refreshOutbox();
      if (res.submitted > 0) {
        await loadRemoteOrCache();
        setSubmitMessage(
          "Server received your report (awaiting control centre acknowledgement under My Reports)."
        );
      } else {
        setSubmitMessage(
          "Saved locally on this phone (NOT yet received by server). It will retry automatically."
        );
      }
    } else {
      setSubmitMessage(
        "LOCAL ONLY — saved on this phone (NOT delivered to control room yet). Auto-syncs when signal returns."
      );
    }
  }

  async function handleValidate(reportId: string, vote: "confirm" | "deny") {
    try {
      const updated = await validateCommunityReport(accessToken, reportId, vote);
      setReports((prev) => prev.map((r) => (r.id === reportId ? updated : r)));
    } catch {
      // Ignore offline/self-vote
    }
  }

  const pendingCount = outbox.filter(
    (item) => item.status === "pending" || item.status === "failed" || item.status === "syncing"
  ).length;
  const criticalWarnings = warnings.filter((w) => w.severity === "critical");

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      {/* Offline Outbox Strip */}
      {outbox.length > 0 && (
        <div className="rounded-2xl border border-sepal-rule bg-white p-4 shadow-instrument">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <CloudOff className="h-5 w-5 text-sepal-ink" />
              <div>
                <p className="text-sm font-semibold text-ink-primary">
                  {t("citizen.queueHeading")} ({pendingCount} waiting)
                </p>
                <p className="text-xs text-ink-secondary">
                  Safe on this phone — syncs automatically with no duplicates.
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <PrimaryButton
                type="button"
                disabled={syncing}
                onClick={() => void runSync(true)}
                className="min-h-[44px] px-4 text-xs"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${syncing ? "animate-spin" : ""}`} />
                {t("citizen.syncNow")}
              </PrimaryButton>
              {outbox.some((i) => i.status === "submitted") && (
                <SecondaryButton
                  type="button"
                  onClick={() => void clearSubmittedOutboxItems().then(refreshOutbox)}
                  className="px-3 text-xs"
                >
                  Clear Sent
                </SecondaryButton>
              )}
            </div>
          </div>

          <div className="mt-3 divide-y divide-canvas-border border-t border-canvas-border">
            {outbox.slice(0, 4).map((item) => {
              const badge = deliveryStageBadge(item.deliveryStage);
              return (
                <div
                  key={item.idempotencyKey}
                  className="flex items-center justify-between gap-2 py-2.5 text-xs"
                >
                  <div className="min-w-0">
                    <span className="block truncate font-medium text-ink-primary">
                      {item.payload.title}
                    </span>
                    {item.lastError && item.status !== "submitted" && (
                      <span className="block truncate text-[11px] text-signal-critical">
                        {item.lastError}
                      </span>
                    )}
                  </div>
                  <span
                    className={`shrink-0 rounded-full px-2.5 py-0.5 font-semibold ${badge.className}`}
                  >
                    {badge.label}
                    {item.retryCount > 0 && item.deliveryStage === "queued"
                      ? ` (#${item.retryCount})`
                      : ""}
                  </span>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {activeTab === "warnings" && (
        <>
          {/* Calm Plain-Language Status Hero */}
          <section className="relative overflow-hidden rounded-3xl border border-canvas-border bg-white p-6 shadow-instrument sm:p-7">
            <TopographicBackdrop className="absolute inset-0 h-full w-full" />
            <div className="relative">
              <div className="flex items-center gap-2 text-xs font-semibold text-sepal-ink">
                <span
                  className={`h-2.5 w-2.5 rounded-full ${
                    criticalWarnings.length > 0 ? "bg-signal-critical" : "bg-signal-verified"
                  }`}
                />
                <span>
                  {criticalWarnings.length > 0
                    ? t("citizen.statusUrgent", { count: criticalWarnings.length })
                    : t("citizen.statusCalm")}
                </span>
              </div>

              <h1 className="mt-2 font-serif text-2xl font-medium tracking-tight text-ink-primary sm:text-3xl">
                {t("citizen.welcomeTitle")}
              </h1>
              <p className="mt-2 max-w-xl text-sm leading-relaxed text-ink-secondary">
                {criticalWarnings.length > 0
                  ? t("citizen.urgentAdvice")
                  : t("citizen.welcomeSubtitle")}
              </p>

              {warningsCachedAt && (
                <p className="mt-3 inline-block rounded-lg bg-signal-amberBg px-3 py-1.5 text-xs font-medium text-signal-amber">
                  Offline copy saved {new Date(warningsCachedAt).toLocaleString()}
                </p>
              )}

              <div className="mt-6 grid gap-3 sm:grid-cols-2">
                <PrimaryButton type="button" onClick={openEmergencyHelp} className="min-h-[52px] w-full">
                  <PhoneCall className="h-4 w-4" />
                  {t("citizen.requestHelp")}
                </PrimaryButton>
                <SecondaryButton
                  type="button"
                  onClick={() => {
                    setReportMode("photo");
                    onChangeTab("report");
                  }}
                  className="min-h-[52px] w-full"
                >
                  <Camera className="h-4 w-4 text-sepal-ink" />
                  {t("visual.snapButton")}
                </SecondaryButton>
              </div>
            </div>
          </section>

          {/* Local Warnings List */}
          <OfflinePackPanel districtCode={districtCode} />

          <section className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument sm:p-6">
            <h2 className="text-base font-semibold text-ink-primary">
              {t("citizen.warningsHeading")}
            </h2>
            {warnings.length === 0 ? (
              <div className="mt-4 flex items-center gap-3 rounded-xl bg-canvas-ground p-4 text-sm text-ink-secondary">
                <CheckCircle2 className="h-5 w-5 shrink-0 text-signal-verified" />
                <span>{t("citizen.noWarnings")}</span>
              </div>
            ) : (
              <div className="mt-4 divide-y divide-canvas-border">
                {warnings.map((w) => (
                  <div key={w.id} className="flex items-start gap-3 py-4 first:pt-1 last:pb-1">
                    <AlertTriangle
                      className={`mt-0.5 h-5 w-5 shrink-0 ${
                        w.severity === "critical" ? "text-signal-critical" : "text-signal-amber"
                      }`}
                    />
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <p className="text-sm font-semibold text-ink-primary">{w.title}</p>
                        {ttsSupported && (
                          <button
                            type="button"
                            onClick={() => toggleReadWarning(w.id, `${w.title}. ${w.guidance}`)}
                            className="btn-press inline-flex min-h-[36px] shrink-0 items-center gap-1 rounded-lg border border-canvas-border bg-canvas-ground px-2.5 text-xs font-semibold text-ink-primary hover:bg-sepal-soft"
                          >
                            {speakingWarningId === w.id ? (
                              <>
                                <VolumeX className="h-3.5 w-3.5 text-signal-critical" />
                                {t("voice.stopReading")}
                              </>
                            ) : (
                              <>
                                <Volume2 className="h-3.5 w-3.5 text-sepal-ink" />
                                {t("voice.listen")}
                              </>
                            )}
                          </button>
                        )}
                      </div>
                      <p className="mt-1 text-sm leading-relaxed text-ink-secondary">{w.guidance}</p>
                      <p className="mt-1.5 text-xs text-ink-muted">
                        Updated {new Date(w.updated_at).toLocaleString()}
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </>
      )}

      {activeTab === "report" && (
        <section className="rounded-3xl border border-canvas-border bg-white p-5 shadow-instrument sm:p-7">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="font-serif text-2xl font-medium text-ink-primary">
                {reportMode === "photo" ? t("visual.title") : t("citizen.reportHeading")}
              </h2>
              <p className="mt-1.5 text-sm text-ink-secondary">
                {reportMode === "photo" ? t("visual.subtitle") : t("citizen.reportOfflineNote")}
              </p>
            </div>
            <div className="inline-flex rounded-xl border border-canvas-border bg-canvas-ground p-1">
              <button
                type="button"
                onClick={() => setReportMode("photo")}
                className={`btn-press inline-flex min-h-[40px] items-center gap-1.5 rounded-lg px-3 text-xs font-semibold ${
                  reportMode === "photo"
                    ? "bg-[#0D0F0E] text-white"
                    : "text-ink-secondary hover:text-ink-primary"
                }`}
              >
                <Camera className="h-3.5 w-3.5" />
                Photo
              </button>
              <button
                type="button"
                onClick={() => setReportMode("text")}
                className={`btn-press inline-flex min-h-[40px] items-center gap-1.5 rounded-lg px-3 text-xs font-semibold ${
                  reportMode === "text"
                    ? "bg-[#0D0F0E] text-white"
                    : "text-ink-secondary hover:text-ink-primary"
                }`}
              >
                <Radio className="h-3.5 w-3.5" />
                Text
              </button>
            </div>
          </div>

          {reportMode === "photo" ? (
            <div className="mt-6">
              <CitizenVisualSnapPanel
                accessToken={accessToken}
                districtCode={districtCode}
                settlements={settlements}
              />
            </div>
          ) : (
            <form onSubmit={handleReportSubmit} className="mt-6 space-y-5">
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label htmlFor="citizen-category" className="block text-sm font-semibold text-ink-primary">
                  {t("citizen.categoryLabel")}
                </label>
                <select
                  id="citizen-category"
                  value={category}
                  onChange={(e) => setCategory(e.target.value)}
                  className="mt-1.5 min-h-[48px] w-full rounded-xl border border-canvas-border bg-white px-3.5 text-sm text-ink-primary"
                >
                  {REPORT_CATEGORIES.map((cat) => (
                    <option key={cat} value={cat}>
                      {t(`categories.${cat}`)}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label htmlFor="citizen-village" className="block text-sm font-semibold text-ink-primary">
                  {t("citizen.villageLabel")}
                </label>
                <select
                  id="citizen-village"
                  value={settlementCode}
                  onChange={(e) => setSettlementCode(e.target.value)}
                  className="mt-1.5 min-h-[48px] w-full rounded-xl border border-canvas-border bg-white px-3.5 text-sm text-ink-primary"
                >
                  {settlements.map((s) => (
                    <option key={s.code} value={s.code}>
                      {s.name} ({s.valley})
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div>
              <span className="block text-sm font-semibold text-ink-primary">
                {t("citizen.severityLabel")}
              </span>
              <div className="mt-1.5 grid grid-cols-4 gap-2">
                {(["low", "medium", "high", "critical"] as const).map((lvl) => (
                  <button
                    key={lvl}
                    type="button"
                    onClick={() => setSeverity(lvl)}
                    className={`btn-press min-h-[46px] rounded-xl border text-xs font-semibold capitalize ${
                      severity === lvl
                        ? "border-[#0D0F0E] bg-[#0D0F0E] text-white"
                        : "border-canvas-border bg-canvas-ground text-ink-primary hover:bg-sepal-soft"
                    }`}
                  >
                    {lvl}
                  </button>
                ))}
              </div>
            </div>

            <div>
              <div className="flex items-center justify-between gap-2">
                <label htmlFor="report-title" className="block text-sm font-semibold text-ink-primary">
                  {t("citizen.titleLabel")}
                </label>
                <VoiceMicButton
                  onTranscript={(spoken) =>
                    setTitle((prev) => (prev.trim() ? `${prev.trim()} ${spoken}` : spoken))
                  }
                />
              </div>
              <input
                id="report-title"
                type="text"
                required
                minLength={4}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="e.g. Snowdrift blocking main road near bridge"
                className="mt-1.5 min-h-[48px] w-full rounded-xl border border-canvas-border bg-white px-3.5 text-sm text-ink-primary"
              />
            </div>

            <div>
              <div className="flex items-center justify-between gap-2">
                <label htmlFor="report-desc" className="block text-sm font-semibold text-ink-primary">
                  {t("citizen.detailsLabel")}
                </label>
                <VoiceMicButton
                  onTranscript={(spoken) =>
                    setDescription((prev) => (prev.trim() ? `${prev.trim()} ${spoken}` : spoken))
                  }
                />
              </div>
              <textarea
                id="report-desc"
                required
                minLength={6}
                rows={3}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Landmark, number of families affected, or urgent medical/fuel need..."
                className="mt-1.5 w-full rounded-xl border border-canvas-border bg-white p-3.5 text-sm text-ink-primary"
              />
            </div>

            {submitMessage && (
              <p
                role="status"
                className="rounded-xl border border-signal-verifiedBorder bg-signal-verifiedBg px-4 py-3 text-sm font-medium text-signal-verified"
              >
                {submitMessage}
              </p>
            )}

            <PrimaryButton type="submit" className="min-h-[52px] w-full">
              <Send className="h-4 w-4" />
              {t("citizen.submitReport")}
            </PrimaryButton>
          </form>
          )}
        </section>
      )}

      {activeTab === "myReports" && (
        <section className="rounded-2xl border border-canvas-border bg-white shadow-instrument">
          <div className="border-b border-canvas-border px-5 py-4">
            <h2 className="text-base font-semibold text-ink-primary">Community & My Reports</h2>
            <p className="mt-0.5 text-xs text-ink-secondary">
              Community reports stay clearly marked until verified by a local field officer.
            </p>
          </div>
          {reports.length === 0 ? (
            <div className="p-6 text-sm text-ink-secondary">
              No community reports submitted yet for this area.
            </div>
          ) : (
            <div className="divide-y divide-canvas-border">
              {reports.map((rep) => (
                <article key={rep.id} className="p-5">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-semibold text-ink-primary">{rep.title}</h3>
                      <p className="mt-0.5 text-xs text-ink-muted">
                        {t(`categories.${rep.category}`)} ·{" "}
                        {new Date(rep.created_at).toLocaleString()}
                      </p>
                    </div>
                    <span
                      className={`rounded-full border px-3 py-1 text-xs font-semibold ${
                        rep.verification_status === "responder_verified"
                          ? "border-signal-verifiedBorder bg-signal-verifiedBg text-signal-verified"
                          : rep.verification_status === "rejected"
                            ? "border-signal-criticalBorder bg-signal-criticalBg text-signal-critical"
                            : "border-signal-amberBorder bg-signal-amberBg text-signal-amber"
                      }`}
                    >
                      {rep.verification_status === "responder_verified"
                        ? "Confirmed by Field Team"
                        : rep.verification_status === "community_corroborated"
                          ? "Confirmed by Neighbors"
                          : rep.verification_status === "rejected"
                            ? "Closed"
                            : t("citizen.unverifiedNotice")}
                    </span>
                  </div>
                  <p className="mt-2 text-sm leading-relaxed text-ink-secondary">{rep.description}</p>
                  {rep.verification_notes && (
                    <p className="mt-2.5 rounded-lg bg-sepal-soft px-3 py-2 text-xs font-medium text-sepal-ink">
                      Field officer note: {rep.verification_notes}
                    </p>
                  )}
                  {rep.reporter_user_id !== userId && (
                    <div className="mt-3 flex items-center gap-2">
                      <SecondaryButton
                        type="button"
                        onClick={() => void handleValidate(rep.id, "confirm")}
                        className="px-3.5 text-xs"
                      >
                        <ThumbsUp className="h-3.5 w-3.5" />
                        Confirm ({rep.confirm_count})
                      </SecondaryButton>
                      <SecondaryButton
                        type="button"
                        onClick={() => void handleValidate(rep.id, "deny")}
                        className="px-3.5 text-xs text-ink-secondary"
                      >
                        <ThumbsDown className="h-3.5 w-3.5" />
                        Dispute ({rep.deny_count})
                      </SecondaryButton>
                    </div>
                  )}
                </article>
              ))}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
