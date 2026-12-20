import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Camera,
  CheckCircle2,
  Clock,
  CloudRain,
  GitBranch,
  MapPin,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Users,
  XCircle,
} from "lucide-react";
import { ProvenanceBadge } from "@/components/ProvenanceBadge";
import {
  EmptyInstrumentState,
  PrimaryButton,
  SecondaryButton,
  TopographicBackdrop,
} from "@/components/ui/Primitives";
import {
  ApiClientError,
  fetchVisionStatus,
  fetchVisualReportImageObjectUrl,
  listVisualClusters,
  verifyVisualReport,
  type UserRole,
  type VisionStatusResponse,
  type VisualClusterItem,
  type VisualIncidentCategory,
  type VisualReportItem,
} from "@/lib/api";

const TAXONOMY_OPTIONS: VisualIncidentCategory[] = [
  "snow_blocked_road",
  "landslide_rockfall",
  "avalanche_debris",
  "damaged_bridge_infrastructure",
  "flooding",
  "fire_smoke",
  "damaged_water_infrastructure",
  "other_unknown",
];

const TAXONOMY_LABELS: Record<VisualIncidentCategory, string> = {
  snow_blocked_road: "Road Blocked by Snow",
  landslide_rockfall: "Landslide / Falling Rocks",
  avalanche_debris: "Avalanche Snow / Debris",
  damaged_bridge_infrastructure: "Broken Bridge / Road Damage",
  flooding: "Flooding / Water Overflow",
  fire_smoke: "Fire / Smoke",
  damaged_water_infrastructure: "Broken Water Pipe / Tank",
  other_unknown: "Other / Not Sure",
};

function friendlyMissingInput(key: string): string {
  const map: Record<string, string> = {
    open_meteo_weather_forecast: "Weather forecast",
    validated_ai_visual_classification: "Auto photo check",
    verified_settlement_demographics: "Village population",
    verified_road_status: "Road ground check",
    village_inventory: "Village stock",
  };
  return map[key] ?? key.replaceAll("_", " ");
}

function formatRoadDistance(meters: number | null): string {
  if (meters === null) return "";
  if (meters > 50_000) return "(Outside district)";
  if (meters >= 1000) return `(${(meters / 1000).toFixed(1)} km)`;
  return `(${Math.round(meters)} m)`;
}

function friendlyVerifyLabel(st: string): string {
  if (st === "responder_verified") return "Confirmed";
  if (st === "rejected") return "Dismissed";
  return "Needs Check";
}

function cleanStoredAiReason(reason: string | null | undefined): string {
  if (
    !reason ||
    /AWS Bedrock|ONNX|credentials|Vision inference failed|Exception|Error|Throttling|AccessDenied/i.test(
      reason
    )
  ) {
    return "Automatic photo check was unavailable. Please review the photo directly.";
  }
  return reason;
}

function cleanStoredFactorNote(text: string): string {
  return text
    .replace(/AI unconfigured; cautiously weighted unverified citizen category '([^']+)' at \d+% cap[^.]*\./gi, (_, cat: string) =>
      `Based on citizen selection (${cat.replaceAll("_", " ")}) — waiting for officer check.`
    )
    .replace(/No Open-Meteo weather forecast synced for nearest settlement; weather scored 0\./gi, "Weather not updated yet for nearest village.")
    .replace(/Open-Meteo/gi, "Weather")
    .replace(/snow_blocked_road/g, "road blocked by snow")
    .replace(/landslide_rockfall/g, "landslide / rockfall")
    .replace(/avalanche_debris/g, "avalanche debris")
    .replace(/damaged_bridge_infrastructure/g, "broken bridge / road damage")
    .replace(/damaged_water_infrastructure/g, "broken water pipe / tank")
    .replace(/scored 0 rather than fabricated/gi, "not entered yet");
}

function priorityBadgeStyle(priority: string): string {
  switch (priority) {
    case "P0":
      return "border-signal-criticalBorder bg-signal-criticalBg text-signal-critical";
    case "P1":
      return "border-signal-amberBorder bg-signal-amberBg text-signal-amber";
    case "P2":
      return "border-sepal-rule bg-sepal-soft text-sepal-ink";
    default:
      return "border-canvas-border bg-canvas-ground text-ink-secondary";
  }
}

function AuthenticatedIncidentPhoto({
  accessToken,
  reportId,
  alt,
}: {
  accessToken: string;
  reportId: string;
  alt: string;
}) {
  const [src, setSrc] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let active = true;
    let objectUrl: string | null = null;
    setSrc(null);
    setFailed(false);

    void fetchVisualReportImageObjectUrl(accessToken, reportId)
      .then((url) => {
        if (!active) {
          URL.revokeObjectURL(url);
          return;
        }
        objectUrl = url;
        setSrc(url);
      })
      .catch(() => {
        if (active) setFailed(true);
      });

    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [accessToken, reportId]);

  if (failed) {
    return (
      <div className="flex h-56 items-center justify-center rounded-xl border border-canvas-border bg-canvas-ground text-xs text-ink-muted">
        Photograph unavailable
      </div>
    );
  }
  if (!src) {
    return <div className="skeleton-shimmer h-56 w-full rounded-xl bg-canvas-subtle" />;
  }
  return (
    <img
      src={src}
      alt={alt}
      className="max-h-72 w-full rounded-xl border border-canvas-border bg-canvas-ground object-cover"
    />
  );
}

interface VisualIntelligenceWorkspaceProps {
  accessToken: string;
  districtCode: string;
  role: UserRole;
  liveTick?: number;
  onOperationalDataChanged?: () => Promise<void>;
}

export function VisualIntelligenceWorkspace({
  accessToken,
  districtCode,
  liveTick = 0,
  onOperationalDataChanged,
}: VisualIntelligenceWorkspaceProps) {
  const [visionStatus, setVisionStatus] = useState<VisionStatusResponse | null>(null);
  const [clusters, setClusters] = useState<VisualClusterItem[]>([]);
  const [selectedClusterId, setSelectedClusterId] = useState<string | null>(null);
  const [selectedReportId, setSelectedReportId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [verifiedCat, setVerifiedCat] = useState<VisualIncidentCategory>("snow_blocked_road");
  const [verifyNotes, setVerifyNotes] = useState("");
  const [openAction, setOpenAction] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [st, cls] = await Promise.all([
        fetchVisionStatus(accessToken),
        listVisualClusters(accessToken, districtCode, false),
      ]);
      setVisionStatus(st);
      setClusters(cls);
      if (cls.length > 0) {
        setSelectedClusterId((prev) => (prev && cls.some((c) => c.id === prev) ? prev : cls[0].id));
      } else {
        setSelectedClusterId(null);
      }
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Failed to load Visual Intelligence.");
    } finally {
      setLoading(false);
    }
  }, [accessToken, districtCode]);

  useEffect(() => {
    void loadAll();
  }, [loadAll, liveTick]);

  const activeCluster = clusters.find((c) => c.id === selectedClusterId) ?? clusters[0] ?? null;
  const activeReport: VisualReportItem | null =
    activeCluster?.reports.find((r) => r.id === selectedReportId) ??
    activeCluster?.reports[0] ??
    null;

  useEffect(() => {
    if (activeReport) {
      setVerifiedCat(
        activeReport.verified_category ??
          (activeReport.classification.predicted_category !== "other_unknown"
            ? activeReport.classification.predicted_category
            : activeReport.citizen_category ?? "other_unknown")
      );
    }
  }, [activeReport]);

  async function handleVerify(statusChoice: "responder_verified" | "rejected") {
    if (!activeReport) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await verifyVisualReport(accessToken, activeReport.id, {
        verification_status: statusChoice,
        verified_category: verifiedCat,
        expected_version: activeReport.version,
        notes: verifyNotes.trim() || "Confirmed in Photo Reports.",
        create_operational_action: statusChoice === "responder_verified" && openAction,
      });
      setVerifyNotes("");
      setOpenAction(false);
      await loadAll();
      if (onOperationalDataChanged) await onOperationalDataChanged();
      setNotice(
        statusChoice === "responder_verified"
          ? "Human verification recorded (provenance promoted to Verified)."
          : "Visual report marked rejected."
      );
    } catch (err) {
      setError(err instanceof ApiClientError ? `${err.message} (${err.code})` : "Verification failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-5">
      {/* Top Instrument Header & Honest Vision Model Readiness Bar */}
      <section className="relative overflow-hidden rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument">
        <TopographicBackdrop className="absolute inset-0 h-full w-full opacity-70" />
        <div className="relative flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-start gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-sepal/35 bg-sepal-soft text-sepal-ink">
              <Camera className="h-5 w-5" />
            </div>
            <div>
              <p className="text-[11px] font-semibold text-sepal-ink">
                Photo Reports · Officer Review Needed
              </p>
              <h2 className="mt-0.5 font-serif text-2xl font-medium tracking-tight text-ink-primary">
                Photo Reports
              </h2>
              <p className="mt-1 max-w-2xl text-xs leading-relaxed text-ink-secondary">
                Photos sent by locals and field teams, grouped by location and sorted by urgency
                for officer review.
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {visionStatus && (
              <span
                className={`inline-flex min-h-[36px] items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold ${
                  visionStatus.status === "configured"
                    ? "border-signal-verifiedBorder bg-signal-verifiedBg text-signal-verified"
                    : "border-signal-amberBorder bg-signal-amberBg text-signal-amber"
                }`}
              >
                {visionStatus.status === "configured" ? (
                  <>
                    <ShieldCheck className="h-3.5 w-3.5" />
                    Auto-Check Ready
                  </>
                ) : (
                  <>
                    <AlertTriangle className="h-3.5 w-3.5" />
                    Manual Review Mode
                  </>
                )}
              </span>
            )}
            <SecondaryButton
              type="button"
              disabled={loading}
              onClick={() => void loadAll()}
              className="min-h-[40px] px-3.5 text-xs"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Refresh
            </SecondaryButton>
          </div>
        </div>
      </section>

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

      {clusters.length === 0 && !loading ? (
        <EmptyInstrumentState
          icon={<Camera className="h-5 w-5" />}
          title="No photo reports sent yet"
          description="Locals and field teams can send photos of blocked roads or damage from the Report tab. Photos appear here grouped by location for officer review."
        />
      ) : (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          {/* Left Rail: Converged Incident Clusters */}
          <aside className="space-y-2.5 lg:col-span-4">
            <div className="flex items-center justify-between px-1 text-xs">
              <span className="font-semibold text-ink-primary">
                Grouped Reports ({clusters.length})
              </span>
              <span className="text-[11px] text-ink-muted">Most urgent first</span>
            </div>
            {clusters.map((cluster) => {
              const selected = activeCluster?.id === cluster.id;
              return (
                <button
                  key={cluster.id}
                  type="button"
                  onClick={() => {
                    setSelectedClusterId(cluster.id);
                    setSelectedReportId(cluster.reports[0]?.id ?? null);
                  }}
                  className={`btn-press w-full rounded-2xl border p-4 text-left transition-colors ${
                    selected
                      ? "border-[#0D0F0E] bg-white shadow-instrument"
                      : "border-canvas-border bg-white/80 hover:bg-white"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span
                      className={`rounded-full border px-2 py-0.5 font-mono text-[11px] font-bold ${priorityBadgeStyle(cluster.priority_level)}`}
                    >
                      {cluster.priority_level} · {cluster.max_criticality_score.toFixed(0)}
                    </span>
                    <ProvenanceBadge provenance={cluster.provenance} />
                  </div>
                  <p className="mt-2 text-sm font-semibold text-ink-primary">
                    {TAXONOMY_LABELS[cluster.primary_category] ??
                      cluster.primary_category.replace(/_/g, " ")}
                  </p>
                  <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-ink-secondary">
                    <span className="inline-flex items-center gap-1 tabular-nums">
                      <Users className="h-3 w-3 text-sepal-ink" />
                      {cluster.independent_corroboration_count}{" "}
                      {cluster.independent_corroboration_count === 1 ? "report" : "reports"}
                    </span>
                    {cluster.duplicate_count > 0 && (
                      <span className="text-signal-amber tabular-nums">
                        {cluster.duplicate_count} duplicate hidden
                      </span>
                    )}
                    <span className="font-semibold text-ink-primary">
                      {friendlyVerifyLabel(cluster.verification_status)}
                    </span>
                  </div>
                </button>
              );
            })}
          </aside>

          {/* Right Canvas: Full Visual Incident Dossier */}
          {activeCluster && activeReport && (
            <div className="space-y-5 lg:col-span-8">
              {/* Photo + AI Advisory + Verification Controls */}
              <section className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument">
                <div className="flex flex-wrap items-start justify-between gap-2 border-b border-canvas-border pb-4">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={`rounded-full border px-2.5 py-0.5 font-mono text-xs font-bold ${priorityBadgeStyle(activeReport.criticality.priority_level)}`}
                      >
                        {activeReport.criticality.priority_label}
                      </span>
                      <ProvenanceBadge provenance={activeReport.provenance} />
                      {activeReport.criticality.insufficient_data && (
                        <span className="rounded-full border border-signal-amberBorder bg-signal-amberBg px-2.5 py-0.5 text-[11px] font-semibold text-signal-amber">
                          Insufficient Data
                        </span>
                      )}
                    </div>
                    <h3 className="mt-2 font-serif text-xl font-medium text-ink-primary">
                      {TAXONOMY_LABELS[
                        activeReport.verified_category ??
                          activeReport.classification.predicted_category
                      ] ??
                        (
                          activeReport.verified_category ??
                          activeReport.classification.predicted_category
                        ).replace(/_/g, " ")}
                    </h3>
                    <p className="mt-0.5 flex flex-wrap items-center gap-3 font-mono text-[11px] tabular-nums text-ink-muted">
                      <span className="inline-flex items-center gap-1">
                        <MapPin className="h-3 w-3" />
                        {activeReport.latitude.toFixed(4)}°N, {activeReport.longitude.toFixed(4)}°E
                        {activeReport.gps_accuracy_m !== null && ` (±${activeReport.gps_accuracy_m}m)`}
                      </span>
                      <span>
                        Captured {new Date(activeReport.captured_at).toLocaleString()}
                      </span>
                    </p>
                  </div>
                </div>

                {/* Cluster Submission Selector if multiple photos converged */}
                {activeCluster.reports.length > 1 && (
                  <div className="mt-3 flex flex-wrap gap-1.5">
                    {activeCluster.reports.map((rep, idx) => (
                      <button
                        key={rep.id}
                        type="button"
                        onClick={() => setSelectedReportId(rep.id)}
                        className={`btn-press min-h-[34px] rounded-lg border px-2.5 text-xs font-semibold ${
                          rep.id === activeReport.id
                            ? "border-[#0D0F0E] bg-[#0D0F0E] text-white"
                            : "border-canvas-border bg-canvas-ground text-ink-secondary"
                        }`}
                      >
                        Photo #{idx + 1}
                        {rep.is_probable_duplicate ? " (Dup)" : ""}
                      </button>
                    ))}
                  </div>
                )}

                <div className="mt-4 grid gap-5 md:grid-cols-2">
                  {/* Authenticated EXIF-Scrubbed Photo */}
                  <div className="space-y-2">
                    <AuthenticatedIncidentPhoto
                      accessToken={accessToken}
                      reportId={activeReport.id}
                      alt={`Incident photo for ${activeReport.district_code}`}
                    />
                    <p className="text-[11px] text-ink-muted">
                      Photo size: {Math.round(activeReport.image_size_bytes / 1024)} KB · Private
                      phone details removed
                    </p>
                    {activeReport.citizen_description && (
                      <p className="rounded-xl bg-canvas-ground p-3 text-xs text-ink-primary">
                        <strong className="text-ink-secondary">Citizen Note:</strong>{" "}
                        {activeReport.citizen_description}
                      </p>
                    )}
                  </div>

                  {/* AI Classification & Uncertainty Transparency */}
                  <div className="space-y-3 rounded-xl border border-canvas-border bg-canvas-ground p-4 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-sepal-ink">
                        Auto Photo Check (Suggestion)
                      </span>
                      <span className="font-mono font-bold tabular-nums text-ink-primary">
                        {Math.round(activeReport.classification.confidence * 100)}%
                      </span>
                    </div>

                    {activeReport.classification.abstained ? (
                      <div className="rounded-lg border border-signal-amberBorder bg-signal-amberBg p-3 text-signal-amber">
                        <p className="font-semibold">Needs Officer Check</p>
                        <p className="mt-1">
                          {cleanStoredAiReason(activeReport.classification.uncertainty_reason)}
                        </p>
                      </div>
                    ) : (
                      <>
                        <p className="text-sm font-semibold capitalize text-ink-primary">
                          {activeReport.classification.predicted_category.replace(/_/g, " ")}
                        </p>
                        {activeReport.classification.visual_evidence.length > 0 && (
                          <ul className="list-disc space-y-1 pl-4 text-ink-secondary">
                            {activeReport.classification.visual_evidence.map((ev, i) => (
                              <li key={i}>{ev}</li>
                            ))}
                          </ul>
                        )}
                      </>
                    )}

                    <p className="border-t border-canvas-border pt-2 text-[11px] text-ink-muted">
                      Suggestion only — always confirm by looking at the photo.
                    </p>

                    {/* Officer Review */}
                    <div className="space-y-2 border-t border-canvas-border pt-3">
                      <p className="font-semibold text-ink-primary">Officer Review</p>
                      <select
                        aria-label="Verified incident category"
                        value={verifiedCat}
                        onChange={(e) => setVerifiedCat(e.target.value as VisualIncidentCategory)}
                        className="min-h-[40px] w-full rounded-lg border border-canvas-border bg-white px-2.5 text-xs text-ink-primary"
                      >
                        {TAXONOMY_OPTIONS.map((opt) => (
                          <option key={opt} value={opt}>
                            {TAXONOMY_LABELS[opt]}
                          </option>
                        ))}
                      </select>
                      <input
                        type="text"
                        value={verifyNotes}
                        onChange={(e) => setVerifyNotes(e.target.value)}
                        placeholder="Field confirmation notes..."
                        className="min-h-[40px] w-full rounded-lg border border-canvas-border bg-white px-2.5 text-xs"
                      />
                      <label className="flex items-center gap-2 text-[11px] text-ink-secondary">
                        <input
                          type="checkbox"
                          checked={openAction}
                          onChange={(e) => setOpenAction(e.target.checked)}
                          className="h-4 w-4 accent-[#0D0F0E]"
                        />
                        Add to Task List (officer approval still needed before sending a team)
                      </label>
                      <div className="flex gap-2">
                        <PrimaryButton
                          type="button"
                          disabled={busy}
                          onClick={() => void handleVerify("responder_verified")}
                          className="min-h-[42px] flex-1 px-3 text-xs"
                        >
                          <CheckCircle2 className="h-3.5 w-3.5" />
                          Verify Incident
                        </PrimaryButton>
                        <SecondaryButton
                          type="button"
                          disabled={busy}
                          onClick={() => void handleVerify("rejected")}
                          className="min-h-[42px] px-3 text-xs"
                        >
                          <XCircle className="h-3.5 w-3.5" />
                          Reject
                        </SecondaryButton>
                      </div>
                    </div>
                  </div>
                </div>
              </section>

              {/* Explainable 0-100 Criticality Breakdown + Geospatial Consequences */}
              <div className="grid gap-5 md:grid-cols-2">
                <section className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument">
                  <div className="flex items-center justify-between gap-2 border-b border-canvas-border pb-3">
                    <div className="flex items-center gap-2">
                      <ShieldAlert className="h-4 w-4 shrink-0 text-sepal-ink" />
                      <h4 className="whitespace-nowrap text-sm font-semibold text-ink-primary">
                        Why This Is Urgent
                      </h4>
                    </div>
                    <span className="shrink-0 whitespace-nowrap font-mono text-xs font-bold tabular-nums text-ink-primary">
                      {Math.round(activeReport.criticality.score)}/100
                    </span>
                  </div>
                  <div className="mt-3 space-y-3">
                    {activeReport.criticality.factors.map((f) => (
                      <div key={f.factor} className="space-y-1 text-xs">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-semibold capitalize text-ink-primary">
                            {f.factor.replace(/_/g, " ")}{" "}
                            <span className="font-mono font-normal text-ink-muted">
                              ({Math.round(f.weight * 100)}%)
                            </span>
                          </span>
                          <span className="font-mono tabular-nums text-ink-secondary">
                            +{f.weighted_contribution.toFixed(1)}
                          </span>
                        </div>
                        <div className="h-1.5 w-full overflow-hidden rounded-full bg-canvas-subtle">
                          <div
                            className={`h-full rounded-full ${f.data_available ? "bg-sepal" : "bg-canvas-border"}`}
                            style={{ width: `${Math.min(100, f.raw_score)}%` }}
                          />
                        </div>
                        <p className="text-[11px] text-ink-secondary">
                          {cleanStoredFactorNote(f.explanation)}
                        </p>
                      </div>
                    ))}
                  </div>
                  {activeReport.criticality.missing_inputs.length > 0 && (
                    <p className="mt-3 rounded-lg bg-signal-amberBg p-2.5 text-[11px] text-signal-amber">
                      Missing info:{" "}
                      {activeReport.criticality.missing_inputs
                        .map(friendlyMissingInput)
                        .join(", ")}
                    </p>
                  )}
                </section>

                <section className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument">
                  <div className="flex items-center gap-2 border-b border-canvas-border pb-3">
                    <GitBranch className="h-4 w-4 text-sepal-ink" />
                    <h4 className="text-sm font-semibold text-ink-primary">
                      Nearby Road &amp; Village Impact
                    </h4>
                  </div>
                  <dl className="mt-3 space-y-2 text-xs">
                    <div className="flex justify-between gap-2">
                      <dt className="text-ink-muted">Nearest Road</dt>
                      <dd className="text-right font-semibold text-ink-primary">
                        {activeReport.geospatial_assessment.nearest_road_segment_name ?? "None"}{" "}
                        {activeReport.geospatial_assessment.distance_to_road_m !== null && (
                          <span className="font-normal text-ink-muted">
                            {formatRoadDistance(
                              activeReport.geospatial_assessment.distance_to_road_m
                            )}
                          </span>
                        )}
                      </dd>
                    </div>
                    <div className="flex justify-between gap-2">
                      <dt className="text-ink-muted">Alternate Road</dt>
                      <dd className="font-semibold text-ink-primary">
                        {activeReport.geospatial_assessment.alternative_route_available === null
                          ? "Not on main road"
                          : activeReport.geospatial_assessment.alternative_route_available
                            ? "Available"
                            : "No alternate road"}
                      </dd>
                    </div>
                    <div className="flex justify-between gap-2">
                      <dt className="text-ink-muted">Nearest Supply Depot</dt>
                      <dd className="font-semibold text-ink-primary">
                        {activeReport.geospatial_assessment.nearest_reachable_depot_name ?? "None"}
                      </dd>
                    </div>
                    <div className="flex justify-between gap-2">
                      <dt className="text-ink-muted">Weather Update</dt>
                      <dd className="inline-flex items-center gap-1 font-mono text-ink-primary">
                        <CloudRain className="h-3.5 w-3.5 text-sepal-ink" />
                        {String(
                          activeReport.geospatial_assessment.weather_context.freshness_status ??
                            "unavailable"
                        )}
                      </dd>
                    </div>
                  </dl>

                  {activeReport.geospatial_assessment.affected_settlements.length > 0 && (
                    <div className="mt-3 border-t border-canvas-border pt-3">
                      <p className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                        Potentially Affected Settlements
                      </p>
                      <div className="mt-2 space-y-1.5">
                        {activeReport.geospatial_assessment.affected_settlements.map((s) => (
                          <div
                            key={s.settlement_code}
                            className="flex items-center justify-between gap-2 rounded-lg bg-canvas-ground px-2.5 py-1.5 text-xs"
                          >
                            <span className="font-semibold text-ink-primary">
                              {s.settlement_name}
                            </span>
                            <span className="font-mono text-[11px] text-ink-secondary">
                              {s.impact_type.replace(/_/g, " ")}
                              {s.verified_population !== null ? ` · pop ${s.verified_population}` : ""}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Cluster Evolution Timeline */}
                  <div className="mt-4 border-t border-canvas-border pt-3">
                    <p className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                      <Clock className="h-3.5 w-3.5" />
                      Incident Evolution ({activeCluster.evolution_history.length})
                    </p>
                    <ol className="mt-2 space-y-2 border-l border-sepal-rule pl-3 text-[11px]">
                      {activeCluster.evolution_history.slice(-4).map((ev, idx) => (
                        <li key={idx}>
                          <p className="font-semibold text-ink-primary">
                            {ev.summary
                              .replace(/Visual Intelligence workspace/gi, "Photo Reports")
                              .replace(/responder_verified/g, "Confirmed")
                              .replace(/snow_blocked_road/g, "Road Blocked by Snow")}
                          </p>
                          <p className="text-[10px] text-ink-muted">
                            {new Date(ev.timestamp).toLocaleString()}
                          </p>
                        </li>
                      ))}
                    </ol>
                  </div>
                </section>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
