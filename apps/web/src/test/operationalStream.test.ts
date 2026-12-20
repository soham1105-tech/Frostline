import { describe, expect, it, vi } from "vitest";

import {
  computeStreamReconnectDelayMs,
  createOperationalEventStream,
  parseSseChunk,
  type OperationalStreamEvent,
} from "@/lib/operationalStream";

describe("Operational SSE stream client", () => {
  it("parses multi-frame SSE chunks, ignores heartbeats, and tracks event IDs", () => {
    const chunk = [
      ": heartbeat 2026-12-19T10:00:00Z",
      "",
      "retry: 3000",
      "id: 41",
      "event: pass.status_changed",
      'data: {"sequence_no":41,"event_id":"e-1","schema_version":"1.0","event_type":"pass.status_changed","district_code":"IN-HP-LS","aggregate_type":"mountain_pass","aggregate_id":"PASS-KUNZUM","severity":"high","provenance":"verified","correlation_id":"c-1","causation_id":null,"payload":{"new_status":"closed"},"created_at":"2026-12-19T10:00:01Z"}',
      "",
      "id: 42",
      "event: emergency.report_submitted",
      'data: {"sequence_no":42,"event_id":"e-2","schema_version":"1.0","event_type":"emergency.report_submitted","district_code":"IN-HP-LS","aggregate_type":"community_report","aggregate_id":"r-9","severity":"critical","provenance":"estimated","correlation_id":"c-2","causation_id":null,"payload":{"category":"blocked_road"},"created_at":"2026-12-19T10:00:02Z"}',
      "",
      "",
    ].join("\n");

    const parsed = parseSseChunk(chunk);
    expect(parsed.events).toHaveLength(2);
    expect(parsed.events[0].id).toBe("41");
    expect(parsed.events[0].event).toBe("pass.status_changed");
    expect(parsed.events[1].id).toBe("42");
    expect(parsed.remainder).toBe("");
  });

  it("reconnects with Last-Event-ID header after disconnect to recover missed events", async () => {
    const encoder = new TextEncoder();
    const seenHeaders: Array<HeadersInit | undefined> = [];
    let callCount = 0;

    const fakeFetch = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      seenHeaders.push(init?.headers);
      callCount += 1;

      const bodyText =
        callCount === 1
          ? [
              "id: 10",
              "event: pass.status_changed",
              'data: {"sequence_no":10,"event_id":"e-10","schema_version":"1.0","event_type":"pass.status_changed","district_code":"IN-HP-LS","aggregate_type":"mountain_pass","aggregate_id":"PASS-KUNZUM","severity":"high","provenance":"verified","correlation_id":"c-10","causation_id":null,"payload":{},"created_at":"2026-12-19T10:00:01Z"}',
              "",
              "",
            ].join("\n")
          : [
              "id: 11",
              "event: road.status_changed",
              'data: {"sequence_no":11,"event_id":"e-11","schema_version":"1.0","event_type":"road.status_changed","district_code":"IN-HP-LS","aggregate_type":"road_segment","aggregate_id":"SEG-LOSAR-KAZA","severity":"high","provenance":"verified","correlation_id":"c-11","causation_id":null,"payload":{},"created_at":"2026-12-19T10:00:05Z"}',
              "",
              "",
            ].join("\n");

      const stream = new ReadableStream<Uint8Array>({
        start(controller) {
          controller.enqueue(encoder.encode(bodyText));
          controller.close();
        },
      });
      return new Response(stream, {
        status: 200,
        headers: { "Content-Type": "text/event-stream" },
      });
    });

    const received: OperationalStreamEvent[] = [];
    const statuses: string[] = [];

    const controller = createOperationalEventStream({
      districtCode: "IN-HP-LS",
      accessToken: "test-jwt",
      fetchImpl: fakeFetch as unknown as typeof fetch,
      baseReconnectMs: 10,
      maxReconnectMs: 20,
      onStatusChange: (s) => statuses.push(s),
      onEvent: (evt) => {
        received.push(evt);
        if (received.length >= 2) {
          controller.stop();
        }
      },
    });

    await new Promise((resolve) => setTimeout(resolve, 120));
    controller.stop();

    expect(received.map((e) => e.sequence_no)).toEqual([10, 11]);
    expect(callCount).toBeGreaterThanOrEqual(2);
    const secondHeaders = new Headers(seenHeaders[1]);
    expect(secondHeaders.get("Authorization")).toBe("Bearer test-jwt");
    expect(secondHeaders.get("Last-Event-ID")).toBe("10");
    expect(statuses).toContain("live");
  });

  it("applies bounded exponential backoff with jitter", () => {
    const d1 = computeStreamReconnectDelayMs(1, 1000, 30_000, () => 0.5);
    const d5 = computeStreamReconnectDelayMs(5, 1000, 30_000, () => 0.5);
    expect(d1).toBeGreaterThanOrEqual(1000);
    expect(d5).toBeGreaterThan(d1);
    expect(d5).toBeLessThanOrEqual(30_000);
  });

  it("connects to citizen-stream channel when requested for citizens", async () => {
    const seenUrls: string[] = [];
    const encoder = new TextEncoder();
    const fakeFetch = vi.fn(async (input: RequestInfo | URL) => {
      seenUrls.push(String(input));
      const stream = new ReadableStream<Uint8Array>({
        start(controller) {
          controller.enqueue(
            encoder.encode(
              `id: 42\nevent: pass.status_changed\ndata: {"sequence_no":42,"event_id":"e-42","schema_version":"1.0","event_type":"pass.status_changed","district_code":"IN-HP-LS","aggregate_type":"mountain_pass","aggregate_id":"PASS-KUNZUM","severity":"high","provenance":"verified","correlation_id":"c1","causation_id":null,"payload":{"summary":"Road status updated"},"created_at":"2026-12-20T00:00:00Z"}\n\n`
            )
          );
          controller.close();
        },
      });
      return new Response(stream, {
        status: 200,
        headers: { "Content-Type": "text/event-stream" },
      });
    });

    const received: OperationalStreamEvent[] = [];
    const controller = createOperationalEventStream({
      districtCode: "IN-HP-LS",
      accessToken: "citizen-jwt",
      streamChannel: "citizen-stream",
      fetchImpl: fakeFetch as unknown as typeof fetch,
      onEvent: (evt) => {
        received.push(evt);
        controller.stop();
      },
    });

    await new Promise((resolve) => setTimeout(resolve, 60));
    controller.stop();

    expect(seenUrls[0]).toContain("/events/districts/IN-HP-LS/citizen-stream");
    expect(received).toHaveLength(1);
    expect(received[0].payload.summary).toBe("Road status updated");
  });
});
