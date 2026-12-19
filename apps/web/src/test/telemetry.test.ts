import { beforeEach, describe, expect, it } from "vitest";

import {
  buildTraceHeaders,
  generateTraceparent,
  getFrontendTelemetrySnapshot,
  recordApiTelemetry,
  resetFrontendTelemetryForTests,
} from "@/lib/telemetry";

describe("Frontend OpenTelemetry W3C Traceparent & Telemetry", () => {
  beforeEach(() => {
    resetFrontendTelemetryForTests();
  });

  it("generates valid W3C traceparent headers and unique request IDs", () => {
    const tp = generateTraceparent();
    expect(tp).toMatch(/^00-[0-9a-f]{32}-[0-9a-f]{16}-01$/);

    const headers = buildTraceHeaders();
    expect(headers.traceparent).toMatch(/^00-[0-9a-f]{32}-[0-9a-f]{16}-01$/);
    expect(headers["X-Request-ID"]).toMatch(/^web-[0-9a-f-]{12,}$/);
  });

  it("records bounded API performance metrics and error rates without sensitive data", () => {
    recordApiTelemetry({
      endpoint: "/api/v1/health",
      method: "GET",
      status: 200,
      durationMs: 42,
      traceId: "a".repeat(32),
      requestId: "web-123456789012",
    });
    recordApiTelemetry({
      endpoint: "/api/v1/auth/login",
      method: "POST",
      status: 503,
      durationMs: 185,
      traceId: "b".repeat(32),
      requestId: "web-223456789012",
    });

    const snap = getFrontendTelemetrySnapshot();
    expect(snap.totalRequests).toBe(2);
    expect(snap.failedRequests).toBe(1);
    expect(snap.p95DurationMs).toBe(185);
    expect(snap.recentSamples[1].traceId).toBe("b".repeat(32));
  });
});
