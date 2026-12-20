import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import {
  AlertTriangle,
  Camera,
  CheckCircle2,
  CloudOff,
  CloudSnow,
  Droplets,
  Flame,
  HeartPulse,
  PhoneCall,
  Radio,
  RefreshCw,
  Route,
  Send,
  ThumbsDown,
  ThumbsUp,
  Utensils,
  Volume2,
  VolumeX,
  Wrench,
} from "lucide-react";
import { AreaMessagesPanel } from "@/components/AreaMessagesPanel";
import { CitizenVisualSnapPanel } from "@/components/CitizenVisualSnapPanel";
import { HimalayanMap } from "@/components/HimalayanMap";
import { OfflinePackPanel } from "@/components/OfflinePackPanel";
import { PrimaryButton, SecondaryButton, TopographicBackdrop } from "@/components/ui/Primitives";
import { VoiceMicButton } from "@/components/ui/VoiceMicButton";
import { isSpeechSynthesisSupported, speakText, stopSpeaking } from "@/lib/voice";
import {
  ApiClientError,
  fetchCitizenWarnings,
  fetchDistrictWeather,
  fetchNetworkGeoJson,
  fetchPasses,
  fetchSettlements,
  listCommunityReports,
  submitCommunityReport,
  validateCommunityReport,
  type CitizenWarningItem,
  type CommunityReportItem,
  type DistrictNetworkGeoJson,
  type MountainPassItem,
  type SettlementItem,
  type WeatherLatestItem,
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
        label: "Seen by Team",
        className: "bg-signal-verifiedBg text-signal-verified",
      };
    case "server_received":
      return {
        label: "Sent",
        className: "bg-sepal-soft text-sepal-ink",
      };
    case "synchronising":
      return {
        label: "Sending...",
        className: "bg-sky-50 text-sky-900",
      };
    case "permanent_failure":
      return {
        label: "Could Not Send",
        className: "bg-signal-criticalBg text-signal-critical",
      };
    case "conflict":
      return {
        label: "Needs Retry",
        className: "bg-signal-criticalBg text-signal-critical",
      };
    case "local_only":
      return {
        label: "Saved on Phone",
        className: "bg-signal-amberBg text-signal-amber",
      };
    default:
      return {
        label: "Waiting for Signal",
        className: "bg-signal-amberBg text-signal-amber",
      };
  }
}

interface CitizenWorkspaceProps {
  accessToken: string;
  userId: string;
  districtCode: string;
  activeTab: "warnings" | "report" | "myReports";
  liveTick?: number;
  onChangeTab: (tab: "warnings" | "report" | "myReports") => void;
}

const REPORT_CATEGORY_TILES = [
  { id: "blocked_road", icon: Route },
  { id: "snowfall_hazard", icon: CloudSnow },
  { id: "food_shortage", icon: Utensils },
  { id: "water_shortage", icon: Droplets },
  { id: "fuel_shortage", icon: Flame },
  { id: "medicine_shortage", icon: HeartPulse },
  { id: "infrastructure_damage", icon: Wrench },
  { id: "emergency_assistance", icon: PhoneCall },
] as const;

function passStatusStyle(
  status: string,
  t: (key: string) => string
): { label: string; badge: string } {
  if (status === "open") {
    return { label: t("citizen.roadOpen"), badge: "border-emerald-300 bg-emerald-50 text-emerald-900" };
  }
  if (status === "closed") {
    return { label: t("citizen.roadClosed"), badge: "border-red-300 bg-red-50 text-red-900" };
  }
  if (status === "restricted") {
    return { label: t("citizen.roadCaution"), badge: "border-amber-300 bg-amber-50 text-amber-950" };
  }
  return { label: t("citizen.roadChecking"), badge: "border-canvas-border bg-canvas-ground text-ink-secondary" };
}

export function CitizenWorkspace({
  accessToken,
  userId,
  districtCode,
  activeTab,
  liveTick = 0,
  onChangeTab,
}: CitizenWorkspaceProps) {
  const { t, i18n } = useTranslation();
  const [speakingWarningId, setSpeakingWarningId] = useState<string | null>(null);
  const ttsSupported = isSpeechSynthesisSupported();
  const [settlements, setSettlements] = useState<SettlementItem[]>([]);
  const [passes, setPasses] = useState<MountainPassItem[]>([]);
  const [geojson, setGeojson] = useState<DistrictNetworkGeoJson | null>(null);
  const [weather, setWeather] = useState<WeatherLatestItem[]>([]);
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
      const [sRes, pRes, wRes, rRes, gjRes, wxRes] = await Promise.all([
        fetchSettlements(districtCode),
        fetchPasses(districtCode),
        fetchCitizenWarnings(accessToken, districtCode),
        listCommunityReports(accessToken, districtCode, false),
        fetchNetworkGeoJson(districtCode).catch(() => null),
        fetchDistrictWeather(districtCode)
          .then((r) => r.items)
          .catch(() => []),
      ]);
      setSettlements(sRes.items);
      setPasses(pRes.items);
      setWarnings(wRes.items);
      setWarningsCachedAt(null);
      setReports(rRes);
      if (gjRes) setGeojson(gjRes);
      setWeather(wxRes);
      await reconcileOutboxAcknowledgements(rRes);
      await refreshOutbox();
      await Promise.all([
        writeOfflineCache(`settlements:${districtCode}`, sRes.items),
        writeOfflineCache(`passes:${districtCode}`, pRes.items),
        writeOfflineCache(`warnings:${districtCode}`, wRes.items),
        writeOfflineCache(`reports:${districtCode}`, rRes),
        ...(gjRes ? [writeOfflineCache(`geojson:${districtCode}`, gjRes)] : []),
        writeOfflineCache(`weather:${districtCode}`, wxRes),
      ]);
    } catch {
      const [cs, cp, cw, cr, cgj, cwx] = await Promise.all([
        readOfflineCache<SettlementItem[]>(`settlements:${districtCode}`),
        readOfflineCache<MountainPassItem[]>(`passes:${districtCode}`),
        readOfflineCache<CitizenWarningItem[]>(`warnings:${districtCode}`),
        readOfflineCache<CommunityReportItem[]>(`reports:${districtCode}`),
        readOfflineCache<DistrictNetworkGeoJson>(`geojson:${districtCode}`),
        readOfflineCache<WeatherLatestItem[]>(`weather:${districtCode}`),
      ]);
      if (cs) setSettlements(cs.data);
      if (cp) setPasses(cp.data);
      if (cw) {
        setWarnings(cw.data);
        setWarningsCachedAt(cw.cachedAt);
      }
      if (cr) setReports(cr.data);
      if (cgj) setGeojson(cgj.data);
      if (cwx) setWeather(cwx.data);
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

  // Real-time refresh whenever a live district update arrives
  useEffect(() => {
    if (liveTick > 0) {
      void loadRemoteOrCache();
    }
  }, [liveTick, loadRemoteOrCache]);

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
          "Your report has been sent. You can check updates under My Reports."
        );
      } else {
        setSubmitMessage(
          "Saved safely on your phone (not sent yet). It will be sent automatically once network returns."
        );
      }
    } else {
      setSubmitMessage(
        "Saved on your phone only (no internet right now). It will be sent automatically once signal returns."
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
                  Saved safely on your phone — will send automatically when network returns.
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

          {/* 1-Tap Emergency Helplines (Always Accessible Even Without Internet) */}
          <section className="rounded-2xl border border-canvas-border bg-white p-4 shadow-instrument sm:p-5">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-ink-primary">
                {t("citizen.helplinesTitle")}
              </h2>
              <span className="text-[11px] font-medium text-ink-muted">
                {t("citizen.tapToCall")}
              </span>
            </div>
            <div className="mt-3 grid grid-cols-3 gap-2">
              {[
                { num: "112", label: t("citizen.helplineEmergency") },
                { num: "1077", label: t("citizen.helplineDistrict") },
                { num: "108", label: t("citizen.helplineAmbulance") },
              ].map((h) => (
                <a
                  key={h.num}
                  href={`tel:${h.num}`}
                  className="btn-press flex min-h-[58px] flex-col items-center justify-center rounded-xl border border-canvas-border bg-canvas-ground px-2 py-2 text-center hover:border-[#0D0F0E] hover:bg-sepal-soft/50"
                >
                  <span className="font-mono text-base font-bold text-ink-primary">{h.num}</span>
                  <span className="text-[11px] font-medium text-ink-secondary">{h.label}</span>
                </a>
              ))}
            </div>
          </section>

          {/* Live Mountain Road & Pass Status for Locals */}
          {passes.length > 0 && (
            <section className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument sm:p-6">
              <div className="flex items-center justify-between gap-2">
                <h2 className="flex items-center gap-2 text-base font-semibold text-ink-primary">
                  <Route className="h-4 w-4 text-sepal-ink" />
                  {t("citizen.liveRoadsTitle")}
                </h2>
                <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-emerald-800">
                  <span className="h-2 w-2 animate-pulse rounded-full bg-emerald-600" />
                  {t("app.live")}
                </span>
              </div>
              <div className="mt-3 grid gap-2 sm:grid-cols-2">
                {passes.map((mp) => {
                  const st = passStatusStyle(mp.operational_status, t);
                  return (
                    <div
                      key={mp.code}
                      className="flex items-center justify-between gap-2 rounded-xl border border-canvas-border bg-canvas-ground px-3.5 py-2.5"
                    >
                      <div className="min-w-0">
                        <p className="truncate text-sm font-semibold text-ink-primary">{mp.name}</p>
                        <p className="text-[11px] text-ink-muted">{mp.highway_ref}</p>
                      </div>
                      <span
                        className={`shrink-0 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${st.badge}`}
                      >
                        {st.label}
                      </span>
                    </div>
                  );
                })}
              </div>
            </section>
          )}

          {/* Live Interactive Road, Weather & Village Map for Villagers */}
          {geojson && (
            <HimalayanMap
              geojson={geojson}
              isolation={[]}
              weather={weather}
              reports={reports}
              liveTick={liveTick}
              heightClass="h-[300px] sm:h-[360px]"
            />
          )}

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
                        {t("citizen.updated")} {new Date(w.updated_at).toLocaleString()}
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
                {t("citizen.photoMode")}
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
                {t("citizen.textMode")}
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
            <div>
              <span className="block text-sm font-semibold text-ink-primary">
                1. {t("citizen.categoryLabel")}
              </span>
              <div
                role="radiogroup"
                aria-label={t("citizen.categoryLabel")}
                className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4"
              >
                {REPORT_CATEGORY_TILES.map(({ id, icon: TileIcon }) => {
                  const active = category === id;
                  return (
                    <button
                      key={id}
                      type="button"
                      role="radio"
                      aria-checked={active}
                      onClick={() => setCategory(id)}
                      className={`btn-press flex min-h-[68px] flex-col items-center justify-center gap-1.5 rounded-2xl border p-2.5 text-center text-xs font-semibold transition-colors ${
                        active
                          ? "border-[#0D0F0E] bg-[#0D0F0E] text-white"
                          : "border-canvas-border bg-canvas-ground text-ink-primary hover:bg-sepal-soft"
                      }`}
                    >
                      <TileIcon className="h-4 w-4 shrink-0" />
                      <span className="leading-tight">{t(`categories.${id}`)}</span>
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label htmlFor="citizen-village" className="block text-sm font-semibold text-ink-primary">
                  2. {t("citizen.villageLabel")}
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

              <div>
                <span className="block text-sm font-semibold text-ink-primary">
                  3. {t("citizen.severityLabel")}
                </span>
                <div className="mt-1.5 grid grid-cols-4 gap-1.5">
                  {(
                    [
                      { id: "low", label: "Low" },
                      { id: "medium", label: "Medium" },
                      { id: "high", label: "Urgent" },
                      { id: "critical", label: "SOS" },
                    ] as const
                  ).map((lvl) => (
                    <button
                      key={lvl.id}
                      type="button"
                      onClick={() => setSeverity(lvl.id)}
                      className={`btn-press min-h-[48px] rounded-xl border text-xs font-semibold ${
                        severity === lvl.id
                          ? "border-[#0D0F0E] bg-[#0D0F0E] text-white"
                          : "border-canvas-border bg-canvas-ground text-ink-primary hover:bg-sepal-soft"
                      }`}
                    >
                      {lvl.label}
                    </button>
                  ))}
                </div>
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
            <h2 className="text-base font-semibold text-ink-primary">
              {t("citizen.myReportsTitle")}
            </h2>
            <p className="mt-0.5 text-xs text-ink-secondary">{t("citizen.myReportsSub")}</p>
          </div>
          {reports.length === 0 ? (
            <div className="p-6 text-sm text-ink-secondary">{t("citizen.noReports")}</div>
          ) : (
            <div className="divide-y divide-canvas-border">
              {reports.map((rep) => {
                const villageName = settlements.find((s) => s.code === rep.settlement_code)?.name;
                return (
                <article key={rep.id} className="p-5">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-semibold text-ink-primary">{rep.title}</h3>
                      <p className="mt-0.5 text-xs text-ink-muted">
                        {villageName ? `${villageName} · ` : ""}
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
                  {/* Simple 3-Step Visual Progress Tracker */}
                  <div className="mt-3 flex flex-wrap items-center gap-2 text-[11px] font-semibold">
                    <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-emerald-800">
                      {t("citizen.stepSent")}
                    </span>
                    <span className="text-ink-muted">→</span>
                    <span
                      className={`rounded-full px-2 py-0.5 ${
                        rep.verification_status === "unverified"
                          ? "bg-amber-50 text-amber-900"
                          : "bg-emerald-50 text-emerald-800"
                      }`}
                    >
                      {t("citizen.stepChecking")}
                    </span>
                    <span className="text-ink-muted">→</span>
                    <span
                      className={`rounded-full px-2 py-0.5 ${
                        rep.verification_status === "responder_verified"
                          ? "bg-emerald-50 text-emerald-800"
                          : rep.verification_status === "rejected"
                            ? "bg-red-50 text-red-800"
                            : "bg-canvas-ground text-ink-muted"
                      }`}
                    >
                      {rep.verification_status === "rejected"
                        ? t("citizen.stepClosed")
                        : t("citizen.stepConfirmed")}
                    </span>
                  </div>
                  {rep.verification_notes && (
                    <p className="mt-2.5 rounded-lg bg-sepal-soft px-3 py-2 text-xs font-medium text-sepal-ink">
                      Field officer note:{" "}
                      {rep.verification_notes
                        .replace("Verified by commander in Command Centre.", "Confirmed by District Control Room.")
                        .replace("Verified by field_responder in Command Centre.", "Confirmed by local Field Officer.")}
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
                        {t("citizen.confirmVote")} ({rep.confirm_count})
                      </SecondaryButton>
                      <SecondaryButton
                        type="button"
                        onClick={() => void handleValidate(rep.id, "deny")}
                        className="px-3.5 text-xs text-ink-secondary"
                      >
                        <ThumbsDown className="h-3.5 w-3.5" />
                        {t("citizen.denyVote")} ({rep.deny_count})
                      </SecondaryButton>
                    </div>
                  )}
                </article>
                );
              })}
            </div>
          )}
        </section>
      )}

      {activeTab === "myReports" && (
        <AreaMessagesPanel
          accessToken={accessToken}
          districtCode={districtCode}
          currentUserId={userId}
          mode="citizen"
          villages={settlements.map((s) => ({ code: s.code, name: s.name }))}
          liveTick={liveTick}
        />
      )}
    </div>
  );
}
