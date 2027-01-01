"""Compatibility import for the governance audit domain."""

from .governance.audit import AuditLogger, AuditRecord, MetricsSnapshot, logger
from .registry import AutonomyRegistry

__all__ = [
    "AuditLogger",
    "AuditRecord",
    "AutonomyRegistry",
    "MetricsSnapshot",
    "logger",
]
