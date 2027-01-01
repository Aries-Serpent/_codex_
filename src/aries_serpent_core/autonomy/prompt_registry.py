"""Deprecated compatibility facade for the canonical prompt registry."""

from codex.autonomy.governance.prompt_registry import (
    PromptMetadata,
    PromptRegistry,
    PromptRegistryError,
)

__all__ = ["PromptMetadata", "PromptRegistry", "PromptRegistryError"]
