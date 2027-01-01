"""Deprecated forwarding module for :mod:`codex_ml_telemetry` health types.

Scheduled for removal in ``codex-ml 0.5.0``.
"""

from __future__ import annotations

try:
    from codex_ml_telemetry import HealthReport, HealthStatus
except ImportError:  # pragma: no cover - optional standalone package
    from dataclasses import dataclass
    from enum import StrEnum

    class HealthStatus(StrEnum):  # type: ignore[no-redef]
        HEALTHY = "healthy"
        DEGRADED = "degraded"
        UNHEALTHY = "unhealthy"

    @dataclass(frozen=True, slots=True)
    class HealthReport:  # type: ignore[no-redef]
        status: HealthStatus
        checks: dict[str, str]
        message: str = ""
        timestamp: str = ""

        def to_dict(self) -> dict[str, object]:
            return {
                "status": self.status.value,
                "timestamp": self.timestamp,
                "checks": dict(self.checks),
                "message": self.message,
            }


__all__ = ["HealthReport", "HealthStatus"]
