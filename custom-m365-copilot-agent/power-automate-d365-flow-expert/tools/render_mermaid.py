#!/usr/bin/env python3
"""Render Mermaid flowchart TD from a report or bare WDL JSON."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:
    from .analyze_flow_package import analyze_package, generate_mermaid, redact_secrets
except ImportError:
    from analyze_flow_package import (  # type: ignore[no-redef]
        analyze_package,
        generate_mermaid,
        redact_secrets,
    )


CATALOG_ROOT = Path(__file__).resolve().parents[2]


def resolve_output_path(output: str | Path) -> Path:
    """Resolve and enforce the M365 catalog-only output boundary."""
    output_path = Path(output).expanduser()
    if not output_path.is_absolute():
        output_path = Path.cwd() / output_path
    output_path = output_path.resolve()
    try:
        output_path.relative_to(CATALOG_ROOT.resolve())
    except ValueError as exc:
        raise ValueError(
            "Mermaid output must remain under custom-m365-copilot-agent/"
        ) from exc
    return output_path


def render_mermaid(input_path: str | Path) -> str:
    source = Path(input_path).expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(f"Input not found: {source}")

    if source.suffix.lower() == ".json":
        value = json.loads(source.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError("JSON report root must be an object")
        redacted_report = redact_secrets(value)
        if isinstance(redacted_report, dict) and (
            isinstance(redacted_report.get("flows"), list)
            or isinstance(redacted_report.get("actions"), list)
        ):
            mermaid = generate_mermaid(redacted_report)
            if isinstance(mermaid, str) and mermaid.strip():
                return mermaid.rstrip() + "\n"

    report = analyze_package(source)
    mermaid = report.get("mermaid")
    if isinstance(mermaid, str) and mermaid.strip():
        return mermaid.rstrip() + "\n"
    return generate_mermaid(report).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="JSON report, bare flow JSON, or package")
    parser.add_argument("--output", "-o", help="Optional .mmd output path")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        rendered = render_mermaid(args.input)
        output: str | None = None
        if args.output:
            output_path = resolve_output_path(args.output)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(rendered, encoding="utf-8")
            output = str(output_path)
    except (
        FileNotFoundError,
        OSError,
        ValueError,
        json.JSONDecodeError,
    ) as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, sort_keys=True))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(
            json.dumps(
                {"ok": True, "output": output, "mermaid": rendered},
                sort_keys=True,
            )
        )
    elif output:
        print(output)
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
