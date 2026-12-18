import "fake-indexeddb/auto";
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { VisualIntelligenceWorkspace } from "@/components/VisualIntelligenceWorkspace";
import {
  enqueueOfflineVisualReport,
  getOfflineDb,
  listVisualOutboxItems,
  recoverInterruptedVisualOutboxItems,
  resetOfflineDbForTests,
  syncVisualOutbox,
} from "@/lib/offlineOutbox";

describe("Visual Emergency Intelligence Offline Photo Outbox & Workspace", () => {
  beforeEach(async () => {
    resetOfflineDbForTests();
    const db = await getOfflineDb();
    await db.clear("visual_outbox");
  });

  it("queues photo blobs offline, recovers interrupted uploads, and retries idempotently", async () => {
    const fakePhoto = new Blob([new Uint8Array([0xff, 0xd8, 0xff, 0xd9])], {
      type: "image/jpeg",
    });
    const queued = await enqueueOfflineVisualReport({
      district_code: "IN-HP-LS",
      settlement_code: "LS-LOSAR",
      latitude: 32.435,
      longitude: 77.752,
      gps_accuracy_m: 22,
      gps_permission_granted: true,
      captured_at: new Date().toISOString(),
      citizen_description: "Snow wall near Kunzum",
      citizen_category: "snow_blocked_road",
      imageBlob: fakePhoto,
      imageSizeBytes: fakePhoto.size,
    });

    // Simulate network outage (503)
    const first = await syncVisualOutbox(
      async () => ({ ok: false, status: 503, errorMessage: "Network timeout" }),
      { forceRetry: true }
    );
    expect(first.failed).toBe(1);
    expect(first.submitted).toBe(0);

    // Simulate app restart & reconnect with identical idempotency key
    await recoverInterruptedVisualOutboxItems();
    let seenKey: string | null = null;
    const second = await syncVisualOutbox(
      async (_payload, key) => {
        seenKey = key;
        return { ok: true, status: 201, reportId: "vis-123" };
      },
      { forceRetry: true }
    );
    expect(second.submitted).toBe(1);
    expect(seenKey).toBe(queued.idempotencyKey);

    const items = await listVisualOutboxItems();
    expect(items[0].status).toBe("submitted");
    expect(items[0].serverReportId).toBe("vis-123");
  });

  it("renders honest CV unconfigured readiness and empty state in Command Centre", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/visual/status")) {
          return new Response(
            JSON.stringify({
              provider: "unconfigured",
              status: "unconfigured",
              model_name: "none (unconfigured)",
              model_version: "0.0.0",
              abstention_threshold: 0.55,
              taxonomy: ["snow_blocked_road", "other_unknown"],
              criticality_weights: { visual_hazard_severity: 0.25 },
              provisional_notice: "Provisional decision support only.",
              readiness_note: "Not validated.",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        return new Response(JSON.stringify([]), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      })
    );

    render(
      <VisualIntelligenceWorkspace
        accessToken="tok"
        districtCode="IN-HP-LS"
        role="commander"
      />
    );

    expect(screen.getByText("Visual Emergency Intelligence")).toBeInTheDocument();
    expect(
      await screen.findByText(/CV Model Unconfigured \(Manual Triage\)/i)
    ).toBeInTheDocument();
    expect(screen.getByText(/No photographed incidents submitted yet/i)).toBeInTheDocument();

    vi.unstubAllGlobals();
  });
});
