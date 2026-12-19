"""In-process structured operational metrics registry for FROSTLINE API."""

from __future__ import annotations

import math
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from threading import Lock
from typing import Any


@dataclass
class SchedulerMetrics:
    enabled: bool = False
    total_runs: int = 0
    total_failures: int = 0
    consecutive_failures: int = 0
    last_run_at: str | None = None
    last_status: str = "idle"
    last_error: str | None = None


@dataclass
class AgentMetrics:
    total_invocations: int = 0
    bedrock_successes: int = 0
    deterministic_fallbacks: int = 0
    guardrail_blocks: int = 0
    output_guardrail_corrections: int = 0
    retries_total: int = 0
    throttles_total: int = 0
    timeouts_total: int = 0
    failures_total: int = 0
    tool_calls_total: int = 0
    estimated_input_tokens_total: int = 0
    estimated_output_tokens_total: int = 0
    last_invocation_at: str | None = None


@dataclass
class MetricsRegistry:
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    _lock: Lock = field(default_factory=Lock)
    _requests_total: int = 0
    _status_counts: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    _route_latencies_ms: dict[str, deque[float]] = field(
        default_factory=lambda: defaultdict(lambda: deque(maxlen=250))
    )
    _errors_total: int = 0
    scheduler: SchedulerMetrics = field(default_factory=SchedulerMetrics)
    agent: AgentMetrics = field(default_factory=AgentMetrics)

    def record_http(self, *, route_key: str, status_code: int, duration_ms: float) -> None:
        with self._lock:
            self._requests_total += 1
            status_bucket = f"{status_code // 100}xx"
            self._status_counts[status_bucket] += 1
            if status_code >= 500:
                self._errors_total += 1
            self._route_latencies_ms[route_key].append(round(duration_ms, 2))

    def record_scheduler_run(self, *, success: bool, error: str | None = None) -> None:
        with self._lock:
            self.scheduler.total_runs += 1
            self.scheduler.last_run_at = datetime.now(UTC).isoformat()
            if success:
                self.scheduler.consecutive_failures = 0
                self.scheduler.last_status = "ok"
                self.scheduler.last_error = None
            else:
                self.scheduler.total_failures += 1
                self.scheduler.consecutive_failures += 1
                self.scheduler.last_status = "error"
                self.scheduler.last_error = (error or "unknown_error")[:200]

    def record_agent_event(
        self,
        *,
        outcome: str,
        tool_calls: int = 0,
        retries: int = 0,
        input_tokens: int = 0,
        output_tokens: int = 0,
        output_guardrail_hits: int = 0,
    ) -> None:
        with self._lock:
            self.agent.total_invocations += 1
            self.agent.tool_calls_total += tool_calls
            self.agent.retries_total += retries
            self.agent.estimated_input_tokens_total += input_tokens
            self.agent.estimated_output_tokens_total += output_tokens
            self.agent.output_guardrail_corrections += output_guardrail_hits
            self.agent.last_invocation_at = datetime.now(UTC).isoformat()
            if outcome == "bedrock_success":
                self.agent.bedrock_successes += 1
            elif outcome == "deterministic_fallback":
                self.agent.deterministic_fallbacks += 1
            elif outcome == "guardrail_blocked":
                self.agent.guardrail_blocks += 1
            elif outcome == "throttled":
                self.agent.throttles_total += 1
                self.agent.failures_total += 1
            elif outcome == "timeout":
                self.agent.timeouts_total += 1
                self.agent.failures_total += 1
            else:
                self.agent.failures_total += 1

    @staticmethod
    def _percentile(samples: list[float], pct: float) -> float:
        if not samples:
            return 0.0
        ordered = sorted(samples)
        idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
        return round(ordered[idx], 2)

    def snapshot(self, *, db_pool: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._lock:
            now = datetime.now(UTC)
            routes: dict[str, dict[str, Any]] = {}
            for key, values in self._route_latencies_ms.items():
                sample_list = list(values)
                routes[key] = {
                    "samples": len(sample_list),
                    "p50_ms": self._percentile(sample_list, 50),
                    "p95_ms": self._percentile(sample_list, 95),
                    "max_ms": round(max(sample_list), 2) if sample_list else 0.0,
                }
            return {
                "service": "frostline-api",
                "uptime_seconds": round((now - self.started_at).total_seconds(), 1),
                "collected_at": now.isoformat(),
                "http": {
                    "requests_total": self._requests_total,
                    "server_errors_total": self._errors_total,
                    "status_buckets": dict(self._status_counts),
                    "routes": routes,
                },
                "weather_scheduler": {
                    "enabled": self.scheduler.enabled,
                    "total_runs": self.scheduler.total_runs,
                    "total_failures": self.scheduler.total_failures,
                    "consecutive_failures": self.scheduler.consecutive_failures,
                    "last_run_at": self.scheduler.last_run_at,
                    "last_status": self.scheduler.last_status,
                    "last_error": self.scheduler.last_error,
                },
                "agent": {
                    "total_invocations": self.agent.total_invocations,
                    "bedrock_successes": self.agent.bedrock_successes,
                    "deterministic_fallbacks": self.agent.deterministic_fallbacks,
                    "guardrail_blocks": self.agent.guardrail_blocks,
                    "output_guardrail_corrections": self.agent.output_guardrail_corrections,
                    "retries_total": self.agent.retries_total,
                    "throttles_total": self.agent.throttles_total,
                    "timeouts_total": self.agent.timeouts_total,
                    "failures_total": self.agent.failures_total,
                    "tool_calls_total": self.agent.tool_calls_total,
                    "estimated_input_tokens_total": self.agent.estimated_input_tokens_total,
                    "estimated_output_tokens_total": self.agent.estimated_output_tokens_total,
                    "last_invocation_at": self.agent.last_invocation_at,
                },
                "db_pool": db_pool or {},
            }


metrics_registry = MetricsRegistry()
