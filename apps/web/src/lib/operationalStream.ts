import { API_BASE_URL } from "@/lib/api";
import type { DataProvenance } from "@/lib/provenance";

export type OperationalStreamStatus = "connecting" | "live" | "reconnecting" | "offline" | "stopped";

export interface OperationalStreamEvent {
  sequence_no: number;
  event_id: string;
  schema_version: string;
  event_type: string;
  district_code: string;
  aggregate_type: string;
  aggregate_id: string;
  severity: "info" | "warning" | "high" | "critical";
  provenance: DataProvenance;
  correlation_id: string;
  causation_id: string | null;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface ParsedSseFrame {
  id?: string;
  event?: string;
  data?: string;
  retry?: number;
}

export function parseSseChunk(buffer: string): {
  events: ParsedSseFrame[];
  remainder: string;
} {
  const normalized = buffer.replace(/\r\n/g, "\n");
  const blocks = normalized.split("\n\n");
  const remainder = blocks.pop() ?? "";
  const events: ParsedSseFrame[] = [];

  for (const block of blocks) {
    if (!block.trim()) continue;
    const frame: ParsedSseFrame = {};
    const dataLines: string[] = [];

    for (const line of block.split("\n")) {
      if (!line || line.startsWith(":")) continue;
      const sep = line.indexOf(":");
      const field = sep === -1 ? line : line.slice(0, sep);
      const rawValue = sep === -1 ? "" : line.slice(sep + 1);
      const value = rawValue.startsWith(" ") ? rawValue.slice(1) : rawValue;

      if (field === "id") frame.id = value;
      else if (field === "event") frame.event = value;
      else if (field === "data") dataLines.push(value);
      else if (field === "retry") {
        const parsedRetry = Number.parseInt(value, 10);
        if (Number.isFinite(parsedRetry) && parsedRetry > 0) {
          frame.retry = parsedRetry;
        }
      }
    }

    if (dataLines.length > 0) {
      frame.data = dataLines.join("\n");
      events.push(frame);
    }
  }

  return { events, remainder };
}

export function computeStreamReconnectDelayMs(
  attempt: number,
  baseMs = 1500,
  maxMs = 30_000,
  rng: () => number = Math.random
): number {
  const exp = Math.min(maxMs, baseMs * Math.pow(2, Math.max(0, attempt - 1)));
  // Add bounded [0%, +25%] jitter to prevent valley-wide reconnect storms
  const jitter = exp * 0.25 * Math.max(0, Math.min(1, rng()));
  return Math.min(maxMs, Math.round(exp + jitter));
}

export interface OperationalStreamOptions {
  districtCode: string;
  accessToken: string;
  streamChannel?: "stream" | "citizen-stream";
  initialCursor?: number;
  baseReconnectMs?: number;
  maxReconnectMs?: number;
  fetchImpl?: typeof fetch;
  onEvent: (event: OperationalStreamEvent) => void;
  onStatusChange?: (status: OperationalStreamStatus) => void;
}

export interface OperationalStreamController {
  stop: () => void;
  getLastSequenceNo: () => number;
}

export function createOperationalEventStream(
  options: OperationalStreamOptions
): OperationalStreamController {
  const fetchFn = options.fetchImpl ?? fetch;
  const baseMs = options.baseReconnectMs ?? 1500;
  const maxMs = options.maxReconnectMs ?? 30_000;

  let stopped = false;
  let lastSequenceNo = options.initialCursor ?? 0;
  let reconnectAttempt = 0;
  let serverRetryHintMs: number | null = null;
  let abortController: AbortController | null = null;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;

  const setStatus = (st: OperationalStreamStatus) => {
    options.onStatusChange?.(st);
  };

  const clearTimer = () => {
    if (reconnectTimer !== null) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
  };

  const scheduleReconnect = () => {
    if (stopped) return;
    if (typeof navigator !== "undefined" && navigator.onLine === false) {
      setStatus("offline");
      return;
    }
    reconnectAttempt += 1;
    setStatus("reconnecting");
    const delay = computeStreamReconnectDelayMs(
      reconnectAttempt,
      serverRetryHintMs ?? baseMs,
      maxMs
    );
    clearTimer();
    reconnectTimer = setTimeout(() => {
      void connect();
    }, delay);
  };

  const connect = async () => {
    if (stopped) return;
    if (typeof navigator !== "undefined" && navigator.onLine === false) {
      setStatus("offline");
      return;
    }

    abortController = new AbortController();
    setStatus(reconnectAttempt === 0 ? "connecting" : "reconnecting");

    try {
      const headers: Record<string, string> = {
        Authorization: `Bearer ${options.accessToken}`,
        Accept: "text/event-stream",
      };
      if (lastSequenceNo > 0) {
        headers["Last-Event-ID"] = String(lastSequenceNo);
      }

      const channel = options.streamChannel ?? "stream";
      const res = await fetchFn(
        `${API_BASE_URL}/events/districts/${options.districtCode}/${channel}`,
        {
          method: "GET",
          headers,
          signal: abortController.signal,
        }
      );

      if (res.status === 401 || res.status === 403) {
        // Stop retrying on auth/RBAC denial instead of hammering backend
        stopped = true;
        setStatus("stopped");
        return;
      }

      if (!res.ok || !res.body) {
        scheduleReconnect();
        return;
      }

      reconnectAttempt = 0;
      setStatus("live");

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (!stopped) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const { events, remainder } = parseSseChunk(buffer);
        buffer = remainder;

        for (const frame of events) {
          if (frame.retry) serverRetryHintMs = frame.retry;
          if (frame.id) {
            const parsedId = Number.parseInt(frame.id, 10);
            if (Number.isFinite(parsedId) && parsedId > lastSequenceNo) {
              lastSequenceNo = parsedId;
            }
          }
          if (!frame.data || frame.event === "connected") continue;
          try {
            const parsed = JSON.parse(frame.data) as OperationalStreamEvent;
            if (typeof parsed.sequence_no === "number" && parsed.sequence_no > lastSequenceNo) {
              lastSequenceNo = parsed.sequence_no;
            }
            options.onEvent(parsed);
          } catch {
            // Ignore malformed event payload safely without tearing down stream
          }
        }
      }

      if (!stopped) {
        scheduleReconnect();
      }
    } catch {
      if (!stopped) {
        scheduleReconnect();
      }
    }
  };

  const handleOnline = () => {
    if (!stopped) {
      reconnectAttempt = 0;
      clearTimer();
      void connect();
    }
  };

  const handleOffline = () => {
    if (!stopped) {
      abortController?.abort();
      clearTimer();
      setStatus("offline");
    }
  };

  if (typeof window !== "undefined") {
    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
  }

  void connect();

  return {
    stop() {
      stopped = true;
      clearTimer();
      abortController?.abort();
      if (typeof window !== "undefined") {
        window.removeEventListener("online", handleOnline);
        window.removeEventListener("offline", handleOffline);
      }
      setStatus("stopped");
    },
    getLastSequenceNo() {
      return lastSequenceNo;
    },
  };
}
