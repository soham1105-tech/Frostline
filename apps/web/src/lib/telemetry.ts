/**
 * Lightweight browser W3C Trace Context (traceparent) propagation and bounded API telemetry.
 * Zero third-party collector dependency; works completely offline and propagates trace IDs
 * end-to-end into FastAPI, PostgreSQL spans, and transactional outbox events.
 */

export interface FrontendTelemetrySample {
  endpoint: string;
  method: string;
  status: number;
  durationMs: number;
  traceId: string;
  requestId: string;
  recordedAt: string;
}

export interface FrontendTelemetrySnapshot {
  totalRequests: number;
  failedRequests: number;
  errorRate: number;
  p50DurationMs: number;
  p95DurationMs: number;
  recentSamples: FrontendTelemetrySample[];
}

const MAX_SAMPLES = 100;
let samples: FrontendTelemetrySample[] = [];
let totalRequests = 0;
let failedRequests = 0;

function randomHex(byteCount: number): string {
  const bytes = new Uint8Array(byteCount);
  if (typeof crypto !== "undefined" && typeof crypto.getRandomValues === "function") {
    crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < byteCount; i++) {
      bytes[i] = Math.floor(Math.random() * 256);
    }
  }
  // Ensure trace/span IDs are never all-zero per W3C Trace Context spec
  if (bytes.every((b) => b === 0)) {
    bytes[byteCount - 1] = 1;
  }
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

export function generateTraceparent(): string {
  const traceId = randomHex(16);
  const spanId = randomHex(8);
  return `00-${traceId}-${spanId}-01`;
}

export function buildTraceHeaders(): { traceparent: string; "X-Request-ID": string } {
  return {
    traceparent: generateTraceparent(),
    "X-Request-ID": `web-${randomHex(8)}`,
  };
}

export function recordApiTelemetry(
  sample: Omit<FrontendTelemetrySample, "recordedAt">
): void {
  totalRequests += 1;
  if (sample.status === 0 || sample.status >= 500) {
    failedRequests += 1;
  }
  samples.push({
    ...sample,
    recordedAt: new Date().toISOString(),
  });
  if (samples.length > MAX_SAMPLES) {
    samples = samples.slice(samples.length - MAX_SAMPLES);
  }
}

function percentile(values: number[], pct: number): number {
  if (values.length === 0) return 0;
  const sorted = [...values].sort((a, b) => a - b);
  const idx = Math.min(sorted.length - 1, Math.max(0, Math.ceil((pct / 100) * sorted.length) - 1));
  return Math.round(sorted[idx]);
}

export function getFrontendTelemetrySnapshot(): FrontendTelemetrySnapshot {
  const durations = samples.map((s) => s.durationMs);
  return {
    totalRequests,
    failedRequests,
    errorRate: totalRequests > 0 ? Number((failedRequests / totalRequests).toFixed(4)) : 0,
    p50DurationMs: percentile(durations, 50),
    p95DurationMs: percentile(durations, 95),
    recentSamples: [...samples],
  };
}

export function resetFrontendTelemetryForTests(): void {
  samples = [];
  totalRequests = 0;
  failedRequests = 0;
}
