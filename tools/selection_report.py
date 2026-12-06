#!/usr/bin/env python3
"""Compatibility entry point for the canonical selection report tool."""

from __future__ import annotations

import runpy
from pathlib import Path


if __name__ == "__main__":
    canonical = Path(__file__).resolve().parents[1] / "src" / "tools" / "selection_report.py"
    runpy.run_path(str(canonical), run_name="__main__")
