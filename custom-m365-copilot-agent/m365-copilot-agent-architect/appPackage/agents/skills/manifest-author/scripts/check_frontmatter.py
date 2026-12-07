#!/usr/bin/env python3
"""Validate YAML-style frontmatter in one or more SKILL.md files."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def parse_frontmatter(path: Path) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise ValueError(f"{path}: missing opening frontmatter")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise ValueError(f"{path}: missing closing frontmatter")
    fields: dict[str, str] = {}
    for line in text[4:end].splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        fields[key.strip()] = value.strip().strip("\"'")
    if "name" not in fields or "description" not in fields:
        raise ValueError(f"{path}: name and description are required")
    return fields["name"], fields["description"]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("paths", nargs="+", type=Path)
    args = parser.parse_args()
    failed = False
    for path in args.paths:
        try:
            name, description = parse_frontmatter(path)
            print(f"{path}: {name}: {description}")
        except (OSError, ValueError) as exc:
            print(exc, file=sys.stderr)
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
