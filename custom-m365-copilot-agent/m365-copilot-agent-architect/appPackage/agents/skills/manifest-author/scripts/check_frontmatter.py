#!/usr/bin/env python3
"""Validate YAML-style frontmatter in one or more SKILL.md files."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SKILL_NAME_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$")


def reject_duplicate_yaml_keys(path: Path, raw_yaml: str) -> None:
    """Reject duplicate top-level mapping keys without external YAML dependencies."""
    seen: set[str] = set()
    for line in raw_yaml.splitlines():
        match = re.match(r"""^\s*(?P<key>[A-Za-z0-9_-]+|"[^"]+"|'[^']+')\s*:""", line)
        if not match:
            continue
        key = match.group("key").strip("\"'")
        normalized = key.lower()
        if normalized in seen:
            raise ValueError(f"{path}: SKILL.md front matter contains duplicate key: {key}")
        seen.add(normalized)


def parse_frontmatter(path: Path) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"\A---\s*\n(.*?)\n---(?:\s*\n|\s*$)", text, re.DOTALL)
    if not match:
        raise ValueError(f"{path}: missing YAML-style frontmatter")

    reject_duplicate_yaml_keys(path, match.group(1))

    fields: dict[str, str] = {}
    seen_keys: set[str] = set()
    for line in match.group(1).splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        if key in seen_keys:
            raise ValueError(f"{path}: SKILL.md front matter contains duplicate key: {key}")
        seen_keys.add(key)
        if not key or not value:
            continue
        if value.startswith('"'):
            raw_value = value
            try:
                value = str(json.loads(value))
            except json.JSONDecodeError:
                # Preserve malformed JSON-quoted text as-is for tolerant
                # frontmatter parsing instead of silently dropping it.
                value = raw_value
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
    if not SKILL_NAME_PATTERN.fullmatch(name):
        raise ValueError(
            f"{path}: name must use lowercase ASCII letters, digits, and single hyphens"
        )
    if "--" in name:
        raise ValueError(f"{path}: name must not contain consecutive hyphens")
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
