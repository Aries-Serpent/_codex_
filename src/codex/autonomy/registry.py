"""Compatibility import for the governance registry domain."""

from .governance.registry import (
    AutonomyMode,
    AutonomyPolicyError,
    AutonomyRegistry,
    ControlClass,
    MutationClass,
)

__all__ = ["AutonomyMode", "AutonomyPolicyError", "AutonomyRegistry", "ControlClass", "MutationClass"]
