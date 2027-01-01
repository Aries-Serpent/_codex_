"""Deprecated compatibility facade for governance-scoped token resolution."""

from codex.autonomy.governance.token_broker import (
    CircuitBreakerRecord,
    CircuitBreakerState,
    TokenBroker,
    TokenBrokerError,
    TokenCircuitBreaker,
    TokenHealthCheck,
    TokenHealthChecker,
    TokenHealthStatus,
    TokenResolution,
    TokenRotationInfo,
    TokenRotationScheduler,
    TokenSource,
    _SOURCE_CEILING,
    _cc_level,
)

__all__ = [
    "CircuitBreakerRecord",
    "CircuitBreakerState",
    "TokenBroker",
    "TokenBrokerError",
    "TokenCircuitBreaker",
    "TokenHealthCheck",
    "TokenHealthChecker",
    "TokenHealthStatus",
    "TokenResolution",
    "TokenRotationInfo",
    "TokenRotationScheduler",
    "TokenSource",
]
