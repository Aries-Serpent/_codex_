"""Deprecated compatibility facade; canonical code lives in codex.autonomy.governance."""

from codex.autonomy.governance.registry import (
    AutonomyMode,
    AutonomyPolicyError,
    AutonomyRegistry,
    ControlClass,
    MutationClass,
)

__all__ = ["AutonomyMode", "AutonomyPolicyError", "AutonomyRegistry", "ControlClass", "MutationClass"]
