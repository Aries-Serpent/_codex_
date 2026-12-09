#!/usr/bin/env python3
"""Render a concise project overview from the local workspace."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CATALOG_ROOT = PROJECT_ROOT.parent
DEFAULT_OUTPUT = PROJECT_ROOT / "docs" / "generated-overview.md"


def require_catalog_output(output: str | Path) -> Path:
    path = Path(output).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    resolved = path.resolve()
    try:
        resolved.relative_to(CATALOG_ROOT.resolve())
    except ValueError as exc:
        raise ValueError(
            "Rendered documentation output must remain under custom-m365-copilot-agent/"
        ) from exc
    return resolved


def render_overview(source: str | Path) -> str:
    root = Path(source).expanduser().resolve()
    app_package = root / "appPackage"
    if (root / "manifest.json").is_file():
        app_package = root

    skill_dir = app_package / "agents" / "skills"
    skills = (
        sorted(
            path.name
            for path in skill_dir.iterdir()
            if path.is_dir() and (path / "SKILL.md").is_file()
        )
        if skill_dir.is_dir()
        else []
    )

    tool_dir = root / "tools"
    tools = (
        sorted(path.stem for path in tool_dir.glob("*.py"))
        if tool_dir.is_dir()
        else []
    )

    lines = [
        "# Generated Workspace Overview",
        "",
        "## Agent",
        "",
        "- Package: `m365-copilot-agent-architect`",
        "- Fixed GUID: `f2b0b3c4-9d4a-4e22-9fbd-2cf5c1a84df1`",
        "- Live actions: none",
        "",
        "## Skills",
        "",
    ]
    lines.extend(f"- `{name}`" for name in skills)
    lines.extend(["", "## Tools", ""])
    lines.extend(f"- `{name}.py`" for name in tools)
    lines.extend(
        [
            "",
            "## Validation",
            "",
            "Run `python tools/build_package.py`, then "
            + "`python tools/validate_package.py "
            + "appPackage/build/m365-copilot-agent-architect.zip`.",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", "-s", default=str(PROJECT_ROOT))
    parser.add_argument("--output", "-o", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    try:
        rendered = render_overview(args.source)
        output = require_catalog_output(args.output)
        if args.check:
            changed = (
                not output.is_file()
                or output.read_text(encoding="utf-8") != rendered
            )
            result = {"output": str(output), "changed": changed}
            if changed:
                print("DOCUMENTATION OUT OF DATE", file=sys.stderr)
                return 1
        else:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered, encoding="utf-8")
            result = {"output": str(output), "changed": True}
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result, sort_keys=True))
    else:
        print(f"Rendered {result['output']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
