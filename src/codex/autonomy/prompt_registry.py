"""Compatibility import for the governance prompt registry."""

from .governance.prompt_registry import PromptMetadata, PromptRegistry, PromptRegistryError

__all__ = ["PromptMetadata", "PromptRegistry", "PromptRegistryError"]
