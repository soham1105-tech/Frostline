import "fake-indexeddb/auto";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  OfflineStorageExhaustedError,
  classifyHttpFailure,
  computeBackoffWithJitterMs,
  deleteDistrictOfflinePack,
  enqueueOfflineReport,
  enqueueOfflineVisualReport,
  getOfflineDb,
  listOutboxItems,
  listVisualOutboxItems,
  readDistrictOfflinePack,
  reconcileOutboxAcknowledgements,
  recoverInterruptedVisualOutboxItems,
  resetOfflineDbForTests,
  saveDistrictOfflinePack,
  syncOutbox,
  syncVisualOutbox,
  type DistrictOfflinePackRecord,
} from "@/lib/offlineOutbox";

describe("Stage 3 Hardened Offline-First Engine", () => {
  beforeEach(async () => {
    resetOfflineDbForTests();
    if (typeof localStorage !== "undefined") {
      localStorage.clear();
    }
    const db = await getOfflineDb();
    await db.clear("outbox");
    await db.clear("visual_outbox");
    await db.clear("cache");
    if (db.objectStoreNames.contains("offline_packs")) {
      await db.clear("offline_packs");
    }
  });

  it("tracks strict delivery stages: local_only -> queued -> synchronising -> server_received -> acknowledged", async () => {
    const item = await enqueueOfflineReport(
      {
        district_code: "IN-HP-LS",
        settlement_code: "LS-KEYLONG",
        category: "emergency_assistance",
        severity: "critical",
        title: "Medical SOS near Keylong",
        description: "Elderly resident needs urgent oxygen refill.",
        latitude: 32.5708,
        longitude: 77.0317,
      },
      "sos-stage-001",
      { isOnline: false }
    );
    // Saved while offline -> strictly LOCAL ONLY (never marked delivered!)
    expect(item.deliveryStage).toBe("local_only");

    const observedStagesDuringUpload: string[] = [];
    const syncRes = await syncOutbox(
      async () => {
        const mid = await listOutboxItems();
        observedStagesDuringUpload.push(mid[0].deliveryStage);
        return { ok: true, status: 201, reportId: "srv-sos-1", idempotentReplay: false };
      },
      { forceRetry: true }
    );
    expect(syncRes.submitted).toBe(1);
    expect(observedStagesDuringUpload).toEqual(["synchronising"]);

    // After HTTP 201, stage is SERVER_RECEIVED (NOT acknowledged yet!)
    let items = await listOutboxItems();
    expect(items[0].deliveryStage).toBe("server_received");

    // Once control centre / responder verifies the report, reconcile upgrades to ACKNOWLEDGED
    const upgraded = await reconcileOutboxAcknowledgements([
      { id: "srv-sos-1", verification_status: "responder_verified" },
    ]);
    expect(upgraded).toBe(1);
    items = await listOutboxItems();
    expect(items[0].deliveryStage).toBe("acknowledged");
  });

  it("coordinates multi-tab sync with lease lock so two tabs never double-submit", async () => {
    await enqueueOfflineReport(
      {
        district_code: "IN-HP-LS",
        settlement_code: "LS-LOSAR",
        category: "blocked_road",
        severity: "high",
        title: "Losar bridge snowdrift",
        description: "Multi-tab race test.",
        latitude: 32.4375,
        longitude: 77.7506,
      },
      "multitab-001"
    );

    let submitCount = 0;
    let releaseFirst!: () => void;
    const firstGate = new Promise<void>((resolve) => {
      releaseFirst = resolve;
    });

    const tabA = syncOutbox(
      async () => {
        submitCount += 1;
        await firstGate;
        return { ok: true, status: 201, reportId: "srv-mt-1" };
      },
      { tabId: "tab-A", forceRetry: true }
    );

    // Give Tab A a tick to acquire the multi-tab lease
    await new Promise((r) => setTimeout(r, 15));

    // Tab B tries to sync concurrently -> skipped cleanly because Tab A holds the lock
    const tabB = await syncOutbox(
      async () => {
        submitCount += 1;
        return { ok: true, status: 201, reportId: "srv-mt-1" };
      },
      { tabId: "tab-B", forceRetry: true }
    );
    expect(tabB.skippedLocked).toBe(true);
    expect(tabB.submitted).toBe(0);

    releaseFirst();
    const resA = await tabA;
    expect(resA.submitted).toBe(1);
    expect(submitCount).toBe(1);
  });

  it("distinguishes permanent 4xx failures from retryable 5xx failures and applies jittered backoff", async () => {
    expect(classifyHttpFailure(422)).toBe("permanent");
    expect(classifyHttpFailure(403)).toBe("permanent");
    expect(classifyHttpFailure(409)).toBe("conflict");
    expect(classifyHttpFailure(503)).toBe("retryable");
    expect(classifyHttpFailure(429)).toBe("retryable");

    const baseDelay = computeBackoffWithJitterMs(2, () => 0);
    const jitteredDelay = computeBackoffWithJitterMs(2, () => 1);
    expect(jitteredDelay).toBeGreaterThan(baseDelay);
    expect(jitteredDelay).toBeLessThanOrEqual(Math.round(baseDelay * 1.25));

    await enqueueOfflineReport(
      {
        district_code: "IN-HP-LS",
        settlement_code: "LS-KAZA",
        category: "blocked_road",
        severity: "low",
        title: "Invalid test report",
        description: "Testing permanent failure handling.",
        latitude: 32.2256,
        longitude: 78.0714,
      },
      "perm-422"
    );

    const res1 = await syncOutbox(
      async () => ({ ok: false, status: 422, errorMessage: "Invalid coordinates" }),
      { forceRetry: true }
    );
    expect(res1.permanentFailures).toBe(1);
    const items = await listOutboxItems();
    expect(items[0].deliveryStage).toBe("permanent_failure");

    // Subsequent auto-sync does NOT endlessly retry permanent failures
    const submitSpy = vi.fn(async () => ({ ok: true, status: 201 }));
    const res2 = await syncOutbox(submitSpy, { forceRetry: false, nowMs: Date.now() + 999_999 });
    expect(res2.submitted).toBe(0);
    expect(submitSpy).not.toHaveBeenCalled();
  });

  it("recovers interrupted visual uploads on restart and surfaces QuotaExceededError cleanly", async () => {
    const blob = new Blob([new Uint8Array([0xff, 0xd8, 0xff, 0xd9])], { type: "image/jpeg" });
    const queued = await enqueueOfflineVisualReport(
      {
        district_code: "IN-HP-LS",
        settlement_code: "LS-TABO",
        latitude: 32.0937,
        longitude: 78.3829,
        gps_accuracy_m: 15,
        gps_permission_granted: true,
        captured_at: new Date().toISOString(),
        citizen_description: "Rockfall across Tabo link road",
        citizen_category: "landslide_rockfall",
        imageBlob: blob,
        imageSizeBytes: blob.size,
      },
      "vis-restart-001"
    );

    const db = await getOfflineDb();
    await db.put("visual_outbox", { ...queued, status: "syncing", deliveryStage: "synchronising" });
    const recovered = await recoverInterruptedVisualOutboxItems();
    expect(recovered).toBe(1);
    const afterRec = await listVisualOutboxItems();
    expect(afterRec[0].deliveryStage).toBe("queued");

    const syncRes = await syncVisualOutbox(
      async () => ({ ok: true, status: 201, reportId: "vis-srv-1" }),
      { forceRetry: true }
    );
    expect(syncRes.submitted).toBe(1);
    expect((await listVisualOutboxItems())[0].deliveryStage).toBe("server_received");

    // Storage exhaustion simulation (QuotaExceededError)
    const putSpy = vi.spyOn(db, "put").mockRejectedValueOnce(
      Object.assign(new Error("The quota has been exceeded."), { name: "QuotaExceededError" })
    );
    await expect(
      enqueueOfflineReport({
        district_code: "IN-HP-LS",
        settlement_code: "LS-KEYLONG",
        category: "water_shortage",
        severity: "high",
        title: "Storage full test",
        description: "Simulating low Android storage.",
        latitude: 32.57,
        longitude: 77.03,
      })
    ).rejects.toBeInstanceOf(OfflineStorageExhaustedError);
    putSpy.mockRestore();
  });

  it("persists, reads, and deletes downloadable District Offline Packs in IndexedDB", async () => {
    const packRecord: DistrictOfflinePackRecord = {
      districtCode: "IN-HP-LS",
      packVersion: "1.0",
      packSha256: "a".repeat(64),
      downloadedAt: new Date(Date.now() - 1000 * 60 * 60 * 30).toISOString(), // 30h old
      generatedAt: new Date(Date.now() - 1000 * 60 * 60 * 30).toISOString(),
      tilesCachedCount: 24,
      estimatedSizeBytes: 85_000,
      payload: {
        pack_version: "1.0",
        generated_at: new Date().toISOString(),
        pack_sha256: "a".repeat(64),
        district: {
          code: "IN-HP-LS",
          name: "Lahaul-Spiti",
          headquarters: "Keylong",
          region_code: "IN-HP",
          min_elevation_m: 2740,
          max_elevation_m: 6517,
        },
        settlements: [],
        mountain_passes: [],
        road_segments: [],
        supply_depots: [],
        emergency_facilities: [],
        emergency_contacts: [
          {
            label: "National Emergency (ERSS)",
            phone: "112",
            category: "emergency",
            availability: "24x7",
            provenance: "verified",
            source: "NDMA Official",
          },
        ],
        latest_weather: [],
        map_tile_manifest: {
          cache_name: "frostline-topo-tiles-cache",
          zooms: [8, 9],
          tile_urls: [],
        },
      },
    };

    await saveDistrictOfflinePack(packRecord);
    const loaded = await readDistrictOfflinePack("IN-HP-LS");
    expect(loaded?.districtCode).toBe("IN-HP-LS");
    expect(loaded?.tilesCachedCount).toBe(24);
    expect(loaded?.payload.emergency_contacts[0].phone).toBe("112");

    await deleteDistrictOfflinePack("IN-HP-LS");
    expect(await readDistrictOfflinePack("IN-HP-LS")).toBeNull();
  });
});
