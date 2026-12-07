#!/usr/bin/env python3
"""Catalog entrypoint for standalone state-bundle operations."""

from tools.state_bundle import *  # noqa: F403
from tools.state_bundle import main

if __name__ == "__main__":
    raise SystemExit(main())
