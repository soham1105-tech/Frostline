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
                "db_pool": db_pool or {},
            }


metrics_registry = MetricsRegistry()
