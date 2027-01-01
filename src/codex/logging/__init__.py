"""Codex logging compatibility module.

This module provides backward compatibility by re-exporting from
``aries_serpent_core.logging`` while preserving the legacy ``codex.logging``
import namespace used by the test suite.
"""

from __future__ import annotations

from importlib import import_module
from pathlib import Path

_pkg_root = Path(__file__).resolve().parent
_migrated_root = _pkg_root.parent.parent / "aries_serpent_core" / "logging"

__path__ = [str(_pkg_root)]
if _migrated_root.is_dir():
    __path__.append(str(_migrated_root))

from aries_serpent_core.logging import *  # noqa: F401, F403
from aries_serpent_core.logging.adapter import (
    LoggerAdapter,
    NullLogger,
    get_default_logger,
    set_default_logger,
)

__all__ = [
    "LoggerAdapter",
    "NullLogger",
    "get_default_logger",
    "set_default_logger",
    "session_logger",  # noqa: F405
    "structured_logger",  # noqa: F405
]


def __getattr__(name: str) -> object:
    if name not in {"session_logger", "structured_logger"}:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module = import_module(f".{name}", __name__)
    globals()[name] = module
    return module


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
