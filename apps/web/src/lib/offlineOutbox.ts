import { openDB, type DBSchema, type IDBPDatabase } from "idb";

export type OutboxItemStatus = "pending" | "syncing" | "submitted" | "failed" | "conflict";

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
  retryCount: number;
  nextRetryAt: number;
  lastError: string | null;
  serverReportId: string | null;
  idempotentReplay: boolean;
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
  retryCount: number;
  nextRetryAt: number;
  lastError: string | null;
  serverReportId: string | null;
  idempotentReplay: boolean;
  createdAt: number;
  updatedAt: number;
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
}

const DB_NAME = "frostline_offline_v1";
const DB_VERSION = 2;
const BASE_BACKOFF_MS = 2000;
const MAX_BACKOFF_MS = 300_000;

let dbPromise: Promise<IDBPDatabase<FrostlineOfflineDB>> | null = null;

export function resetOfflineDbForTests(): void {
  dbPromise = null;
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
      },
    });
  }
  return dbPromise;
}

export function computeBackoffMs(retryCount: number): number {
  return Math.min(MAX_BACKOFF_MS, BASE_BACKOFF_MS * Math.pow(2, Math.max(0, retryCount - 1)));
}

export function generateIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `fl-${Date.now()}-${Math.random().toString(36).slice(2, 11)}`;
}

export async function enqueueOfflineReport(
  payload: Omit<OfflineReportPayload, "client_created_at">,
  idempotencyKey?: string
): Promise<OutboxItem> {
  const db = await getOfflineDb();
  const now = Date.now();
  const key = idempotencyKey ?? generateIdempotencyKey();
  const item: OutboxItem = {
    idempotencyKey: key,
    payload: {
      ...payload,
      client_created_at: new Date(now).toISOString(),
    },
    status: "pending",
    retryCount: 0,
    nextRetryAt: now,
    lastError: null,
    serverReportId: null,
    idempotentReplay: false,
    createdAt: now,
    updatedAt: now,
  };
  await db.put("outbox", item);
  return item;
}

export async function listOutboxItems(): Promise<OutboxItem[]> {
  const db = await getOfflineDb();
  const all = await db.getAll("outbox");
  return all.sort((a, b) => b.createdAt - a.createdAt);
}

/** On startup/restart, recover any uploads interrupted mid-flight back to pending. */
export async function recoverInterruptedOutboxItems(): Promise<number> {
  const db = await getOfflineDb();
  const all = await db.getAll("outbox");
  let recovered = 0;
  for (const item of all) {
    if (item.status === "syncing") {
      await db.put("outbox", {
        ...item,
        status: "pending",
        nextRetryAt: Date.now(),
        updatedAt: Date.now(),
      });
      recovered += 1;
    }
  }
  return recovered;
}

export interface SubmitOutboxResult {
  ok: boolean;
  status: number;
  reportId?: string;
  idempotentReplay?: boolean;
  errorMessage?: string;
}

export async function syncOutbox(
  submitFn: (payload: OfflineReportPayload, idempotencyKey: string) => Promise<SubmitOutboxResult>,
  options?: { forceRetry?: boolean; nowMs?: number }
): Promise<{ submitted: number; failed: number; conflicts: number }> {
  const db = await getOfflineDb();
  const now = options?.nowMs ?? Date.now();
  const forceRetry = options?.forceRetry ?? false;

  const items = await db.getAll("outbox");
  let submitted = 0;
  let failed = 0;
  let conflicts = 0;

  for (const item of items) {
    if (item.status === "submitted" || item.status === "conflict") continue;
    if (!forceRetry && item.status === "failed" && item.nextRetryAt > now) continue;

    await db.put("outbox", { ...item, status: "syncing", updatedAt: now });

    try {
      const res = await submitFn(item.payload, item.idempotencyKey);
      if (res.ok) {
        await db.put("outbox", {
          ...item,
          status: "submitted",
          serverReportId: res.reportId ?? null,
          idempotentReplay: Boolean(res.idempotentReplay),
          lastError: null,
          updatedAt: Date.now(),
        });
        submitted += 1;
      } else if (res.status === 409) {
        await db.put("outbox", {
          ...item,
          status: "conflict",
          lastError: res.errorMessage ?? "Server conflict detected — manual review needed.",
          updatedAt: Date.now(),
        });
        conflicts += 1;
      } else {
        const nextRetry = item.retryCount + 1;
        await db.put("outbox", {
          ...item,
          status: "failed",
          retryCount: nextRetry,
          nextRetryAt: now + computeBackoffMs(nextRetry),
          lastError: res.errorMessage ?? `HTTP ${res.status}`,
          updatedAt: Date.now(),
        });
        failed += 1;
      }
    } catch (err) {
      const nextRetry = item.retryCount + 1;
      await db.put("outbox", {
        ...item,
        status: "failed",
        retryCount: nextRetry,
        nextRetryAt: now + computeBackoffMs(nextRetry),
        lastError: err instanceof Error ? err.message : "Network unavailable",
        updatedAt: Date.now(),
      });
      failed += 1;
    }
  }

  return { submitted, failed, conflicts };
}

export async function clearSubmittedOutboxItems(): Promise<void> {
  const db = await getOfflineDb();
  const all = await db.getAll("outbox");
  for (const item of all) {
    if (item.status === "submitted") {
      await db.delete("outbox", item.idempotencyKey);
    }
  }
}

export async function writeOfflineCache<T>(key: string, data: T): Promise<void> {
  const db = await getOfflineDb();
  await db.put("cache", { key, data, cachedAt: new Date().toISOString() });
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
  idempotencyKey?: string
): Promise<VisualOutboxItem> {
  const db = await getOfflineDb();
  const now = Date.now();
  const key = idempotencyKey ?? generateIdempotencyKey();
  const item: VisualOutboxItem = {
    idempotencyKey: key,
    payload,
    status: "pending",
    retryCount: 0,
    nextRetryAt: now,
    lastError: null,
    serverReportId: null,
    idempotentReplay: false,
    createdAt: now,
    updatedAt: now,
  };
  await db.put("visual_outbox", item);
  return item;
}

export async function listVisualOutboxItems(): Promise<VisualOutboxItem[]> {
  const db = await getOfflineDb();
  const all = await db.getAll("visual_outbox");
  return all.sort((a, b) => b.createdAt - a.createdAt);
}

export async function recoverInterruptedVisualOutboxItems(): Promise<number> {
  const db = await getOfflineDb();
  const all = await db.getAll("visual_outbox");
  let recovered = 0;
  for (const item of all) {
    if (item.status === "syncing") {
      await db.put("visual_outbox", {
        ...item,
        status: "pending",
        nextRetryAt: Date.now(),
        updatedAt: Date.now(),
      });
      recovered += 1;
    }
  }
  return recovered;
}

export async function syncVisualOutbox(
  submitFn: (
    payload: OfflineVisualReportPayload,
    idempotencyKey: string
  ) => Promise<SubmitOutboxResult>,
  options?: { forceRetry?: boolean; nowMs?: number }
): Promise<{ submitted: number; failed: number; conflicts: number }> {
  const db = await getOfflineDb();
  const now = options?.nowMs ?? Date.now();
  const forceRetry = options?.forceRetry ?? false;

  const items = await db.getAll("visual_outbox");
  let submitted = 0;
  let failed = 0;
  let conflicts = 0;

  for (const item of items) {
    if (item.status === "submitted" || item.status === "conflict") continue;
    if (!forceRetry && item.nextRetryAt > now) continue;

    const syncingItem: VisualOutboxItem = {
      ...item,
      status: "syncing",
      updatedAt: Date.now(),
    };
    await db.put("visual_outbox", syncingItem);

    try {
      const result = await submitFn(item.payload, item.idempotencyKey);
      if (result.ok) {
        await db.put("visual_outbox", {
          ...syncingItem,
          status: "submitted",
          serverReportId: result.reportId ?? null,
          idempotentReplay: Boolean(result.idempotentReplay),
          lastError: null,
          updatedAt: Date.now(),
        });
        submitted += 1;
      } else if (result.status === 409 || result.status === 415 || result.status === 422) {
        await db.put("visual_outbox", {
          ...syncingItem,
          status: "conflict",
          lastError: result.errorMessage ?? `Rejected by server (${result.status})`,
          updatedAt: Date.now(),
        });
        conflicts += 1;
      } else {
        const nextRetries = item.retryCount + 1;
        await db.put("visual_outbox", {
          ...syncingItem,
          status: "failed",
          retryCount: nextRetries,
          nextRetryAt: Date.now() + computeBackoffMs(nextRetries),
          lastError: result.errorMessage ?? `HTTP ${result.status}`,
          updatedAt: Date.now(),
        });
        failed += 1;
      }
    } catch (err) {
      const nextRetries = item.retryCount + 1;
      await db.put("visual_outbox", {
        ...syncingItem,
        status: "failed",
        retryCount: nextRetries,
        nextRetryAt: Date.now() + computeBackoffMs(nextRetries),
        lastError: err instanceof Error ? err.message : "Network unavailable",
        updatedAt: Date.now(),
      });
      failed += 1;
    }
  }
  return { submitted, failed, conflicts };
}

export async function clearSubmittedVisualOutboxItems(): Promise<void> {
  const db = await getOfflineDb();
  const all = await db.getAll("visual_outbox");
  for (const item of all) {
    if (item.status === "submitted") {
      await db.delete("visual_outbox", item.idempotencyKey);
    }
  }
}
