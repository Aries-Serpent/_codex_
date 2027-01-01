#!/usr/bin/env python3
"""Compatibility adapter for package-owned changed-file test routing."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Iterable

from codex.autonomy.planning.impact import changed_files as package_changed_files
from codex.autonomy.planning.impact import route_files

REPO_ROOT = Path(__file__).resolve().parents[2]


def changed_files(
    base: str | None = None,
    head: str | None = None,
    explicit: Iterable[str] | None = None,
) -> list[str]:
    return package_changed_files(REPO_ROOT, base=base, head=head, explicit=explicit)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base")
    parser.add_argument("--head")
    parser.add_argument("--changed-file", action="append", dest="changed_files")
    parser.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    files = changed_files(args.base, args.head, args.changed_files)
    print(json.dumps(route_files(files), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
