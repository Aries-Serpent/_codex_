"""Deprecated forwarding module for :mod:`codex_ml_telemetry` export helpers.

Scheduled for removal in ``codex-ml 0.5.0``.
"""

from __future__ import annotations

try:
    from codex_ml_telemetry import render_prometheus
except ImportError:  # pragma: no cover - optional standalone package
    try:
        from prometheus_client import REGISTRY, generate_latest
    except ImportError:  # pragma: no cover - optional dependency
        REGISTRY = None
        generate_latest = None

    def render_prometheus(registry=None):
        """Render metrics for monolith-only installations."""

        if generate_latest is None:
            return "# prometheus_client not installed\n"

        target = REGISTRY if registry is None else registry
        payload = generate_latest(target)
        return payload.decode("utf-8")


__all__ = ["render_prometheus"]
