import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  CheckCircle2,
  Download,
  HardDrive,
  HeartPulse,
  MapPin,
  PhoneCall,
  RefreshCw,
  Trash2,
} from "lucide-react";

import { PrimaryButton, SecondaryButton } from "@/components/ui/Primitives";
import { fetchDistrictOfflinePack } from "@/lib/api";
import {
  OfflineStorageExhaustedError,
  cacheOfflineMapTiles,
  checkStorageQuota,
  clearOfflineTileCache,
  deleteDistrictOfflinePack,
  readDistrictOfflinePack,
  saveDistrictOfflinePack,
  type DistrictOfflinePackRecord,
  type StorageQuotaInfo,
} from "@/lib/offlineOutbox";

interface OfflinePackPanelProps {
  districtCode: string;
}

function formatBytes(bytes: number): string {
  if (bytes <= 0) return "0 KB";
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function packAgeHours(iso: string): number {
  const diffMs = Date.now() - new Date(iso).getTime();
  return Math.max(0, Math.round(diffMs / (1000 * 60 * 60)));
}

export function OfflinePackPanel({ districtCode }: OfflinePackPanelProps) {
  const { t } = useTranslation();
  const [pack, setPack] = useState<DistrictOfflinePackRecord | null>(null);
  const [quota, setQuota] = useState<StorageQuotaInfo | null>(null);
  const [downloading, setDownloading] = useState(false);
  const [tileProgress, setTileProgress] = useState<{ done: number; total: number } | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);

  const loadState = useCallback(async () => {
    const [saved, q] = await Promise.all([
      readDistrictOfflinePack(districtCode).catch(() => null),
      checkStorageQuota(),
    ]);
    setPack(saved);
    setQuota(q);
  }, [districtCode]);

  useEffect(() => {
    void loadState();
  }, [loadState]);

  async function handleDownloadPack() {
    setDownloading(true);
    setErrorMsg(null);
    setTileProgress(null);
    try {
      const payload = await fetchDistrictOfflinePack(districtCode);
      const urls = payload.map_tile_manifest.tile_urls;
      setTileProgress({ done: 0, total: urls.length });
      const tileResult = await cacheOfflineMapTiles(
        payload.map_tile_manifest.cache_name,
        urls,
        (done, total) => setTileProgress({ done, total })
      );

      const serializedSize = new Blob([JSON.stringify(payload)]).size;
      const record: DistrictOfflinePackRecord = {
        districtCode,
        packVersion: payload.pack_version,
        packSha256: payload.pack_sha256,
        downloadedAt: new Date().toISOString(),
        generatedAt: payload.generated_at,
        tilesCachedCount: tileResult.cached,
        estimatedSizeBytes: serializedSize + tileResult.cached * 18_000,
        payload,
      };
      await saveDistrictOfflinePack(record);
      await loadState();
    } catch (err) {
      if (err instanceof OfflineStorageExhaustedError) {
        setErrorMsg(err.message);
      } else {
        setErrorMsg(
          err instanceof Error
            ? `Unable to download offline pack (${err.message}).`
            : "Unable to download offline pack right now."
        );
      }
    } finally {
      setDownloading(false);
      setTileProgress(null);
    }
  }

  async function handleClearPack() {
    setErrorMsg(null);
    const cacheName = pack?.payload.map_tile_manifest.cache_name ?? "frostline-topo-tiles-cache";
    await Promise.all([
      deleteDistrictOfflinePack(districtCode),
      clearOfflineTileCache(cacheName),
    ]);
    setExpanded(false);
    await loadState();
  }

  const ageH = pack ? packAgeHours(pack.downloadedAt) : null;
  const isStale = ageH !== null && ageH >= 24;

  return (
    <section
      aria-label="District Offline Pack"
      className="rounded-2xl border border-canvas-border bg-white p-5 shadow-instrument sm:p-6"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold text-ink-primary">
              {t("offlinePack.title")}
            </h2>
            {pack ? (
              <span
                className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                  isStale
                    ? "border-signal-amberBorder bg-signal-amberBg text-signal-amber"
                    : "border-signal-verifiedBorder bg-signal-verifiedBg text-signal-verified"
                }`}
              >
                <CheckCircle2 className="h-3 w-3" />
                {isStale
                  ? t("offlinePack.staleBadge", { hours: ageH })
                  : t("offlinePack.savedBadge")}
              </span>
            ) : (
              <span className="rounded-full border border-canvas-border bg-canvas-ground px-2.5 py-0.5 text-[11px] font-semibold text-ink-secondary">
                {t("offlinePack.notSaved")}
              </span>
            )}
          </div>
          <p className="mt-1 text-xs leading-relaxed text-ink-secondary">
            {t("offlinePack.desc")}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <PrimaryButton
            type="button"
            disabled={downloading}
            onClick={() => void handleDownloadPack()}
            className="min-h-[44px] px-4 text-xs"
          >
            {downloading ? (
              <RefreshCw className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Download className="h-3.5 w-3.5" />
            )}
            {downloading
              ? tileProgress
                ? t("offlinePack.savingMaps", { done: tileProgress.done, total: tileProgress.total })
                : t("offlinePack.saving")
              : pack
                ? t("offlinePack.updateBtn")
                : t("offlinePack.saveBtn")}
          </PrimaryButton>
          {pack && (
            <SecondaryButton
              type="button"
              onClick={() => setExpanded((prev) => !prev)}
              className="min-h-[44px] px-3 text-xs"
            >
              {expanded ? t("offlinePack.hideBtn") : t("offlinePack.viewBtn")}
            </SecondaryButton>
          )}
        </div>
      </div>

      {errorMsg && (
        <p
          role="alert"
          className="mt-3 rounded-xl border border-signal-criticalBorder bg-signal-criticalBg px-3.5 py-2.5 text-xs font-medium text-signal-critical"
        >
          {errorMsg}
        </p>
      )}

      {pack && (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-canvas-border bg-canvas-ground px-3.5 py-2.5 text-xs text-ink-secondary">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span>
              <strong className="text-ink-primary">{pack.payload.settlements.length}</strong>{" "}
              {t("offlinePack.villages")}
            </span>
            <span>
              <strong className="text-ink-primary">{pack.payload.road_segments.length}</strong>{" "}
              {t("offlinePack.routes")}
            </span>
            {pack.tilesCachedCount > 0 && <span>{t("offlinePack.offlineMapSaved")}</span>}
            <span>
              {t("offlinePack.savedAt")}{" "}
              <span className="font-mono">{new Date(pack.downloadedAt).toLocaleString()}</span>
            </span>
          </div>
          <button
            type="button"
            onClick={() => void handleClearPack()}
            className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] font-semibold text-ink-secondary hover:bg-white hover:text-signal-critical"
          >
            <Trash2 className="h-3 w-3" />
            {t("offlinePack.removeBtn")}
          </button>
        </div>
      )}

      {quota?.supported && (
        <div className="mt-3 flex items-center gap-2 text-[11px] text-ink-muted">
          <HardDrive className="h-3.5 w-3.5 shrink-0 text-sepal-ink" />
          <span>
            {t("offlinePack.storageUsed", {
              used: formatBytes(quota.usageBytes),
              percent: quota.percentUsed,
            })}
            {quota.lowSpace ? t("offlinePack.storageLow") : ""}
          </span>
        </div>
      )}

      {pack && expanded && (
        <div className="mt-4 space-y-4 border-t border-canvas-border pt-4">
          {/* Verified Emergency Contacts */}
          <div>
            <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-sepal-ink">
              <PhoneCall className="h-3.5 w-3.5" />
              {t("offlinePack.helplines")}
            </h3>
            <div className="mt-2 grid gap-2 sm:grid-cols-2">
              {pack.payload.emergency_contacts.map((c) => (
                <a
                  key={c.phone}
                  href={`tel:${c.phone}`}
                  className="flex items-center justify-between rounded-xl border border-canvas-border bg-canvas-ground px-3.5 py-2.5 text-xs hover:border-[#0D0F0E]"
                >
                  <span className="font-medium text-ink-primary">{c.label}</span>
                  <span className="ml-2 shrink-0 rounded-md bg-[#0D0F0E] px-2 py-0.5 font-mono text-xs font-bold text-white">
                    {c.phone}
                  </span>
                </a>
              ))}
            </div>
          </div>

          {/* Hospitals & Coordination Hubs */}
          {pack.payload.emergency_facilities.length > 0 && (
            <div>
              <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-sepal-ink">
                <HeartPulse className="h-3.5 w-3.5" />
                {t("offlinePack.hospitals")}
              </h3>
              <div className="mt-2 space-y-2">
                {pack.payload.emergency_facilities.map((f) => (
                  <div
                    key={f.code}
                    className="rounded-xl border border-canvas-border bg-white p-3 text-xs"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-ink-primary">{f.name}</span>
                      <span className="font-mono text-[11px] text-ink-muted">
                        {f.elevation_m} m
                      </span>
                    </div>
                    <p className="mt-1 text-ink-secondary">{f.operational_note}</p>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Last-Known Mountain Passes & Weather Timestamps */}
          <div>
            <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-sepal-ink">
              <MapPin className="h-3.5 w-3.5" />
              {t("offlinePack.savedRoads")} ({new Date(pack.payload.generated_at).toLocaleString()})
            </h3>
            <div className="mt-2 grid gap-2 sm:grid-cols-2">
              {pack.payload.mountain_passes.map((p) => (
                <div
                  key={p.code}
                  className="flex items-center justify-between rounded-xl border border-canvas-border bg-canvas-ground px-3 py-2 text-xs"
                >
                  <div>
                    <p className="font-semibold text-ink-primary">{p.name}</p>
                    <p className="font-mono text-[10px] text-ink-muted">{p.elevation_m} m</p>
                  </div>
                  <span className="rounded-full border border-canvas-border bg-white px-2 py-0.5 text-[10px] font-semibold text-ink-secondary">
                    {p.operational_status === "open"
                      ? t("citizen.roadOpen")
                      : p.operational_status === "closed"
                        ? t("citizen.roadClosed")
                        : p.operational_status === "restricted"
                          ? t("citizen.roadCaution")
                          : t("citizen.roadChecking")}
                  </span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
