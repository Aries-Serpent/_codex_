"""Compatibility import for the governance audit domain."""

from .governance.audit import AuditLogger, AuditRecord, MetricsSnapshot, logger

__all__ = ["AuditLogger", "AuditRecord", "MetricsSnapshot"]
