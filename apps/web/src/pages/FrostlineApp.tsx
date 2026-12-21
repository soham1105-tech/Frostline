import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import {
  AlertTriangle,
  Camera,
  CheckCircle2,
  ClipboardList,
  Compass,
  LogOut,
  Map as MapIcon,
  Mountain,
  Radio,
  ShieldCheck,
} from "lucide-react";
import { CitizenWorkspace } from "@/components/CitizenWorkspace";
import { CommanderOverview } from "@/components/CommanderOverview";
import { HimalayanMap } from "@/components/HimalayanMap";
import { LanguageSwitcher } from "@/components/LanguageSwitcher";
import { OfflineIndicator } from "@/components/OfflineIndicator";
import { OperationsAndResourcesWorkspace } from "@/components/OperationsAndResourcesWorkspace";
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
  cognitoConfirmRequest,
  cognitoRegisterRequest,
  cognitoResendRequest,
  fetchAuthConfig,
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

type CitizenTab = "warnings" | "report" | "myReports";
type ResponderTab = "field" | "visual" | "map";
type CommandTab = "map" | "visual" | "operations";

export function FrostlineApp() {
  const { t } = useTranslation();
  const { session, signIn, register, signOut } = useAuth();

  const [mode, setMode] = useState<"login" | "register" | "verify">("login");
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [verifyCode, setVerifyCode] = useState("");
  const [authNotice, setAuthNotice] = useState<string | null>(null);
  const [signupRole, setSignupRole] = useState<"citizen" | "field_responder" | "commander">(
    "citizen"
  );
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
  const [liveTick, setLiveTick] = useState<number>(0);
  const [liveNotice, setLiveNotice] = useState<string | null>(null);
  const streamRefreshTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const liveNoticeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const healthQuery = useQuery({ queryKey: ["system", "health"], queryFn: fetchHealth, retry: 1 });
  const readyQuery = useQuery({ queryKey: ["system", "ready"], queryFn: fetchReadiness, retry: 1 });
  const authConfigQuery = useQuery({
    queryKey: ["auth", "config"],
    queryFn: fetchAuthConfig,
    retry: 0,
  });
  const cognitoEnabled = Boolean(authConfigQuery.data?.email_verification_required);

  const districtCode = session?.user.district_code ?? "IN-HP-LS";
  const role = session?.user.role;
  const isCitizen = role === "citizen";
  const isResponder = role === "field_responder";
  const roleLabel =
    role === "field_responder"
      ? t("app.roles.field_responder")
      : role === "commander"
        ? t("app.roles.commander")
        : role === "admin"
          ? t("app.roles.admin")
          : t("app.roles.citizen");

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

  // Real-time SSE stream for ALL signed-in users (citizen-safe channel for Citizens, full channel for Officers)
  useEffect(() => {
    if (!session) {
      setStreamStatus("stopped");
      return;
    }
    const controller = createOperationalEventStream({
      districtCode,
      accessToken: session.accessToken,
      streamChannel: isCitizen ? "citizen-stream" : "stream",
      onStatusChange: setStreamStatus,
      onEvent: (evt) => {
        const summary =
          typeof evt.payload?.summary === "string"
            ? evt.payload.summary
            : evt.event_type === "pass.status_changed"
              ? "Road status updated"
              : evt.event_type === "weather.synced"
                ? "Weather updated"
                : evt.event_type === "operations.alert_evaluated"
                  ? "Alerts updated"
                  : evt.event_type.startsWith("visual.")
                    ? "New photo report received"
                    : evt.event_type.startsWith("emergency.report")
                      ? "Report status updated"
                      : evt.event_type === "community.message_sent"
                        ? "New message in your area"
                        : "Live district update received";
        setLiveNotice(summary);
        if (liveNoticeTimerRef.current) clearTimeout(liveNoticeTimerRef.current);
        liveNoticeTimerRef.current = setTimeout(() => setLiveNotice(null), 5000);

        if (streamRefreshTimerRef.current) {
          clearTimeout(streamRefreshTimerRef.current);
        }
        streamRefreshTimerRef.current = setTimeout(() => {
          setLiveTick((prev) => prev + 1);
          if (!isCitizen) {
            void refreshCommandData();
          }
        }, 300);
      },
    });

    // Safety-net background refresh every 30s while visible and online
    const interval = setInterval(() => {
      if (
        (typeof document === "undefined" || document.visibilityState === "visible") &&
        (typeof navigator === "undefined" || navigator.onLine)
      ) {
        setLiveTick((prev) => prev + 1);
        if (!isCitizen) {
          void refreshCommandData();
        }
      }
    }, 30_000);

    return () => {
      controller.stop();
      clearInterval(interval);
      if (streamRefreshTimerRef.current) {
        clearTimeout(streamRefreshTimerRef.current);
        streamRefreshTimerRef.current = null;
      }
      if (liveNoticeTimerRef.current) {
        clearTimeout(liveNoticeTimerRef.current);
        liveNoticeTimerRef.current = null;
      }
    };
  }, [session, districtCode, isCitizen, refreshCommandData]);

  async function handleAuthSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setAuthError(null);
    setAuthNotice(null);
    setSubmitting(true);
    try {
      if (mode === "verify") {
        await cognitoConfirmRequest({ email: email.trim(), code: verifyCode.trim() });
        setVerifyCode("");
        if (password) {
          await signIn(email.trim(), password, true);
          setPassword("");
          setCitizenTab("warnings");
          setResponderTab("field");
          setCommandTab("map");
        } else {
          setMode("login");
          setAuthNotice("Email verified! Sign in with your password.");
        }
        return;
      }

      if (mode === "login") {
        try {
          await signIn(email.trim(), password, cognitoEnabled);
        } catch (err) {
          if (err instanceof ApiClientError && err.code === "email_not_verified") {
            setMode("verify");
            setAuthNotice("Please enter the 6-digit code sent to your email.");
            return;
          }
          throw err;
        }
      } else if (cognitoEnabled) {
        const res = await cognitoRegisterRequest({
          email: email.trim(),
          full_name: fullName.trim(),
          password,
          district_code: "IN-HP-LS",
          role: signupRole,
        });
        setAuthNotice(res.message);
        setMode("verify");
        return;
      } else {
        await register({
          email: email.trim(),
          full_name: fullName.trim(),
          password,
          district_code: "IN-HP-LS",
          role: signupRole,
        });
      }
      setPassword("");
      setCitizenTab("warnings");
      setResponderTab("field");
      setCommandTab("map");
    } catch (err) {
      setAuthError(
        err instanceof ApiClientError
          ? err.message
          : "Could not connect right now. Please try again."
      );
    } finally {
      setSubmitting(false);
    }
  }

  async function handleResendCode() {
    setAuthError(null);
    setAuthNotice(null);
    try {
      const res = await cognitoResendRequest(email.trim());
      setAuthNotice(res.message);
    } catch (err) {
      setAuthError(
        err instanceof ApiClientError ? err.message : "Could not resend code right now."
      );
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
            {session && streamStatus !== "stopped" && (
              <span
                role="status"
                aria-live="polite"
                title={
                  streamStatus === "live"
                    ? "Receiving live district updates automatically"
                    : streamStatus === "offline"
                      ? "No network connection"
                      : "Reconnecting to live updates"
                }
                className={`hidden items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium sm:inline-flex ${
                  streamStatus === "live"
                    ? "border-sepal-border bg-sepal-soft/60 text-sepal-ink"
                    : "border-amber-300 bg-amber-50 text-amber-950"
                }`}
              >
                <span
                  className={`h-2 w-2 rounded-full ${
                    streamStatus === "live" ? "animate-pulse bg-emerald-600" : "bg-amber-500"
                  }`}
                />
                <span>
                  {streamStatus === "live"
                    ? t("app.live")
                    : streamStatus === "offline"
                      ? t("app.noSignal")
                      : t("app.updating")}
                </span>
              </span>
            )}
            <OfflineIndicator />
            <LanguageSwitcher />
            {session && (
              <button
                type="button"
                aria-label={t("app.signOut")}
                onClick={() => void signOut()}
                className="btn-press inline-flex min-h-[40px] items-center gap-1.5 rounded-full border border-canvas-border bg-white px-3 text-xs font-semibold text-ink-primary hover:bg-sepal-soft sm:min-h-[44px]"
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
                      { id: "field", label: "Field Work", icon: Compass },
                      { id: "visual", label: t("nav.visualIntel"), icon: Camera },
                      { id: "map", label: t("nav.commandMap"), icon: MapIcon },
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
                      { id: "operations", label: "Alerts", icon: Radio },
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
                <span className="hidden whitespace-nowrap rounded-full bg-sepal-soft px-2.5 py-0.5 text-[11px] font-semibold text-sepal-ink lg:inline-flex">
                  {roleLabel}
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
                        ? `Records Safe (${auditResult.records})`
                        : "Record Check Alert"
                      : "Check Records"}
                  </button>
                )}
              </div>
            </div>
          </nav>
        )}
      </header>

      <main className="mx-auto max-w-6xl px-4 py-6 sm:px-6 sm:py-8">
        {session && liveNotice && (
          <div
            role="status"
            aria-live="polite"
            className="mb-4 flex items-center justify-between gap-2 rounded-2xl border border-emerald-300 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-950 shadow-sm"
          >
            <span className="inline-flex items-center gap-2">
              <span className="h-2 w-2 animate-pulse rounded-full bg-emerald-600" />
              Live update: {liveNotice}
            </span>
            <button
              type="button"
              onClick={() => setLiveNotice(null)}
              className="rounded-lg px-2 py-0.5 text-[11px] font-semibold text-emerald-900 hover:bg-emerald-100"
            >
              OK
            </button>
          </div>
        )}
        {!session ? (
          /* Editorial Asymmetric Landing — Flat Structural Rules, ZERO Nested Cards */
          <div className="grid grid-cols-1 items-start gap-8 lg:grid-cols-12 lg:gap-10">
            <section className="relative min-w-0 lg:col-span-7">
              <div className="relative overflow-hidden rounded-3xl border border-canvas-border bg-white p-6 shadow-instrument sm:p-9">
                <TopographicBackdrop className="absolute inset-0 h-full w-full" />
                <div className="relative">
                  <div className="flex flex-wrap items-center gap-2">
                    <div className="inline-flex items-center gap-2 rounded-full bg-sepal-soft px-3.5 py-1.5 text-xs font-semibold text-sepal-ink">
                      <span>{t("app.region")}</span>
                    </div>
                    {readyQuery.isLoading ? (
                      <SkeletonBlock className="h-6 w-28" />
                    ) : readyQuery.data?.status === "ready" ? (
                      <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-300 bg-emerald-50 px-3 py-1 text-xs font-semibold text-emerald-900">
                        <CheckCircle2 className="h-3.5 w-3.5 text-signal-verified" />
                        Online &amp; Live
                      </span>
                    ) : (
                      <span className="inline-flex items-center rounded-full border border-amber-300 bg-amber-50 px-3 py-1 text-xs font-semibold text-amber-950">
                        Offline Mode Ready
                      </span>
                    )}
                  </div>

                  <h1 className="mt-5 font-serif text-3xl font-medium leading-[1.12] tracking-tight text-ink-primary sm:text-[42px]">
                    Winter road &amp; village safety for Lahaul-Spiti.
                  </h1>

                  <p className="mt-4 max-w-[62ch] text-sm leading-relaxed text-ink-secondary sm:text-base">
                    See which mountain roads are open, check village food and fuel, or ask for
                    emergency help — works even when mobile network is gone.
                  </p>

                  {/* Simple 3-Step Guide for Everyday Users */}
                  <div className="mt-7 grid grid-cols-1 gap-3 border-t border-canvas-border pt-6 sm:grid-cols-3">
                    <div className="rounded-2xl bg-canvas-ground p-3.5">
                      <p className="text-xs font-bold text-sepal-ink">1. Check Roads &amp; Alerts</p>
                      <p className="mt-1 text-xs leading-relaxed text-ink-secondary">
                        Live road open/closed status and weather alerts for your village.
                      </p>
                    </div>
                    <div className="rounded-2xl bg-canvas-ground p-3.5">
                      <p className="text-xs font-bold text-sepal-ink">2. Report in 1 Tap</p>
                      <p className="mt-1 text-xs leading-relaxed text-ink-secondary">
                        Send a photo or speak in Hindi, Bengali, or English — even offline.
                      </p>
                    </div>
                    <div className="rounded-2xl bg-canvas-ground p-3.5">
                      <p className="text-xs font-bold text-sepal-ink">3. Fast Local Help</p>
                      <p className="mt-1 text-xs leading-relaxed text-ink-secondary">
                        Field officers verify reports on the ground and coordinate relief teams.
                      </p>
                    </div>
                  </div>
                </div>
              </div>
            </section>

            <section className="min-w-0 lg:col-span-5">
              <div className="rounded-3xl border border-canvas-border bg-white p-6 shadow-instrument sm:p-8">
                <div className="flex items-center justify-between border-b border-canvas-border pb-4">
                  <div>
                    <h2 className="text-lg font-semibold text-ink-primary">
                      {mode === "verify"
                        ? "Verify Your Email"
                        : mode === "login"
                          ? t("app.signIn")
                          : t("app.register")}
                    </h2>
                    <p className="mt-0.5 text-xs text-ink-secondary">
                      {mode === "verify"
                        ? `Enter the 6-digit code sent to ${email}`
                        : cognitoEnabled && mode === "register"
                          ? "We'll send a 6-digit code to verify your email"
                          : "For local residents, field officers & district officers"}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setAuthError(null);
                      setAuthNotice(null);
                      setMode(mode === "login" ? "register" : "login");
                    }}
                    className="btn-press min-h-[44px] shrink-0 whitespace-nowrap rounded-xl px-3 text-xs font-semibold text-sepal-ink hover:bg-sepal-soft"
                  >
                    {mode === "login" ? t("app.register") : t("app.signIn")}
                  </button>
                </div>

                <form onSubmit={handleAuthSubmit} className="mt-5 space-y-4">
                  {mode === "verify" ? (
                    <>
                      <div>
                        <label
                          htmlFor="verifyCode"
                          className="block text-xs font-semibold text-ink-secondary"
                        >
                          6-Digit Email Code
                        </label>
                        <input
                          id="verifyCode"
                          type="text"
                          inputMode="numeric"
                          required
                          minLength={4}
                          maxLength={12}
                          autoComplete="one-time-code"
                          placeholder="123456"
                          value={verifyCode}
                          onChange={(e) => setVerifyCode(e.target.value)}
                          className="mt-1.5 min-h-[48px] w-full rounded-xl border border-canvas-border bg-white px-3.5 text-center font-mono text-lg tracking-widest text-ink-primary"
                        />
                      </div>
                      <button
                        type="button"
                        onClick={() => void handleResendCode()}
                        className="text-xs font-semibold text-sepal-ink underline underline-offset-2"
                      >
                        Resend verification code
                      </button>
                    </>
                  ) : (
                    <>
                      {mode === "register" && (
                        <>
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

                          <div>
                            <label
                              htmlFor="signupRole"
                              className="block text-xs font-semibold text-ink-secondary"
                            >
                              Account Type
                            </label>
                            <select
                              id="signupRole"
                              name="role"
                              value={signupRole}
                              onChange={(e) =>
                                setSignupRole(
                                  e.target.value as "citizen" | "field_responder" | "commander"
                                )
                              }
                              className="mt-1.5 min-h-[46px] w-full rounded-xl border border-canvas-border bg-white px-3.5 text-sm text-ink-primary"
                            >
                              <option value="citizen">Citizen (Local Resident)</option>
                              <option value="field_responder">Responder (Field Officer)</option>
                              <option value="commander">Commander (District Officer)</option>
                            </select>
                          </div>
                        </>
                      )}

                      <div>
                        <label
                          htmlFor="email"
                          className="block text-xs font-semibold text-ink-secondary"
                        >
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
                    </>
                  )}

                  {authNotice && (
                    <p
                      role="status"
                      className="rounded-xl border border-emerald-300 bg-emerald-50 px-3.5 py-2.5 text-xs font-medium text-emerald-900"
                    >
                      {authNotice}
                    </p>
                  )}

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
                      : mode === "verify"
                        ? "Verify Email & Sign In"
                        : mode === "login"
                          ? t("app.signIn")
                          : t("app.register")}
                  </PrimaryButton>
                </form>
              </div>
            </section>
          </div>
        ) : isCitizen ? (
          <CitizenWorkspace
            accessToken={session.accessToken}
            userId={session.user.id}
            districtCode={districtCode}
            activeTab={citizenTab}
            liveTick={liveTick}
            onChangeTab={setCitizenTab}
          />
        ) : isResponder ? (
          responderTab === "field" ? (
            <ResponderWorkspace
              accessToken={session.accessToken}
              currentUserId={session.user.id}
              districtCode={districtCode}
              passes={passes}
              isolation={isolation}
              actions={actions}
              reports={reports}
              liveTick={liveTick}
              onRefreshAll={refreshCommandData}
            />
          ) : responderTab === "visual" ? (
            <VisualIntelligenceWorkspace
              accessToken={session.accessToken}
              districtCode={districtCode}
              role={session.user.role}
              liveTick={liveTick}
              onOperationalDataChanged={refreshCommandData}
            />
          ) : (
            <HimalayanMap
              geojson={geojson}
              isolation={isolation}
              weather={weather}
              reports={reports}
              liveTick={liveTick}
            />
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
                liveTick={liveTick}
                onRefreshAll={refreshCommandData}
              />
            )}

            {commandTab === "visual" && (
              <VisualIntelligenceWorkspace
                accessToken={session.accessToken}
                districtCode={districtCode}
                role={session.user.role}
                liveTick={liveTick}
                onOperationalDataChanged={refreshCommandData}
              />
            )}

            {commandTab === "operations" && (
              <OperationsAndResourcesWorkspace
                accessToken={session.accessToken}
                currentUserId={session.user.id}
                role={session.user.role}
                districtCode={districtCode}
                section="operations"
                passes={passes}
                weather={weather}
                isolation={isolation}
                priorities={priorities}
                shortages={shortages}
                stagingPlan={stagingPlan}
                alerts={alerts}
                actions={actions}
                reports={reports}
                liveTick={liveTick}
                onRefreshAll={refreshCommandData}
              />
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
          <div className="grid grid-cols-3 gap-1 px-2 py-1.5">
            {isCitizen
              ? (
                  [
                    { id: "warnings", label: t("nav.warnings"), icon: AlertTriangle },
                    { id: "report", label: t("nav.report"), icon: Radio },
                    { id: "myReports", label: t("nav.myReports"), icon: ClipboardList },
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
                      { id: "visual", label: "Photos", icon: Camera },
                      { id: "map", label: t("nav.commandMap"), icon: MapIcon },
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
                      { id: "visual", label: "Photos", icon: Camera },
                      { id: "operations", label: "Alerts", icon: Radio },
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
