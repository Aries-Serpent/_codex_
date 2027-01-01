"""
Server Module

This module provides functionality for server.

Usage:
    from telemetry.server import ...

Classes:
    [To be documented]

Functions:
    [To be documented]

Author: Codex Team
"""

from __future__ import annotations

import logging
from typing import Any

try:
    from codex_ml_telemetry import render_prometheus as _standalone_render_prometheus
    from codex_ml_telemetry import start_metrics_server as _standalone_start_metrics_server
except ImportError:  # pragma: no cover - optional compatibility package
    _standalone_render_prometheus = None
    _standalone_start_metrics_server = None

try:  # optional dependency
    from prometheus_client import REGISTRY, generate_latest, start_http_server

    _HAS_PROM = True
except ImportError:  # pragma: no cover - optional
    REGISTRY = None
    generate_latest = None
    start_http_server = None
    _HAS_PROM = False

logger = logging.getLogger(__name__)


def render_prometheus(registry: Any = None) -> str:
    """Render metrics in monolith-only installations."""

    if _standalone_render_prometheus is not None:
        return _standalone_render_prometheus(registry)
    if generate_latest is None:
        return "# prometheus_client not installed\n"

    target = REGISTRY if registry is None else registry
    payload = generate_latest(target)
    return payload.decode("utf-8")


def start_metrics_server(port: int = 8000, addr: str = "127.0.0.1") -> Any:
    """Start a Prometheus metrics server if ``prometheus_client`` is available.

    Returns ``True`` if the server started, ``False`` if the dependency is missing.

    Note: The default address binds to localhost for safer defaults. For container
    or cluster deployments that require external scraping, explicitly pass
    addr="0.0.0.0".
    """
    if _standalone_start_metrics_server is not None:
        return _standalone_start_metrics_server(port, addr)
    if not _HAS_PROM:
        logger.error("prometheus_client is not installed; metrics server unavailable")
        return False
    try:
        start_http_server(port, addr)
    except OSError as exc:  # pragma: no cover - defensive
        logger.error("failed to start metrics server: %s", exc)
        return False
    return True


__all__ = ["render_prometheus", "start_metrics_server"]
