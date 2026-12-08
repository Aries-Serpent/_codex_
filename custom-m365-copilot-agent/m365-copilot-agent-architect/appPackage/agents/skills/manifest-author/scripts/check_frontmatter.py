#!/usr/bin/env python3
"""Validate YAML-style frontmatter in one or more SKILL.md files."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

CATALOG_ROOT = Path(__file__).resolve().parents[6]
CATALOG_TOOLS = CATALOG_ROOT / "tools"
if str(CATALOG_TOOLS) not in sys.path:
    sys.path.insert(0, str(CATALOG_TOOLS))

from skill_validation import (  # type: ignore[import-not-found]  # noqa: E402
    SkillValidationError,
    parse_skill_markdown,
)


def parse_frontmatter(path: Path) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8")
    try:
        name, description, _body = parse_skill_markdown(text)
        return name, description
    except SkillValidationError as exc:
        raise ValueError(f"{path}: {exc}") from exc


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
