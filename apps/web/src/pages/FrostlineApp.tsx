import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import {
  AlertTriangle,
  Bot,
  Camera,
  CheckCircle2,
  ClipboardList,
  CloudSnow,
  Compass,
  LogOut,
  Map as MapIcon,
  MessageCircle,
  Mountain,
  Package,
  Radio,
  ShieldCheck,
} from "lucide-react";
import { AgentAssistantPanel } from "@/components/AgentAssistantPanel";
import { CitizenWorkspace } from "@/components/CitizenWorkspace";
import { CommanderOverview } from "@/components/CommanderOverview";
import { DigitalTwinWorkspace } from "@/components/DigitalTwinWorkspace";
import { HimalayanMap } from "@/components/HimalayanMap";
import { LanguageSwitcher } from "@/components/LanguageSwitcher";
import { OfflineIndicator } from "@/components/OfflineIndicator";
import { OperationsAndResourcesWorkspace } from "@/components/OperationsAndResourcesWorkspace";
import { ProvenanceBadge } from "@/components/ProvenanceBadge";
import { ResponderWorkspace } from "@/components/ResponderWorkspace";
import { VisualIntelligenceWorkspace } from "@/components/VisualIntelligenceWorkspace";
import { PrimaryButton, SkeletonBlock, TopographicBackdrop } from "@/components/ui/Primitives";
import {
  createOperationalEventStream,
  type OperationalStreamStatus,
} from "@/lib/operationalStream";
import { useAuth } from "@/contexts/AuthContext";
import {
  ApiClientError,
  fetchDistrictPriorities,
  fetchDistrictShortages,
  fetchDistrictWeather,
  fetchHealth,
  fetchIsolationRankings,
  fetchNetworkGeoJson,
  fetchPasses,
  fetchReadiness,
  fetchStagingPlan,
  listActions,
  listAlerts,
  listCommunityReports,
  listScenarios,
  verifyAuditLedger,
  type AuditVerificationResponse,
  type CommunityReportItem,
  type DistrictNetworkGeoJson,
  type IsolationItem,
  type MountainPassItem,
  type OperationalActionItem,
  type OperationalAlertItem,
  type PriorityItem,
  type SettlementSurvivalItem,
  type SimulationRunItem,
  type StagingPlanResponse,
  type WeatherLatestItem,
} from "@/lib/api";

type CitizenTab = "warnings" | "report" | "myReports" | "helpChat";
type ResponderTab = "field" | "visual" | "map" | "assistant";
type CommandTab = "map" | "visual" | "operations" | "resources" | "digitalTwin" | "assistant";

export function FrostlineApp() {
  const { t } = useTranslation();
  const { session, signIn, register, signOut } = useAuth();

  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [authError, setAuthError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const [citizenTab, setCitizenTab] = useState<CitizenTab>("warnings");
  const [responderTab, setResponderTab] = useState<ResponderTab>("field");
  const [commandTab, setCommandTab] = useState<CommandTab>("map");

  const [geojson, setGeojson] = useState<DistrictNetworkGeoJson | null>(null);
  const [passes, setPasses] = useState<MountainPassItem[]>([]);
  const [weather, setWeather] = useState<WeatherLatestItem[]>([]);
  const [isolation, setIsolation] = useState<IsolationItem[]>([]);
  const [priorities, setPriorities] = useState<PriorityItem[]>([]);
  const [shortages, setShortages] = useState<SettlementSurvivalItem[]>([]);
  const [stagingPlan, setStagingPlan] = useState<StagingPlanResponse | null>(null);
  const [alerts, setAlerts] = useState<OperationalAlertItem[]>([]);
  const [actions, setActions] = useState<OperationalActionItem[]>([]);
  const [reports, setReports] = useState<CommunityReportItem[]>([]);
  const [scenarios, setScenarios] = useState<SimulationRunItem[]>([]);
  const [auditResult, setAuditResult] = useState<AuditVerificationResponse | null>(null);
  const [streamStatus, setStreamStatus] = useState<OperationalStreamStatus>("stopped");
  const [lastStreamSeq, setLastStreamSeq] = useState<number>(0);
  const streamRefreshTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const healthQuery = useQuery({ queryKey: ["system", "health"], queryFn: fetchHealth, retry: 1 });
  const readyQuery = useQuery({ queryKey: ["system", "ready"], queryFn: fetchReadiness, retry: 1 });

  const districtCode = session?.user.district_code ?? "IN-HP-LS";
  const role = session?.user.role;
  const isCitizen = role === "citizen";
  const isResponder = role === "field_responder";

  const refreshCommandData = useCallback(async () => {
    if (!session || session.user.role === "citizen") return;
    const token = session.accessToken;
    const [gj, ps, wx, iso, pr, sh, st, al, ac, rp, sc] = await Promise.all([
      fetchNetworkGeoJson(districtCode).catch(() => null),
      fetchPasses(districtCode).then((r) => r.items).catch(() => []),
      fetchDistrictWeather(districtCode).then((r) => r.items).catch(() => []),
      fetchIsolationRankings(districtCode).then((r) => r.items).catch(() => []),
      fetchDistrictPriorities(districtCode).then((r) => r.items).catch(() => []),
      fetchDistrictShortages(districtCode).catch(() => []),
      fetchStagingPlan(token, districtCode, 14).catch(() => null),
      listAlerts(token, districtCode).catch(() => []),
      listActions(token, districtCode).catch(() => []),
      listCommunityReports(token, districtCode).catch(() => []),
      listScenarios(token, districtCode).catch(() => []),
    ]);
    setGeojson(gj);
    setPasses(ps);
    setWeather(wx);
    setIsolation(iso);
    setPriorities(pr);
    setShortages(sh);
    setStagingPlan(st);
    setAlerts(al);
    setActions(ac);
    setReports(rp);
    setScenarios(sc);
  }, [session, districtCode]);

  useEffect(() => {
    void refreshCommandData();
  }, [refreshCommandData]);

  // District-scoped operational SSE stream for Responders, Commanders & Admins
  useEffect(() => {
    if (!session || session.user.role === "citizen") {
      setStreamStatus("stopped");
      return;
    }
    const controller = createOperationalEventStream({
      districtCode,
      accessToken: session.accessToken,
      onStatusChange: setStreamStatus,
      onEvent: (evt) => {
        setLastStreamSeq((prev) => Math.max(prev, evt.sequence_no));
        if (streamRefreshTimerRef.current) {
          clearTimeout(streamRefreshTimerRef.current);
        }
        streamRefreshTimerRef.current = setTimeout(() => {
          void refreshCommandData();
        }, 400);
      },
    });
    return () => {
      controller.stop();
      if (streamRefreshTimerRef.current) {
        clearTimeout(streamRefreshTimerRef.current);
        streamRefreshTimerRef.current = null;
      }
    };
  }, [session, districtCode, refreshCommandData]);

  async function handleAuthSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setAuthError(null);
    setSubmitting(true);
    try {
      if (mode === "login") {
        await signIn(email, password);
      } else {
        await register({
          email,
          full_name: fullName,
          password,
          district_code: "IN-HP-LS",
        });
      }
      setPassword("");
    } catch (err) {
      setAuthError(
        err instanceof ApiClientError ? `${err.message} (${err.code})` : "Unable to reach API."
      );
    } finally {
      setSubmitting(false);
    }
  }

  async function handleAuditVerify() {
    if (!session) return;
    try {
      setAuditResult(await verifyAuditLedger(session.accessToken));
    } catch {
      // ignore
    }
  }

  const district = healthQuery.data?.operational_district;

  return (
    <div className="min-h-screen w-full overflow-x-hidden bg-canvas-ground pb-20 text-ink-primary md:pb-10">
      {/* Header Bar — Restrained Alpine Field Intelligence Chrome */}
      <header className="sticky top-0 z-30 border-b border-canvas-border bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-2 px-3 py-2.5 sm:px-6 sm:py-3">
          <div className="flex min-w-0 items-center gap-2.5">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-sepal text-white sm:h-10 sm:w-10">
              <Mountain className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span className="truncate text-sm font-bold tracking-tight text-ink-primary sm:text-base">
                  {t("app.name")}
                </span>
                <span className="hidden rounded-full bg-sepal-soft px-2.5 py-0.5 text-[11px] font-semibold text-sepal-ink md:inline">
                  {district ? `${district.name}, ${district.region}` : t("app.region")}
                </span>
              </div>
              <p
                className={`truncate text-[11px] text-ink-secondary sm:text-xs ${
                  session ? "hidden sm:block" : ""
                }`}
              >
                {t("app.tagline")}
              </p>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
            {session && !isCitizen && streamStatus !== "stopped" && (
              <span
                role="status"
                aria-live="polite"
                title={
                  lastStreamSeq > 0
                    ? `Operational event stream (${streamStatus}) — cursor #${lastStreamSeq}`
                    : `Operational event stream (${streamStatus})`
                }
                className={`hidden items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium lg:inline-flex ${
                  streamStatus === "live"
                    ? "border-sepal-border bg-sepal-soft/60 text-sepal-ink"
                    : "border-amber-300 bg-amber-50 text-amber-950"
                }`}
              >
                <span
                  className={`h-2 w-2 rounded-full ${
                    streamStatus === "live" ? "bg-emerald-600" : "bg-amber-500"
                  }`}
                />
                <span>
                  {streamStatus === "live"
                    ? "Live Ops"
                    : streamStatus === "offline"
                      ? "Ops Offline"
                      : "Syncing Ops"}
                </span>
                {lastStreamSeq > 0 && (
                  <span className="font-mono text-[10px] tabular-nums opacity-75">
                    #{lastStreamSeq}
                  </span>
                )}
              </span>
            )}
            <OfflineIndicator />
            <LanguageSwitcher />
            {session && (
              <button
                type="button"
                onClick={() => void signOut()}
                className="btn-press inline-flex min-h-[40px] items-center gap-1.5 rounded-full border border-canvas-border bg-white px-3 text-xs font-semibold text-ink-primary hover:bg-canvas-subtle sm:min-h-[44px]"
              >
                <LogOut className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">{t("app.signOut")}</span>
              </button>
            )}
          </div>
        </div>

        {/* Desktop Role-Adaptive Navigation Rail */}
        {session && (
          <nav
            aria-label="Primary navigation"
            className="hidden border-t border-canvas-border bg-canvas-rail/60 md:block"
          >
            <div className="mx-auto flex max-w-6xl items-center justify-between gap-2 px-4 py-1.5 sm:px-6">
              <div className="flex items-center gap-0.5 lg:gap-1">
                {isCitizen ? (
                  (
                    [
                      { id: "warnings", label: t("nav.warnings"), icon: AlertTriangle },
                      { id: "report", label: t("nav.report"), icon: Radio },
                      { id: "myReports", label: t("nav.myReports"), icon: ClipboardList },
                      { id: "helpChat", label: t("nav.helpChat"), icon: MessageCircle },
                    ] as const
                  ).map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => setCitizenTab(item.id)}
                      className={`btn-press inline-flex min-h-[40px] items-center gap-1.5 rounded-xl px-4 text-xs font-semibold ${
                        citizenTab === item.id
                          ? "bg-white text-ink-primary shadow-sm ring-1 ring-canvas-border"
                          : "text-ink-secondary hover:text-ink-primary"
                      }`}
                    >
                      <item.icon className="h-4 w-4 text-sepal-ink" />
                      {item.label}
                    </button>
                  ))
                ) : isResponder ? (
                  (
                    [
                      { id: "field", label: "Field Console", icon: Compass },
                      { id: "visual", label: t("nav.visualIntel"), icon: Camera },
                      { id: "map", label: t("nav.commandMap"), icon: MapIcon },
                      { id: "assistant", label: t("nav.assistant"), icon: Bot },
                    ] as const
                  ).map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => setResponderTab(item.id)}
                      className={`btn-press inline-flex min-h-[40px] items-center gap-1.5 rounded-xl px-4 text-xs font-semibold ${
                        responderTab === item.id
                          ? "bg-white text-ink-primary shadow-sm ring-1 ring-canvas-border"
                          : "text-ink-secondary hover:text-ink-primary"
                      }`}
                    >
                      <item.icon className="h-4 w-4 text-sepal-ink" />
                      {item.label}
                    </button>
                  ))
                ) : (
                  (
                    [
                      { id: "map", label: t("nav.commandMap"), icon: MapIcon },
                      { id: "visual", label: t("nav.visualIntel"), icon: Camera },
                      { id: "operations", label: t("nav.operations"), icon: Radio },
                      { id: "resources", label: t("nav.resources"), icon: Package },
                      { id: "digitalTwin", label: t("nav.digitalTwin"), icon: CloudSnow },
                      { id: "assistant", label: t("nav.assistant"), icon: Bot },
                    ] as const
                  ).map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => setCommandTab(item.id)}
                      className={`btn-press inline-flex min-h-[40px] shrink-0 items-center gap-1.5 whitespace-nowrap rounded-xl px-2.5 text-xs font-semibold lg:px-3.5 ${
                        commandTab === item.id
                          ? "bg-white text-ink-primary shadow-sm ring-1 ring-canvas-border"
                          : "text-ink-secondary hover:text-ink-primary"
                      }`}
                    >
                      <item.icon className="h-4 w-4 text-sepal-ink" />
                      {item.label}
                    </button>
                  ))
                )}
              </div>

              <div className="flex shrink-0 items-center gap-2 text-xs text-ink-secondary">
                <span className="hidden whitespace-nowrap font-medium text-ink-primary lg:inline">
                  {session.user.full_name}
                </span>
                <span className="hidden whitespace-nowrap rounded-full bg-sepal-soft px-2.5 py-0.5 font-mono text-[11px] font-semibold text-sepal-ink lg:inline-flex">
                  {session.user.role}
                </span>
                {(session.user.role === "commander" || session.user.role === "admin") && (
                  <button
                    type="button"
                    onClick={() => void handleAuditVerify()}
                    className="btn-press inline-flex min-h-[36px] shrink-0 items-center gap-1 whitespace-nowrap rounded-full border border-canvas-border bg-white px-3 text-[11px] font-semibold text-ink-primary hover:bg-sepal-soft"
                  >
                    <ShieldCheck className="h-3.5 w-3.5 text-signal-verified" />
                    {auditResult
                      ? auditResult.valid
                        ? `Audit Verified (${auditResult.records})`
                        : "Audit Tamper Alert"
                      : "Verify Audit"}
                  </button>
                )}
              </div>
            </div>
          </nav>
        )}
      </header>

      <main className="mx-auto max-w-6xl px-4 py-6 sm:px-6 sm:py-8">
        {!session ? (
          /* Editorial Asymmetric Landing — Flat Structural Rules, ZERO Nested Cards */
          <div className="grid grid-cols-1 items-start gap-8 lg:grid-cols-12 lg:gap-10">
            <section className="relative min-w-0 lg:col-span-7">
              <div className="relative overflow-hidden rounded-3xl border border-canvas-border bg-white p-6 shadow-instrument sm:p-9">
                <TopographicBackdrop className="absolute inset-0 h-full w-full" />
                <div className="relative">
                  <div className="inline-flex items-center gap-2 rounded-full bg-sepal-soft px-3.5 py-1.5 text-xs font-semibold text-sepal-ink">
                    <span>
                      {district ? `${district.name}, ${district.region}` : t("app.region")}
                    </span>
                    <span className="font-mono text-[11px] text-sepal-ink/80">2,740–6,517 m</span>
                  </div>

                  <h1 className="mt-5 font-serif text-3xl font-medium leading-[1.12] tracking-tight text-ink-primary sm:text-[42px]">
                    Alpine field intelligence for Himalayan winter resilience.
                  </h1>

                  <p className="mt-4 max-w-[62ch] text-sm leading-relaxed text-ink-secondary sm:text-base">
                    Know which mountain passes are open, track village food and heating fuel
                    runways, and report blocked roads or emergencies even without cellular signal.
                  </p>

                  {/* Structural Hairline Instrument Strip (NOT nested cards) */}
                  <dl className="mt-8 grid grid-cols-1 gap-5 border-t border-canvas-border pt-6 sm:grid-cols-3">
                    <div>
                      <dt className="text-xs font-medium text-ink-muted">Operational Region</dt>
                      <dd className="mt-1 text-sm font-semibold text-ink-primary">
                        {district ? `${district.name}, ${district.region}` : "Lahaul-Spiti"}
                      </dd>
                      <p className="mt-0.5 text-xs text-ink-secondary">
                        HQ {district?.headquarters ?? "Keylong"}
                      </p>
                    </div>

                    <div>
                      <dt className="text-xs font-medium text-ink-muted">Spatial Engine</dt>
                      <dd className="mt-1 text-sm font-semibold text-ink-primary">
                        {readyQuery.isLoading ? (
                          <SkeletonBlock className="h-5 w-28" />
                        ) : readyQuery.data?.status === "ready" ? (
                          <span className="inline-flex items-center gap-1.5">
                            <CheckCircle2 className="h-4 w-4 text-signal-verified" />
                            Connected & Ready
                          </span>
                        ) : (
                          "Offline-Ready PWA"
                        )}
                      </dd>
                      <p className="mt-0.5 text-xs text-ink-secondary">
                        Android-first offline sync
                      </p>
                    </div>

                    <div>
                      <dt className="text-xs font-medium text-ink-muted">Data Transparency</dt>
                      <dd className="mt-1.5 flex flex-wrap gap-1.5">
                        <ProvenanceBadge provenance="live" />
                        <ProvenanceBadge provenance="verified" />
                        <ProvenanceBadge provenance="estimated" />
                        <ProvenanceBadge provenance="synthetic" />
                      </dd>
                    </div>
                  </dl>
                </div>
              </div>
            </section>

            <section className="min-w-0 lg:col-span-5">
              <div className="rounded-3xl border border-canvas-border bg-white p-6 shadow-instrument sm:p-8">
                <div className="flex items-center justify-between border-b border-canvas-border pb-4">
                  <div>
                    <h2 className="text-lg font-semibold text-ink-primary">
                      {mode === "login" ? t("app.signIn") : t("app.register")}
                    </h2>
                    <p className="mt-0.5 text-xs text-ink-secondary">
                      Citizens, field responders & district commanders
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setAuthError(null);
                      setMode(mode === "login" ? "register" : "login");
                    }}
                    className="btn-press min-h-[44px] rounded-xl px-3 text-xs font-semibold text-sepal-ink hover:bg-sepal-soft"
                  >
                    {mode === "login" ? t("app.register") : t("app.signIn")}
                  </button>
                </div>

                <form onSubmit={handleAuthSubmit} className="mt-5 space-y-4">
                  {mode === "register" && (
                    <div>
                      <label
                        htmlFor="fullName"
                        className="block text-xs font-semibold text-ink-secondary"
                      >
                        Full Name
                      </label>
                      <input
                        id="fullName"
                        type="text"
                        required
                        minLength={2}
                        value={fullName}
                        onChange={(e) => setFullName(e.target.value)}
                        className="mt-1.5 min-h-[46px] w-full rounded-xl border border-canvas-border bg-white px-3.5 text-sm text-ink-primary"
                      />
                    </div>
                  )}

                  <div>
                    <label htmlFor="email" className="block text-xs font-semibold text-ink-secondary">
                      Email Address
                    </label>
                    <input
                      id="email"
                      type="email"
                      required
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      className="mt-1.5 min-h-[46px] w-full rounded-xl border border-canvas-border bg-white px-3.5 text-sm text-ink-primary"
                    />
                  </div>

                  <div>
                    <label
                      htmlFor="password"
                      className="block text-xs font-semibold text-ink-secondary"
                    >
                      Password
                    </label>
                    <input
                      id="password"
                      type="password"
                      required
                      minLength={mode === "register" ? 10 : 1}
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      className="mt-1.5 min-h-[46px] w-full rounded-xl border border-canvas-border bg-white px-3.5 text-sm text-ink-primary"
                    />
                  </div>

                  {authError && (
                    <p
                      role="alert"
                      className="rounded-xl border border-signal-criticalBorder bg-signal-criticalBg px-3.5 py-2.5 text-xs font-medium text-signal-critical"
                    >
                      {authError}
                    </p>
                  )}

                  <PrimaryButton type="submit" disabled={submitting} className="min-h-[50px] w-full">
                    {submitting
                      ? "Please wait..."
                      : mode === "login"
                        ? t("app.signIn")
                        : t("app.register")}
                  </PrimaryButton>
                </form>
              </div>
            </section>
          </div>
        ) : isCitizen ? (
          citizenTab === "helpChat" ? (
            <AgentAssistantPanel
              accessToken={session.accessToken}
              districtCode={districtCode}
              mode="citizen"
            />
          ) : (
            <CitizenWorkspace
              accessToken={session.accessToken}
              userId={session.user.id}
              districtCode={districtCode}
              activeTab={citizenTab}
              onChangeTab={setCitizenTab}
            />
          )
        ) : isResponder ? (
          responderTab === "field" ? (
            <ResponderWorkspace
              accessToken={session.accessToken}
              districtCode={districtCode}
              passes={passes}
              isolation={isolation}
              actions={actions}
              reports={reports}
              onRefreshAll={refreshCommandData}
            />
          ) : responderTab === "visual" ? (
            <VisualIntelligenceWorkspace
              accessToken={session.accessToken}
              districtCode={districtCode}
              role={session.user.role}
              onOperationalDataChanged={refreshCommandData}
            />
          ) : responderTab === "map" ? (
            <HimalayanMap geojson={geojson} isolation={isolation} reports={reports} />
          ) : (
            <AgentAssistantPanel accessToken={session.accessToken} districtCode={districtCode} />
          )
        ) : (
          <div className="space-y-6">
            {commandTab === "map" && (
              <CommanderOverview
                accessToken={session.accessToken}
                districtCode={districtCode}
                geojson={geojson}
                passes={passes}
                weather={weather}
                isolation={isolation}
                shortages={shortages}
                alerts={alerts}
                actions={actions}
                reports={reports}
                scenarios={scenarios}
                onRefreshAll={refreshCommandData}
              />
            )}

            {commandTab === "visual" && (
              <VisualIntelligenceWorkspace
                accessToken={session.accessToken}
                districtCode={districtCode}
                role={session.user.role}
                onOperationalDataChanged={refreshCommandData}
              />
            )}

            {(commandTab === "operations" || commandTab === "resources") && (
              <OperationsAndResourcesWorkspace
                accessToken={session.accessToken}
                role={session.user.role}
                districtCode={districtCode}
                section={commandTab}
                passes={passes}
                weather={weather}
                isolation={isolation}
                priorities={priorities}
                shortages={shortages}
                stagingPlan={stagingPlan}
                alerts={alerts}
                actions={actions}
                reports={reports}
                onRefreshAll={refreshCommandData}
              />
            )}

            {commandTab === "digitalTwin" && (
              <DigitalTwinWorkspace
                accessToken={session.accessToken}
                districtCode={districtCode}
                geojson={geojson}
                weather={weather}
                isolation={isolation}
                passes={passes}
                scenarios={scenarios}
                onScenarioCreated={(run) => setScenarios((prev) => [run, ...prev])}
              />
            )}

            {commandTab === "assistant" && (
              <AgentAssistantPanel accessToken={session.accessToken} districtCode={districtCode} />
            )}
          </div>
        )}
      </main>

      {/* Mobile Bottom Navigation Bar (>= 48px touch targets for Android smartphones) */}
      {session && (
        <nav
          aria-label="Mobile navigation"
          className="fixed inset-x-0 bottom-0 z-30 border-t border-canvas-border bg-white/95 backdrop-blur md:hidden"
        >
          <div
            className={`grid gap-1 px-2 py-1.5 ${
              isCitizen || isResponder ? "grid-cols-4" : "grid-cols-6"
            }`}
          >
            {isCitizen
              ? (
                  [
                    { id: "warnings", label: t("nav.warnings"), icon: AlertTriangle },
                    { id: "report", label: t("nav.report"), icon: Radio },
                    { id: "myReports", label: t("nav.myReports"), icon: ClipboardList },
                    { id: "helpChat", label: t("nav.helpChat"), icon: MessageCircle },
                  ] as const
                ).map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setCitizenTab(item.id)}
                    className={`btn-press flex min-h-[48px] flex-col items-center justify-center rounded-xl text-[11px] font-semibold ${
                      citizenTab === item.id
                        ? "bg-sepal-soft text-sepal-ink"
                        : "text-ink-secondary"
                    }`}
                  >
                    <item.icon className="h-4 w-4" />
                    <span className="mt-0.5">{item.label}</span>
                  </button>
                ))
              : isResponder
                ? (
                    [
                      { id: "field", label: "Field", icon: Compass },
                      { id: "visual", label: "Visual", icon: Camera },
                      { id: "map", label: t("nav.commandMap"), icon: MapIcon },
                      { id: "assistant", label: "AI", icon: Bot },
                    ] as const
                  ).map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => setResponderTab(item.id)}
                      className={`btn-press flex min-h-[48px] flex-col items-center justify-center rounded-xl text-[11px] font-semibold ${
                        responderTab === item.id
                          ? "bg-sepal-soft text-sepal-ink"
                          : "text-ink-secondary"
                      }`}
                    >
                      <item.icon className="h-4 w-4" />
                      <span className="mt-0.5">{item.label}</span>
                    </button>
                  ))
                : (
                    [
                      { id: "map", label: t("nav.commandMap"), icon: MapIcon },
                      { id: "visual", label: "Visual", icon: Camera },
                      { id: "operations", label: "Ops", icon: Radio },
                      { id: "resources", label: "Supply", icon: Package },
                      { id: "digitalTwin", label: "Twin", icon: CloudSnow },
                      { id: "assistant", label: "AI", icon: Bot },
                    ] as const
                  ).map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => setCommandTab(item.id)}
                      className={`btn-press flex min-h-[48px] flex-col items-center justify-center rounded-xl text-[11px] font-semibold ${
                        commandTab === item.id
                          ? "bg-sepal-soft text-sepal-ink"
                          : "text-ink-secondary"
                      }`}
                    >
                      <item.icon className="h-4 w-4" />
                      <span className="mt-0.5">{item.label}</span>
                    </button>
                  ))}
          </div>
        </nav>
      )}
    </div>
  );
}
