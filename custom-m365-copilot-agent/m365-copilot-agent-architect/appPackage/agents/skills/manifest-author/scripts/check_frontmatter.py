#!/usr/bin/env python3
"""Validate YAML-style frontmatter in one or more SKILL.md files."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


def parse_frontmatter(path: Path) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"\A---\s*\n(.*?)\n---(?:\s*\n|\s*$)", text, re.DOTALL)
    if not match:
        raise ValueError(f"{path}: missing YAML-style frontmatter")

    fields: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        if not key or not value:
            continue
        if value.startswith('"'):
            try:
                value = str(json.loads(value))
            except json.JSONDecodeError:
                pass
        elif len(value) >= 2 and value.startswith("'") and value.endswith("'"):
            value = value[1:-1]
        fields[key.lower()] = value

    name = fields.get("name", "").strip()
    description = fields.get("description", "").strip()
    if not name:
        raise ValueError(f"{path}: missing or empty name")
    if not description:
        raise ValueError(f"{path}: missing or empty description")
    if len(name) > 64:
        raise ValueError(f"{path}: name exceeds 64 characters")
    if len(description) > 1024:
        raise ValueError(f"{path}: description exceeds 1024 characters")
    return name, description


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
