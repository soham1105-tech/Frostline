import "fake-indexeddb/auto";
import { beforeEach, describe, expect, it } from "vitest";
import {
  computeBackoffMs,
  enqueueOfflineReport,
  getOfflineDb,
  listOutboxItems,
  readOfflineCache,
  recoverInterruptedOutboxItems,
  resetOfflineDbForTests,
  syncOutbox,
  writeOfflineCache,
} from "@/lib/offlineOutbox";

describe("Offline-First IndexedDB Outbox & Cache", () => {
  beforeEach(async () => {
    resetOfflineDbForTests();
    const db = await getOfflineDb();
    await db.clear("outbox");
    await db.clear("cache");
  });

  it("queues reports offline, applies exponential backoff on failure, and submits idempotently online", async () => {
    const queued = await enqueueOfflineReport(
      {
        district_code: "IN-HP-LS",
        settlement_code: "LS-LOSAR",
        category: "blocked_road",
        severity: "high",
        title: "Snowdrift on NH-505",
        description: "Road blocked near Losar checkpost.",
        latitude: 32.4375,
        longitude: 77.7506,
      },
      "idem-test-001"
    );
    expect(queued.status).toBe("pending");

    // 1. Offline attempt fails -> marks failed with exponential backoff
    const failRun = await syncOutbox(
      async () => {
        throw new Error("Failed to fetch");
      },
      { nowMs: 1000 }
    );
    expect(failRun.failed).toBe(1);
    let items = await listOutboxItems();
    expect(items[0].status).toBe("failed");
    expect(items[0].retryCount).toBe(1);
    expect(items[0].nextRetryAt).toBeGreaterThanOrEqual(1000 + computeBackoffMs(1));
    expect(items[0].nextRetryAt).toBeLessThanOrEqual(
      1000 + Math.round(computeBackoffMs(1) * 1.25)
    );

    // 2. Before backoff elapses, non-forced sync skips item
    const skipped = await syncOutbox(
      async () => ({ ok: true, status: 201, reportId: "srv-1" }),
      { nowMs: 1500 }
    );
    expect(skipped.submitted).toBe(0);

    // 3. After backoff / online recovery -> sends with identical idempotency key & marks submitted
    let capturedKey = "";
    const okRun = await syncOutbox(
      async (_payload, key) => {
        capturedKey = key;
        return { ok: true, status: 201, reportId: "srv-1", idempotentReplay: false };
      },
      { nowMs: 5000 }
    );
    expect(okRun.submitted).toBe(1);
    expect(capturedKey).toBe("idem-test-001");
    items = await listOutboxItems();
    expect(items[0].status).toBe("submitted");
    expect(items[0].serverReportId).toBe("srv-1");
  });

  it("recovers interrupted syncing uploads on restart and flags server 409 conflicts safely", async () => {
    const queued = await enqueueOfflineReport(
      {
        district_code: "IN-HP-LS",
        settlement_code: "LS-KIBBER",
        category: "fuel_shortage",
        severity: "critical",
        title: "Fuel low in Kibber",
        description: "Heating fuel critically low.",
        latitude: 32.3317,
        longitude: 78.0089,
      },
      "idem-conflict-002"
    );

    // Simulate app crash mid-upload
    const db = await getOfflineDb();
    await db.put("outbox", { ...queued, status: "syncing" });
    const recovered = await recoverInterruptedOutboxItems();
    expect(recovered).toBe(1);

    const res = await syncOutbox(async () => ({
      ok: false,
      status: 409,
      errorMessage: "Version conflict",
    }));
    expect(res.conflicts).toBe(1);
    const items = await listOutboxItems();
    expect(items[0].status).toBe("conflict");
  });

  it("persists and reads offline cache snapshots", async () => {
    await writeOfflineCache("warnings:IN-HP-LS", [{ id: "w1", title: "Kunzum Pass closed" }]);
    const cached = await readOfflineCache<Array<{ id: string; title: string }>>("warnings:IN-HP-LS");
    expect(cached?.data[0].title).toBe("Kunzum Pass closed");
  });
});
