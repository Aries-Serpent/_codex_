#!/usr/bin/env python3
"""State-bundle compatibility entrypoint for the Agent Architect workspace."""

from __future__ import annotations

import importlib.util
from pathlib import Path

CATALOG_ROOT = Path(__file__).resolve().parents[2]
CANONICAL = CATALOG_ROOT / "tools" / "state_bundle.py"
SPEC = importlib.util.spec_from_file_location(
    "_m365_catalog_state_bundle",
    CANONICAL,
)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError(f"Cannot load state-bundle module: {CANONICAL}")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

for _name in dir(MODULE):
    if not _name.startswith("_"):
        globals()[_name] = getattr(MODULE, _name)

__all__ = getattr(MODULE, "__all__", [])

if __name__ == "__main__":
    raise SystemExit(MODULE.main())
