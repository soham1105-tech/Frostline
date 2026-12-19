import { openDB, type DBSchema, type IDBPDatabase } from "idb";
import type { DistrictOfflinePackPayload } from "@/lib/api";

export type OutboxItemStatus = "pending" | "syncing" | "submitted" | "failed" | "conflict";

/**
 * Explicit end-to-end delivery lifecycle.
 * Never displays an SOS or report as delivered/acknowledged until server/control-centre confirms.
 */
export type DeliveryStage =
  | "local_only"
  | "queued"
  | "synchronising"
  | "server_received"
  | "acknowledged"
  | "permanent_failure"
  | "conflict";

export interface OfflineReportPayload {
  district_code: string;
  settlement_code: string | null;
  category: string;
  severity: string;
  title: string;
  description: string;
  latitude: number;
  longitude: number;
  client_created_at: string;
}

export interface OutboxItem {
  idempotencyKey: string;
  payload: OfflineReportPayload;
  status: OutboxItemStatus;
  deliveryStage: DeliveryStage;
  permanentFailure?: boolean;
  retryCount: number;
  nextRetryAt: number;
  lastError: string | null;
  serverReportId: string | null;
  idempotentReplay: boolean;
  acknowledgedAt?: number | null;
  createdAt: number;
  updatedAt: number;
}

export interface CachedRecord<T = unknown> {
  key: string;
  data: T;
  cachedAt: string;
}

export interface OfflineVisualReportPayload {
  district_code: string;
  settlement_code: string | null;
  latitude: number;
  longitude: number;
  gps_accuracy_m: number | null;
  gps_permission_granted: boolean;
  captured_at: string;
  citizen_description: string | null;
  citizen_category: string | null;
  imageBlob: Blob;
  imageSizeBytes: number;
}

export interface VisualOutboxItem {
  idempotencyKey: string;
  payload: OfflineVisualReportPayload;
  status: OutboxItemStatus;
  deliveryStage: DeliveryStage;
  permanentFailure?: boolean;
  retryCount: number;
  nextRetryAt: number;
  lastError: string | null;
  serverReportId: string | null;
  idempotentReplay: boolean;
  acknowledgedAt?: number | null;
  createdAt: number;
  updatedAt: number;
}

export interface DistrictOfflinePackRecord {
  districtCode: string;
  packVersion: string;
  packSha256: string;
  downloadedAt: string;
  generatedAt: string;
  tilesCachedCount: number;
  estimatedSizeBytes: number;
  payload: DistrictOfflinePackPayload;
}

export class OfflineStorageExhaustedError extends Error {
  constructor(
    message = "Device offline storage is full. Clear synced reports or cached map tiles to free space."
  ) {
    super(message);
    this.name = "OfflineStorageExhaustedError";
  }
}

interface FrostlineOfflineDB extends DBSchema {
  outbox: {
    key: string;
    value: OutboxItem;
    indexes: { "by-status": OutboxItemStatus };
  };
  visual_outbox: {
    key: string;
    value: VisualOutboxItem;
    indexes: { "by-status": OutboxItemStatus };
  };
  cache: {
    key: string;
    value: CachedRecord;
  };
  offline_packs: {
    key: string;
    value: DistrictOfflinePackRecord;
  };
}

const DB_NAME = "frostline_offline_v1";
const DB_VERSION = 3;
const BASE_BACKOFF_MS = 2000;
const MAX_BACKOFF_MS = 300_000;
const LEASE_TTL_MS = 45_000;
const SYNC_CHANNEL_NAME = "frostline-offline-sync";
const TAB_INSTANCE_ID = `tab-${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;

let dbPromise: Promise<IDBPDatabase<FrostlineOfflineDB>> | null = null;
const inMemoryLeases = new Map<string, { owner: string; expiresAt: number }>();

export function resetOfflineDbForTests(): void {
  dbPromise = null;
  inMemoryLeases.clear();
}

function isQuotaError(err: unknown): boolean {
  if (!err || typeof err !== "object") return false;
  const e = err as { name?: string; code?: number; message?: string };
  return (
    e.name === "QuotaExceededError" ||
    e.name === "NS_ERROR_DOM_QUOTA_REACHED" ||
    e.code === 22 ||
    e.code === 1014 ||
    (typeof e.message === "string" && e.message.toLowerCase().includes("quota"))
  );
}

async function safeDbPut<StoreName extends "outbox" | "visual_outbox" | "cache" | "offline_packs">(
  db: IDBPDatabase<FrostlineOfflineDB>,
  store: StoreName,
  value: FrostlineOfflineDB[StoreName]["value"]
): Promise<void> {
  try {
    await db.put(store, value);
  } catch (err) {
    if (isQuotaError(err)) {
      throw new OfflineStorageExhaustedError();
    }
    throw err;
  }
}

function deriveDeliveryStage(
  item: Pick<OutboxItem, "status" | "deliveryStage" | "permanentFailure" | "acknowledgedAt">
): DeliveryStage {
  if (item.deliveryStage) return item.deliveryStage;
  if (item.acknowledgedAt) return "acknowledged";
  if (item.status === "submitted") return "server_received";
  if (item.status === "syncing") return "synchronising";
  if (item.status === "conflict") return "conflict";
  if (item.permanentFailure) return "permanent_failure";
  const online = typeof navigator === "undefined" ? true : navigator.onLine;
  return online ? "queued" : "local_only";
}

function normalizeOutboxItem<T extends OutboxItem | VisualOutboxItem>(item: T): T {
  return {
    ...item,
    deliveryStage: deriveDeliveryStage(item),
  };
}

export function getOfflineDb(): Promise<IDBPDatabase<FrostlineOfflineDB>> {
  if (!dbPromise) {
    dbPromise = openDB<FrostlineOfflineDB>(DB_NAME, DB_VERSION, {
      upgrade(db) {
        if (!db.objectStoreNames.contains("outbox")) {
          const store = db.createObjectStore("outbox", { keyPath: "idempotencyKey" });
          store.createIndex("by-status", "status");
        }
        if (!db.objectStoreNames.contains("visual_outbox")) {
          const vStore = db.createObjectStore("visual_outbox", { keyPath: "idempotencyKey" });
          vStore.createIndex("by-status", "status");
        }
        if (!db.objectStoreNames.contains("cache")) {
          db.createObjectStore("cache", { keyPath: "key" });
        }
        if (!db.objectStoreNames.contains("offline_packs")) {
          db.createObjectStore("offline_packs", { keyPath: "districtCode" });
        }
      },
    });
  }
  return dbPromise;
}

export function computeBackoffMs(retryCount: number): number {
  return Math.min(MAX_BACKOFF_MS, BASE_BACKOFF_MS * Math.pow(2, Math.max(0, retryCount - 1)));
}

export function computeBackoffWithJitterMs(
  retryCount: number,
  rng: () => number = Math.random
): number {
  const base = computeBackoffMs(retryCount);
  const jitter = base * 0.25 * Math.max(0, Math.min(1, rng()));
  return Math.min(MAX_BACKOFF_MS, Math.round(base + jitter));
}

export type HttpFailureClass = "conflict" | "permanent" | "retryable";

export function classifyHttpFailure(httpStatus: number): HttpFailureClass {
  if (httpStatus === 409) return "conflict";
  if (
    httpStatus === 400 ||
    httpStatus === 403 ||
    httpStatus === 404 ||
    httpStatus === 413 ||
    httpStatus === 415 ||
    httpStatus === 422
  ) {
    return "permanent";
  }
  return "retryable";
}

export function generateIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `fl-${Date.now()}-${Math.random().toString(36).slice(2, 11)}`;
}

export function broadcastOfflineStateChanged(): void {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent("frostline:offline-queue-changed"));
  }
  if (typeof BroadcastChannel !== "undefined") {
    try {
      const ch = new BroadcastChannel(SYNC_CHANNEL_NAME);
      ch.postMessage({ type: "queue_changed", ts: Date.now() });
      ch.close();
    } catch {
      // Ignore BroadcastChannel restriction in private browsing
    }
  }
}

export function subscribeOfflineStateChanged(callback: () => void): () => void {
  const onCustom = () => callback();
  if (typeof window !== "undefined") {
    window.addEventListener("frostline:offline-queue-changed", onCustom);
  }
  let ch: BroadcastChannel | null = null;
  if (typeof BroadcastChannel !== "undefined") {
    try {
      ch = new BroadcastChannel(SYNC_CHANNEL_NAME);
      ch.onmessage = () => callback();
    } catch {
      ch = null;
    }
  }
  return () => {
    if (typeof window !== "undefined") {
      window.removeEventListener("frostline:offline-queue-changed", onCustom);
    }
    ch?.close();
  };
}

export async function requestBackgroundSync(tag = "frostline-outbox-sync"): Promise<boolean> {
  if (typeof navigator === "undefined" || !("serviceWorker" in navigator)) {
    return false;
  }
  try {
    const reg = await navigator.serviceWorker.ready;
    const syncManager = (reg as ServiceWorkerRegistration & {
      sync?: { register: (t: string) => Promise<void> };
    }).sync;
    if (syncManager && typeof syncManager.register === "function") {
      await syncManager.register(tag);
      return true;
    }
  } catch {
    // Graceful foreground fallback on browsers without Background Sync API
  }
  return false;
}

/**
 * Multi-tab synchronization lock preventing two browser tabs from draining the same queue.
 * Uses Web Locks API when available, with a TTL-bounded localStorage + in-memory lease fallback.
 */
async function withMultiTabSyncLock<T>(
  lockName: string,
  fn: () => Promise<T>,
  tabId = TAB_INSTANCE_ID
): Promise<{ acquired: boolean; value?: T }> {
  const navLocks =
    typeof navigator !== "undefined"
      ? (navigator as Navigator & {
          locks?: {
            request: (
              name: string,
              opts: { ifAvailable: boolean },
              cb: (lock: unknown) => Promise<T | undefined>
            ) => Promise<T | undefined>;
          };
        }).locks
      : undefined;

  if (navLocks && typeof navLocks.request === "function" && tabId === TAB_INSTANCE_ID) {
    let ran = false;
    const res = await navLocks.request(lockName, { ifAvailable: true }, async (lock) => {
      if (!lock) return undefined;
      ran = true;
      return await fn();
    });
    return ran ? { acquired: true, value: res } : { acquired: false };
  }

  const storageKey = `frostline_sync_lease:${lockName}`;
  const now = Date.now();
  const activeMem = inMemoryLeases.get(lockName);
  if (activeMem && activeMem.expiresAt > now && activeMem.owner !== tabId) {
    return { acquired: false };
  }

  if (typeof localStorage !== "undefined") {
    try {
      const existingRaw = localStorage.getItem(storageKey);
      if (existingRaw) {
        const existing = JSON.parse(existingRaw) as { owner?: string; expiresAt?: number };
        if (existing.expiresAt && existing.expiresAt > now && existing.owner !== tabId) {
          return { acquired: false };
        }
      }
      localStorage.setItem(storageKey, JSON.stringify({ owner: tabId, expiresAt: now + LEASE_TTL_MS }));
    } catch {
      // Ignore storage restriction; in-memory lock still protects same-tab concurrency
    }
  }

  inMemoryLeases.set(lockName, { owner: tabId, expiresAt: now + LEASE_TTL_MS });
  try {
    const value = await fn();
    return { acquired: true, value };
  } finally {
    const cur = inMemoryLeases.get(lockName);
    if (cur?.owner === tabId) {
      inMemoryLeases.delete(lockName);
    }
    if (typeof localStorage !== "undefined") {
      try {
        const existingRaw = localStorage.getItem(storageKey);
        if (existingRaw) {
          const existing = JSON.parse(existingRaw) as { owner?: string };
          if (existing.owner === tabId) {
            localStorage.removeItem(storageKey);
          }
        }
      } catch {
        // Ignore cleanup errors
      }
    }
  }
}

export async function enqueueOfflineReport(
  payload: Omit<OfflineReportPayload, "client_created_at">,
  idempotencyKey?: string,
  options?: { isOnline?: boolean }
): Promise<OutboxItem> {
  const db = await getOfflineDb();
  const now = Date.now();
  const key = idempotencyKey ?? generateIdempotencyKey();
  const online =
    options?.isOnline !== undefined
      ? options.isOnline
      : typeof navigator === "undefined"
        ? true
        : navigator.onLine;

  const item: OutboxItem = {
    idempotencyKey: key,
    payload: {
      ...payload,
      client_created_at: new Date(now).toISOString(),
    },
    status: "pending",
    deliveryStage: online ? "queued" : "local_only",
    permanentFailure: false,
    retryCount: 0,
    nextRetryAt: now,
    lastError: null,
    serverReportId: null,
    idempotentReplay: false,
    acknowledgedAt: null,
    createdAt: now,
    updatedAt: now,
  };
  await safeDbPut(db, "outbox", item);
  broadcastOfflineStateChanged();
  void requestBackgroundSync("frostline-outbox-sync");
  return item;
}

export async function listOutboxItems(): Promise<OutboxItem[]> {
  const db = await getOfflineDb();
  const all = await db.getAll("outbox");
  return all.map(normalizeOutboxItem).sort((a, b) => b.createdAt - a.createdAt);
}

/** On startup/restart, recover any uploads interrupted mid-flight back to queued/local_only. */
export async function recoverInterruptedOutboxItems(): Promise<number> {
  const db = await getOfflineDb();
  const all = await db.getAll("outbox");
  const online = typeof navigator === "undefined" ? true : navigator.onLine;
  let recovered = 0;
  for (const item of all) {
    if (item.status === "syncing") {
      await safeDbPut(db, "outbox", {
        ...item,
        status: "pending",
        deliveryStage: online ? "queued" : "local_only",
        nextRetryAt: Date.now(),
        updatedAt: Date.now(),
      });
      recovered += 1;
    }
  }
  if (recovered > 0) broadcastOfflineStateChanged();
  return recovered;
}

export interface SubmitOutboxResult {
  ok: boolean;
  status: number;
  reportId?: string;
  idempotentReplay?: boolean;
  errorMessage?: string;
}

export interface SyncOutboxSummary {
  submitted: number;
  failed: number;
  permanentFailures: number;
  conflicts: number;
  skippedLocked: boolean;
}

export async function syncOutbox(
  submitFn: (payload: OfflineReportPayload, idempotencyKey: string) => Promise<SubmitOutboxResult>,
  options?: { forceRetry?: boolean; nowMs?: number; tabId?: string; jitterRng?: () => number }
): Promise<SyncOutboxSummary> {
  const lockOutcome = await withMultiTabSyncLock(
    "frostline-community-outbox",
    async () => {
      const db = await getOfflineDb();
      const now = options?.nowMs ?? Date.now();
      const forceRetry = options?.forceRetry ?? false;

      const items = (await db.getAll("outbox")).map(normalizeOutboxItem);
      let submitted = 0;
      let failed = 0;
      let permanentFailures = 0;
      let conflicts = 0;

      for (const item of items) {
        if (
          item.status === "submitted" ||
          item.status === "conflict" ||
          item.permanentFailure ||
          item.deliveryStage === "permanent_failure"
        ) {
          continue;
        }
        if (!forceRetry && item.status === "failed" && item.nextRetryAt > now) continue;

        await safeDbPut(db, "outbox", {
          ...item,
          status: "syncing",
          deliveryStage: "synchronising",
          updatedAt: now,
        });

        try {
          const res = await submitFn(item.payload, item.idempotencyKey);
          if (res.ok) {
            await safeDbPut(db, "outbox", {
              ...item,
              status: "submitted",
              deliveryStage: "server_received",
              permanentFailure: false,
              serverReportId: res.reportId ?? null,
              idempotentReplay: Boolean(res.idempotentReplay),
              lastError: null,
              updatedAt: Date.now(),
            });
            submitted += 1;
          } else {
            const failureClass = classifyHttpFailure(res.status);
            if (failureClass === "conflict") {
              await safeDbPut(db, "outbox", {
                ...item,
                status: "conflict",
                deliveryStage: "conflict",
                lastError:
                  res.errorMessage ?? "Server conflict detected — server update preserved.",
                updatedAt: Date.now(),
              });
              conflicts += 1;
            } else if (failureClass === "permanent") {
              await safeDbPut(db, "outbox", {
                ...item,
                status: "failed",
                deliveryStage: "permanent_failure",
                permanentFailure: true,
                lastError:
                  res.errorMessage ??
                  `Permanent validation/permission error (HTTP ${res.status}).`,
                updatedAt: Date.now(),
              });
              permanentFailures += 1;
            } else {
              const nextRetry = item.retryCount + 1;
              await safeDbPut(db, "outbox", {
                ...item,
                status: "failed",
                deliveryStage: "queued",
                permanentFailure: false,
                retryCount: nextRetry,
                nextRetryAt: now + computeBackoffWithJitterMs(nextRetry, options?.jitterRng),
                lastError: res.errorMessage ?? `HTTP ${res.status}`,
                updatedAt: Date.now(),
              });
              failed += 1;
            }
          }
        } catch (err) {
          const nextRetry = item.retryCount + 1;
          const online = typeof navigator === "undefined" ? true : navigator.onLine;
          await safeDbPut(db, "outbox", {
            ...item,
            status: "failed",
            deliveryStage: online ? "queued" : "local_only",
            permanentFailure: false,
            retryCount: nextRetry,
            nextRetryAt: now + computeBackoffWithJitterMs(nextRetry, options?.jitterRng),
            lastError: err instanceof Error ? err.message : "Network unavailable",
            updatedAt: Date.now(),
          });
          failed += 1;
        }
      }

      broadcastOfflineStateChanged();
      return { submitted, failed, permanentFailures, conflicts, skippedLocked: false };
    },
    options?.tabId
  );

  if (!lockOutcome.acquired || !lockOutcome.value) {
    return {
      submitted: 0,
      failed: 0,
      permanentFailures: 0,
      conflicts: 0,
      skippedLocked: true,
    };
  }
  return lockOutcome.value;
}

/**
 * Upgrades SERVER_RECEIVED items to ACKNOWLEDGED strictly when confirmed by server verification.
 */
export async function reconcileOutboxAcknowledgements(
  serverReports: Array<{ id: string; verification_status: string }>
): Promise<number> {
  const ackIds = new Set(
    serverReports
      .filter((r) => r.verification_status === "responder_verified")
      .map((r) => r.id)
  );
  if (ackIds.size === 0) return 0;

  const db = await getOfflineDb();
  const all = (await db.getAll("outbox")).map(normalizeOutboxItem);
  let upgraded = 0;
  for (const item of all) {
    if (
      item.serverReportId &&
      ackIds.has(item.serverReportId) &&
      item.deliveryStage !== "acknowledged"
    ) {
      await safeDbPut(db, "outbox", {
        ...item,
        deliveryStage: "acknowledged",
        acknowledgedAt: Date.now(),
        updatedAt: Date.now(),
      });
      upgraded += 1;
    }
  }
  if (upgraded > 0) broadcastOfflineStateChanged();
  return upgraded;
}

export async function clearSubmittedOutboxItems(): Promise<void> {
  const db = await getOfflineDb();
  const all = await db.getAll("outbox");
  for (const item of all) {
    if (item.status === "submitted") {
      await db.delete("outbox", item.idempotencyKey);
    }
  }
  broadcastOfflineStateChanged();
}

export async function writeOfflineCache<T>(key: string, data: T): Promise<void> {
  const db = await getOfflineDb();
  await safeDbPut(db, "cache", { key, data, cachedAt: new Date().toISOString() });
}

export async function readOfflineCache<T>(key: string): Promise<CachedRecord<T> | null> {
  const db = await getOfflineDb();
  const rec = await db.get("cache", key);
  return (rec as CachedRecord<T> | undefined) ?? null;
}

export async function compressImageForUpload(
  file: File,
  maxDimensionPx = 1400,
  quality = 0.8
): Promise<Blob> {
  if (typeof document === "undefined" || typeof createImageBitmap === "undefined") {
    return file;
  }
  try {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, maxDimensionPx / Math.max(bitmap.width, bitmap.height));
    const width = Math.max(32, Math.round(bitmap.width * scale));
    const height = Math.max(32, Math.round(bitmap.height * scale));

    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) {
      bitmap.close();
      return file;
    }
    ctx.drawImage(bitmap, 0, 0, width, height);
    bitmap.close();

    const compressed = await new Promise<Blob | null>((resolve) =>
      canvas.toBlob((blob) => resolve(blob), "image/jpeg", quality)
    );
    return compressed ?? file;
  } catch {
    return file;
  }
}

export async function enqueueOfflineVisualReport(
  payload: OfflineVisualReportPayload,
  idempotencyKey?: string,
  options?: { isOnline?: boolean }
): Promise<VisualOutboxItem> {
  const db = await getOfflineDb();
  const now = Date.now();
  const key = idempotencyKey ?? generateIdempotencyKey();
  const online =
    options?.isOnline !== undefined
      ? options.isOnline
      : typeof navigator === "undefined"
        ? true
        : navigator.onLine;

  const item: VisualOutboxItem = {
    idempotencyKey: key,
    payload,
    status: "pending",
    deliveryStage: online ? "queued" : "local_only",
    permanentFailure: false,
    retryCount: 0,
    nextRetryAt: now,
    lastError: null,
    serverReportId: null,
    idempotentReplay: false,
    acknowledgedAt: null,
    createdAt: now,
    updatedAt: now,
  };
  await safeDbPut(db, "visual_outbox", item);
  broadcastOfflineStateChanged();
  void requestBackgroundSync("frostline-visual-outbox-sync");
  return item;
}

export async function listVisualOutboxItems(): Promise<VisualOutboxItem[]> {
  const db = await getOfflineDb();
  const all = await db.getAll("visual_outbox");
  return all.map(normalizeOutboxItem).sort((a, b) => b.createdAt - a.createdAt);
}

export async function recoverInterruptedVisualOutboxItems(): Promise<number> {
  const db = await getOfflineDb();
  const all = await db.getAll("visual_outbox");
  const online = typeof navigator === "undefined" ? true : navigator.onLine;
  let recovered = 0;
  for (const item of all) {
    if (item.status === "syncing") {
      await safeDbPut(db, "visual_outbox", {
        ...item,
        status: "pending",
        deliveryStage: online ? "queued" : "local_only",
        nextRetryAt: Date.now(),
        updatedAt: Date.now(),
      });
      recovered += 1;
    }
  }
  if (recovered > 0) broadcastOfflineStateChanged();
  return recovered;
}

export async function syncVisualOutbox(
  submitFn: (
    payload: OfflineVisualReportPayload,
    idempotencyKey: string
  ) => Promise<SubmitOutboxResult>,
  options?: { forceRetry?: boolean; nowMs?: number; tabId?: string; jitterRng?: () => number }
): Promise<SyncOutboxSummary> {
  const lockOutcome = await withMultiTabSyncLock(
    "frostline-visual-outbox",
    async () => {
      const db = await getOfflineDb();
      const now = options?.nowMs ?? Date.now();
      const forceRetry = options?.forceRetry ?? false;

      const items = (await db.getAll("visual_outbox")).map(normalizeOutboxItem);
      let submitted = 0;
      let failed = 0;
      let permanentFailures = 0;
      let conflicts = 0;

      for (const item of items) {
        if (
          item.status === "submitted" ||
          item.status === "conflict" ||
          item.permanentFailure ||
          item.deliveryStage === "permanent_failure"
        ) {
          continue;
        }
        if (!forceRetry && item.nextRetryAt > now) continue;

        const syncingItem: VisualOutboxItem = {
          ...item,
          status: "syncing",
          deliveryStage: "synchronising",
          updatedAt: Date.now(),
        };
        await safeDbPut(db, "visual_outbox", syncingItem);

        try {
          const result = await submitFn(item.payload, item.idempotencyKey);
          if (result.ok) {
            await safeDbPut(db, "visual_outbox", {
              ...syncingItem,
              status: "submitted",
              deliveryStage: "server_received",
              permanentFailure: false,
              serverReportId: result.reportId ?? null,
              idempotentReplay: Boolean(result.idempotentReplay),
              lastError: null,
              updatedAt: Date.now(),
            });
            submitted += 1;
          } else {
            const failureClass = classifyHttpFailure(result.status);
            if (failureClass === "conflict") {
              await safeDbPut(db, "visual_outbox", {
                ...syncingItem,
                status: "conflict",
                deliveryStage: "conflict",
                lastError: result.errorMessage ?? `Server conflict (${result.status})`,
                updatedAt: Date.now(),
              });
              conflicts += 1;
            } else if (failureClass === "permanent") {
              await safeDbPut(db, "visual_outbox", {
                ...syncingItem,
                status: "failed",
                deliveryStage: "permanent_failure",
                permanentFailure: true,
                lastError:
                  result.errorMessage ?? `Permanent upload error (HTTP ${result.status})`,
                updatedAt: Date.now(),
              });
              permanentFailures += 1;
            } else {
              const nextRetries = item.retryCount + 1;
              await safeDbPut(db, "visual_outbox", {
                ...syncingItem,
                status: "failed",
                deliveryStage: "queued",
                permanentFailure: false,
                retryCount: nextRetries,
                nextRetryAt:
                  Date.now() + computeBackoffWithJitterMs(nextRetries, options?.jitterRng),
                lastError: result.errorMessage ?? `HTTP ${result.status}`,
                updatedAt: Date.now(),
              });
              failed += 1;
            }
          }
        } catch (err) {
          const nextRetries = item.retryCount + 1;
          const online = typeof navigator === "undefined" ? true : navigator.onLine;
          await safeDbPut(db, "visual_outbox", {
            ...syncingItem,
            status: "failed",
            deliveryStage: online ? "queued" : "local_only",
            permanentFailure: false,
            retryCount: nextRetries,
            nextRetryAt:
              Date.now() + computeBackoffWithJitterMs(nextRetries, options?.jitterRng),
            lastError: err instanceof Error ? err.message : "Network unavailable",
            updatedAt: Date.now(),
          });
          failed += 1;
        }
      }

      broadcastOfflineStateChanged();
      return { submitted, failed, permanentFailures, conflicts, skippedLocked: false };
    },
    options?.tabId
  );

  if (!lockOutcome.acquired || !lockOutcome.value) {
    return {
      submitted: 0,
      failed: 0,
      permanentFailures: 0,
      conflicts: 0,
      skippedLocked: true,
    };
  }
  return lockOutcome.value;
}

export async function clearSubmittedVisualOutboxItems(): Promise<void> {
  const db = await getOfflineDb();
  const all = await db.getAll("visual_outbox");
  for (const item of all) {
    if (item.status === "submitted") {
      await db.delete("visual_outbox", item.idempotencyKey);
    }
  }
  broadcastOfflineStateChanged();
}

export async function countUnsyncedOutboxItems(): Promise<{
  totalUnsynced: number;
  textUnsynced: number;
  visualUnsynced: number;
  failedOrConflict: number;
}> {
  const [textItems, visItems] = await Promise.all([listOutboxItems(), listVisualOutboxItems()]);
  const isUnsynced = (it: OutboxItem | VisualOutboxItem) =>
    it.status !== "submitted";
  const isError = (it: OutboxItem | VisualOutboxItem) =>
    it.status === "failed" || it.status === "conflict";

  const textUnsynced = textItems.filter(isUnsynced).length;
  const visualUnsynced = visItems.filter(isUnsynced).length;
  const failedOrConflict =
    textItems.filter(isError).length + visItems.filter(isError).length;
  return {
    totalUnsynced: textUnsynced + visualUnsynced,
    textUnsynced,
    visualUnsynced,
    failedOrConflict,
  };
}

// ─── Downloadable District Offline Packs & Storage Quota Management ─────────

export async function saveDistrictOfflinePack(
  pack: DistrictOfflinePackRecord
): Promise<void> {
  const db = await getOfflineDb();
  await safeDbPut(db, "offline_packs", pack);
  broadcastOfflineStateChanged();
}

export async function readDistrictOfflinePack(
  districtCode: string
): Promise<DistrictOfflinePackRecord | null> {
  const db = await getOfflineDb();
  const rec = await db.get("offline_packs", districtCode);
  return rec ?? null;
}

export async function deleteDistrictOfflinePack(districtCode: string): Promise<void> {
  const db = await getOfflineDb();
  await db.delete("offline_packs", districtCode);
  broadcastOfflineStateChanged();
}

export async function cacheOfflineMapTiles(
  cacheName: string,
  tileUrls: string[],
  onProgress?: (cached: number, total: number) => void
): Promise<{ cached: number; failed: number }> {
  if (typeof caches === "undefined" || tileUrls.length === 0) {
    return { cached: 0, failed: tileUrls.length };
  }
  const cache = await caches.open(cacheName);
  let cached = 0;
  let failed = 0;
  const concurrency = 4;
  let index = 0;

  async function worker() {
    while (index < tileUrls.length) {
      const url = tileUrls[index];
      index += 1;
      try {
        const res = await fetch(url, { mode: "cors" });
        if (res.ok) {
          await cache.put(url, res.clone());
          cached += 1;
        } else {
          failed += 1;
        }
      } catch {
        failed += 1;
      }
      onProgress?.(cached, tileUrls.length);
    }
  }

  await Promise.all(Array.from({ length: Math.min(concurrency, tileUrls.length) }, () => worker()));
  return { cached, failed };
}

export async function clearOfflineTileCache(cacheName = "frostline-topo-tiles-cache"): Promise<void> {
  if (typeof caches !== "undefined") {
    await caches.delete(cacheName);
  }
}

export interface StorageQuotaInfo {
  usageBytes: number;
  quotaBytes: number;
  percentUsed: number;
  lowSpace: boolean;
  supported: boolean;
}

export async function checkStorageQuota(): Promise<StorageQuotaInfo> {
  if (
    typeof navigator === "undefined" ||
    !navigator.storage ||
    typeof navigator.storage.estimate !== "function"
  ) {
    return {
      usageBytes: 0,
      quotaBytes: 0,
      percentUsed: 0,
      lowSpace: false,
      supported: false,
    };
  }
  try {
    const est = await navigator.storage.estimate();
    const usage = est.usage ?? 0;
    const quota = est.quota ?? 0;
    const pct = quota > 0 ? Math.min(100, Math.round((usage / quota) * 100)) : 0;
    return {
      usageBytes: usage,
      quotaBytes: quota,
      percentUsed: pct,
      lowSpace: pct >= 85,
      supported: true,
    };
  } catch {
    return {
      usageBytes: 0,
      quotaBytes: 0,
      percentUsed: 0,
      lowSpace: false,
      supported: false,
    };
  }
}
