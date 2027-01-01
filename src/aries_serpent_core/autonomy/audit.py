"""Deprecated compatibility facade for codex.autonomy.governance.audit."""

from codex.autonomy.governance.audit import AuditLogger, AuditRecord, MetricsSnapshot, logger
from codex.autonomy.governance.registry import AutonomyRegistry

__all__ = [
    "AuditLogger",
    "AuditRecord",
    "AutonomyRegistry",
    "MetricsSnapshot",
    "logger",
]
