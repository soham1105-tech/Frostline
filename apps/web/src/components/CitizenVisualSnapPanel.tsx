import { useCallback, useEffect, useState, type ChangeEvent, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import {
  AlertTriangle,
  Camera,
  CheckCircle2,
  CloudOff,
  Crosshair,
  RefreshCw,
  ShieldAlert,
  Upload,
} from "lucide-react";
import { PrimaryButton, SecondaryButton } from "@/components/ui/Primitives";
import { VoiceMicButton } from "@/components/ui/VoiceMicButton";
import {
  ApiClientError,
  submitVisualReport,
  type SettlementItem,
  type VisualIncidentCategory,
  type VisualReportItem,
} from "@/lib/api";
import {
  OfflineStorageExhaustedError,
  clearSubmittedVisualOutboxItems,
  compressImageForUpload,
  enqueueOfflineVisualReport,
  listVisualOutboxItems,
  recoverInterruptedVisualOutboxItems,
  syncVisualOutbox,
  type DeliveryStage,
  type VisualOutboxItem,
} from "@/lib/offlineOutbox";

function visualStageLabel(stage: DeliveryStage): string {
  switch (stage) {
    case "local_only":
      return "Local Only";
    case "queued":
      return "Queued";
    case "synchronising":
      return "Synchronising";
    case "server_received":
      return "Server Received";
    case "acknowledged":
      return "Acknowledged";
    case "permanent_failure":
      return "Permanent Error";
    case "conflict":
      return "Conflict";
  }
}

const VISUAL_CATEGORIES: VisualIncidentCategory[] = [
  "snow_blocked_road",
  "landslide_rockfall",
  "avalanche_debris",
  "damaged_bridge_infrastructure",
  "flooding",
  "fire_smoke",
  "damaged_water_infrastructure",
  "other_unknown",
];

interface CitizenVisualSnapPanelProps {
  accessToken: string;
  districtCode: string;
  settlements: SettlementItem[];
}

export function CitizenVisualSnapPanel({
  accessToken,
  districtCode,
  settlements,
}: CitizenVisualSnapPanelProps) {
  const { t } = useTranslation();

  const [photoBlob, setPhotoBlob] = useState<Blob | null>(null);
  const [photoPreviewUrl, setPhotoPreviewUrl] = useState<string | null>(null);
  const [photoError, setPhotoError] = useState<string | null>(null);

  const [latitude, setLatitude] = useState<number | null>(null);
  const [longitude, setLongitude] = useState<number | null>(null);
  const [gpsAccuracy, setGpsAccuracy] = useState<number | null>(null);
  const [gpsPermitted, setGpsPermitted] = useState(false);
  const [gpsLoading, setGpsLoading] = useState(false);
  const [gpsError, setGpsError] = useState<string | null>(null);
  const [fallbackSettlement, setFallbackSettlement] = useState("LS-KEYLONG");

  const [category, setCategory] = useState<VisualIncidentCategory>("snow_blocked_road");
  const [description, setDescription] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [statusNotice, setStatusNotice] = useState<string | null>(null);
  const [lastResult, setLastResult] = useState<VisualReportItem | null>(null);

  const [outbox, setOutbox] = useState<VisualOutboxItem[]>([]);
  const [syncing, setSyncing] = useState(false);

  const refreshOutbox = useCallback(async () => {
    setOutbox(await listVisualOutboxItems());
  }, []);

  const runSync = useCallback(
    async (forceRetry = false) => {
      setSyncing(true);
      try {
        let latestReport: VisualReportItem | null = null;
        await syncVisualOutbox(
          async (payload, key) => {
            try {
              const saved = await submitVisualReport(
                accessToken,
                {
                  district_code: payload.district_code,
                  latitude: payload.latitude,
                  longitude: payload.longitude,
                  gps_accuracy_m: payload.gps_accuracy_m,
                  gps_permission_granted: payload.gps_permission_granted,
                  captured_at: payload.captured_at,
                  citizen_description: payload.citizen_description,
                  citizen_category: payload.citizen_category as VisualIncidentCategory | null,
                  settlement_code: payload.settlement_code,
                },
                payload.imageBlob,
                key
              );
              latestReport = saved;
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
        if (latestReport) setLastResult(latestReport);
        await refreshOutbox();
      } finally {
        setSyncing(false);
      }
    },
    [accessToken, refreshOutbox]
  );

  useEffect(() => {
    void (async () => {
      await recoverInterruptedVisualOutboxItems();
      await refreshOutbox();
      if (typeof navigator === "undefined" || navigator.onLine) {
        await runSync(false);
      }
    })();
    const onOnline = () => void runSync(true);
    window.addEventListener("online", onOnline);
    return () => window.removeEventListener("online", onOnline);
  }, [refreshOutbox, runSync]);

  useEffect(() => {
    return () => {
      if (photoPreviewUrl) URL.revokeObjectURL(photoPreviewUrl);
    };
  }, [photoPreviewUrl]);

  async function handleFileSelect(e: ChangeEvent<HTMLInputElement>) {
    setPhotoError(null);
    const file = e.target.files?.[0];
    if (!file) return;
    if (!["image/jpeg", "image/jpg", "image/png", "image/webp"].includes(file.type)) {
      setPhotoError("Only JPEG, PNG, or WebP photographs are accepted.");
      return;
    }
    if (file.size > 12 * 1024 * 1024) {
      setPhotoError("File too large. Choose a photo smaller than 12 MB.");
      return;
    }
    const compressed = await compressImageForUpload(file, 1400, 0.8);
    if (compressed.size > 5 * 1024 * 1024) {
      setPhotoError("Compressed photograph still exceeds 5 MB limit.");
      return;
    }
    if (photoPreviewUrl) URL.revokeObjectURL(photoPreviewUrl);
    setPhotoBlob(compressed);
    setPhotoPreviewUrl(URL.createObjectURL(compressed));
  }

  function handleRequestGps() {
    setGpsError(null);
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      setGpsError("GPS is unavailable in this browser. You may select your nearest village below.");
      return;
    }
    setGpsLoading(true);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLatitude(Number(pos.coords.latitude.toFixed(6)));
        setLongitude(Number(pos.coords.longitude.toFixed(6)));
        setGpsAccuracy(Math.round(pos.coords.accuracy));
        setGpsPermitted(true);
        setGpsLoading(false);
      },
      (err) => {
        setGpsLoading(false);
        setGpsError(
          err.code === err.PERMISSION_DENIED
            ? "Location permission was denied. Enable GPS or select nearest village below."
            : "Could not lock GPS signal outdoors. Retry or select nearest village below."
        );
      },
      { enableHighAccuracy: true, timeout: 12000, maximumAge: 30000 }
    );
  }

  function handleUseVillageCoords() {
    const match = settlements.find((s) => s.code === fallbackSettlement);
    if (!match) return;
    setLatitude(match.latitude);
    setLongitude(match.longitude);
    setGpsAccuracy(500);
    setGpsPermitted(true);
    setGpsError(null);
  }

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!photoBlob) {
      setPhotoError("Please take or choose an incident photograph first.");
      return;
    }
    if (!gpsPermitted || latitude === null || longitude === null) {
      setGpsError(t("visual.gpsRequired"));
      return;
    }
    setSubmitting(true);
    setStatusNotice(null);
    setLastResult(null);
    try {
      const match = settlements.find((s) => s.code === fallbackSettlement);
      await enqueueOfflineVisualReport({
        district_code: districtCode,
        settlement_code: match?.code ?? null,
        latitude,
        longitude,
        gps_accuracy_m: gpsAccuracy,
        gps_permission_granted: true,
        captured_at: new Date().toISOString(),
        citizen_description: description.trim() || null,
        citizen_category: category,
        imageBlob: photoBlob,
        imageSizeBytes: photoBlob.size,
      });
      await refreshOutbox();

      if (typeof navigator === "undefined" || navigator.onLine) {
        await runSync(true);
        setStatusNotice(
          "Photograph received by server — awaiting field responder acknowledgement."
        );
      } else {
        setStatusNotice(t("visual.savedOffline"));
      }
      setDescription("");
      setPhotoBlob(null);
      if (photoPreviewUrl) URL.revokeObjectURL(photoPreviewUrl);
      setPhotoPreviewUrl(null);
    } catch (err) {
      setPhotoError(
        err instanceof OfflineStorageExhaustedError
          ? err.message
          : "Unable to save photograph locally on this device."
      );
    } finally {
      setSubmitting(false);
    }
  }

  const pendingPhotos = outbox.filter(
    (i) => i.status === "pending" || i.status === "failed" || i.status === "syncing"
  ).length;

  return (
    <div className="space-y-5">
      {/* Offline Photo Outbox Strip */}
      {outbox.length > 0 && (
        <div className="rounded-2xl border border-sepal-rule bg-canvas-ground p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <CloudOff className="h-4 w-4 text-sepal-ink" />
              <span className="text-xs font-semibold text-ink-primary">
                {t("visual.queueTitle")} ({pendingPhotos} waiting)
              </span>
            </div>
            <div className="flex gap-2">
              <PrimaryButton
                type="button"
                disabled={syncing}
                onClick={() => void runSync(true)}
                className="min-h-[38px] px-3 text-xs"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${syncing ? "animate-spin" : ""}`} />
                {t("citizen.syncNow")}
              </PrimaryButton>
              {outbox.some((i) => i.status === "submitted") && (
                <SecondaryButton
                  type="button"
                  onClick={() => void clearSubmittedVisualOutboxItems().then(refreshOutbox)}
                  className="min-h-[38px] px-3 text-xs"
                >
                  Clear Sent
                </SecondaryButton>
              )}
            </div>
          </div>
          <div className="mt-2.5 divide-y divide-canvas-border border-t border-canvas-border">
            {outbox.slice(0, 4).map((item) => (
              <div
                key={item.idempotencyKey}
                className="flex items-center justify-between gap-2 py-2 text-xs"
              >
                <span className="truncate text-ink-primary">
                  {(item.payload.citizen_category ?? "photo").replace(/_/g, " ")} ·{" "}
                  <span className="font-mono text-ink-muted">
                    {Math.round(item.payload.imageSizeBytes / 1024)} KB
                  </span>
                </span>
                <span
                  className={`rounded-full px-2 py-0.5 font-semibold ${
                    item.deliveryStage === "acknowledged"
                      ? "bg-signal-verifiedBg text-signal-verified"
                      : item.deliveryStage === "server_received"
                        ? "bg-sepal-soft text-sepal-ink"
                        : item.deliveryStage === "permanent_failure" ||
                            item.deliveryStage === "conflict"
                          ? "bg-signal-criticalBg text-signal-critical"
                          : "bg-signal-amberBg text-signal-amber"
                  }`}
                >
                  {visualStageLabel(item.deliveryStage)}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      <form onSubmit={handleSubmit} className="space-y-5">
        {/* 1. Camera / Photo Capture */}
        <div>
          <label
            htmlFor="visual-photo-input"
            className="flex min-h-[120px] cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-sepal-rule bg-canvas-ground p-5 text-center transition-colors hover:bg-sepal-soft/50"
          >
            <Camera className="h-7 w-7 text-sepal-ink" />
            <span className="text-sm font-semibold text-ink-primary">{t("visual.takePhoto")}</span>
            <span className="text-xs text-ink-secondary">
              JPEG, PNG, WebP · Auto-compressed · EXIF metadata stripped for privacy
            </span>
            <input
              id="visual-photo-input"
              type="file"
              accept="image/jpeg,image/png,image/webp"
              capture="environment"
              onChange={(e) => void handleFileSelect(e)}
              className="sr-only"
            />
          </label>
          {photoPreviewUrl && photoBlob && (
            <div className="mt-3 flex items-center gap-3 rounded-xl border border-canvas-border bg-white p-3">
              <img
                src={photoPreviewUrl}
                alt="Incident photograph preview"
                className="h-20 w-24 rounded-lg object-cover"
              />
              <div className="min-w-0 flex-1 text-xs">
                <p className="font-semibold text-signal-verified">{t("visual.photoSelected")}</p>
                <p className="mt-0.5 font-mono tabular-nums text-ink-muted">
                  Compressed: {Math.round(photoBlob.size / 1024)} KB
                </p>
              </div>
            </div>
          )}
          {photoError && (
            <p role="alert" className="mt-2 text-xs font-semibold text-signal-critical">
              {photoError}
            </p>
          )}
        </div>

        {/* 2. Explicit GPS Location Permission */}
        <div className="rounded-2xl border border-canvas-border bg-canvas-ground p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <p className="text-sm font-semibold text-ink-primary">{t("visual.captureGps")}</p>
              <p className="text-xs text-ink-secondary">{t("visual.gpsRequired")}</p>
            </div>
            <SecondaryButton
              type="button"
              disabled={gpsLoading}
              onClick={handleRequestGps}
              className="min-h-[44px] px-3.5 text-xs"
            >
              <Crosshair className="h-4 w-4 text-sepal-ink" />
              {gpsLoading ? "Locating..." : t("visual.captureGps")}
            </SecondaryButton>
          </div>

          {/* Explicit nearest-village coordinate confirmation fallback */}
          <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-canvas-border pt-3">
            <select
              aria-label="Fallback nearest village"
              value={fallbackSettlement}
              onChange={(e) => setFallbackSettlement(e.target.value)}
              className="min-h-[42px] flex-1 rounded-xl border border-canvas-border bg-white px-3 text-xs text-ink-primary"
            >
              {settlements.map((s) => (
                <option key={s.code} value={s.code}>
                  {s.name} ({s.valley})
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={handleUseVillageCoords}
              className="btn-press min-h-[42px] rounded-xl border border-canvas-border bg-white px-3 text-xs font-semibold text-ink-primary hover:bg-sepal-soft"
            >
              Use Village Location (±500m)
            </button>
          </div>

          {gpsPermitted && latitude !== null && longitude !== null && (
            <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
              <span className="inline-flex items-center gap-1 rounded-full bg-signal-verifiedBg px-2.5 py-1 font-semibold text-signal-verified">
                <CheckCircle2 className="h-3.5 w-3.5" />
                {t("visual.gpsCaptured")}
              </span>
              <span className="font-mono tabular-nums text-ink-primary">
                {latitude.toFixed(4)}°N, {longitude.toFixed(4)}°E
              </span>
              {gpsAccuracy !== null && (
                <span
                  className={`rounded-full px-2 py-0.5 font-mono text-[11px] font-semibold ${
                    gpsAccuracy > 250
                      ? "bg-signal-amberBg text-signal-amber"
                      : "bg-sepal-soft text-sepal-ink"
                  }`}
                >
                  ±{gpsAccuracy}m
                </span>
              )}
              {gpsAccuracy !== null && gpsAccuracy > 250 && (
                <p className="w-full text-[11px] text-signal-amber">{t("visual.gpsLowAccuracy")}</p>
              )}
            </div>
          )}
          {gpsError && (
            <p role="alert" className="mt-2 text-xs font-semibold text-signal-critical">
              {gpsError}
            </p>
          )}
        </div>

        {/* 3. Optional Hazard Category + Voice-Enabled Description */}
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label
              htmlFor="visual-category"
              className="block text-sm font-semibold text-ink-primary"
            >
              {t("visual.categoryLabel")}
            </label>
            <select
              id="visual-category"
              value={category}
              onChange={(e) => setCategory(e.target.value as VisualIncidentCategory)}
              className="mt-1.5 min-h-[48px] w-full rounded-xl border border-canvas-border bg-white px-3.5 text-sm text-ink-primary"
            >
              {VISUAL_CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {t(`visual.categories.${c}`)}
                </option>
              ))}
            </select>
          </div>
          <div>
            <div className="flex items-center justify-between gap-2">
              <label htmlFor="visual-desc" className="block text-sm font-semibold text-ink-primary">
                {t("visual.descLabel")}
              </label>
              <VoiceMicButton
                onTranscript={(spoken) =>
                  setDescription((prev) => (prev.trim() ? `${prev.trim()} ${spoken}` : spoken))
                }
              />
            </div>
            <input
              id="visual-desc"
              type="text"
              maxLength={400}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Landmark, vehicles stuck, visible damage..."
              className="mt-1.5 min-h-[48px] w-full rounded-xl border border-canvas-border bg-white px-3.5 text-sm text-ink-primary"
            />
          </div>
        </div>

        {statusNotice && (
          <p
            role="status"
            className="rounded-xl border border-signal-verifiedBorder bg-signal-verifiedBg px-4 py-3 text-xs font-semibold text-signal-verified"
          >
            {statusNotice}
          </p>
        )}

        <PrimaryButton type="submit" disabled={submitting} className="min-h-[52px] w-full">
          <Upload className="h-4 w-4" />
          {submitting ? "Uploading & Assessing..." : t("visual.submitPhoto")}
        </PrimaryButton>
      </form>

      {/* Instant Honest Assessment Feedback Card */}
      {lastResult && (
        <div className="rounded-2xl border border-canvas-border bg-canvas-ground p-4 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 font-semibold text-ink-primary">
              <ShieldAlert className="h-4 w-4 text-sepal-ink" />
              Provisional Assessment ({lastResult.criticality.priority_level} ·{" "}
              <span className="font-mono tabular-nums">{lastResult.criticality.score}/100</span>)
            </span>
            <span className="rounded-full bg-signal-amberBg px-2.5 py-0.5 font-semibold text-signal-amber">
              Unverified · Awaiting Responder Review
            </span>
          </div>
          <p className="mt-2 text-ink-secondary">
            {lastResult.classification.abstained
              ? lastResult.classification.uncertainty_reason
              : `AI Advisory: ${lastResult.classification.predicted_category.replace(/_/g, " ")} (${Math.round(lastResult.classification.confidence * 100)}% confidence)`}
          </p>
          {lastResult.geospatial_assessment.nearest_road_segment_name && (
            <p className="mt-1 text-ink-secondary">
              Nearest corridor:{" "}
              <strong className="text-ink-primary">
                {lastResult.geospatial_assessment.nearest_road_segment_name}
              </strong>
            </p>
          )}
          {lastResult.is_probable_duplicate && (
            <p className="mt-1.5 flex items-center gap-1 font-semibold text-signal-amber">
              <AlertTriangle className="h-3.5 w-3.5" />
              Linked to an existing nearby incident report.
            </p>
          )}
        </div>
      )}
    </div>
  );
}
