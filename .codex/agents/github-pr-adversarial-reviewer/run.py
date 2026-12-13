#!/usr/bin/env python3
"""Read-only runner for the GitHub PR Adversarial Reviewer profile."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from scripts.ci.github_pr_adversarial_review import (
    build_safe_cli_error,
    build_safe_cli_markdown,
    build_safe_cli_output,
    load_fixture,
    run_adversarial_pr_review,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--payload", help="JSON object containing the review request")
    parser.add_argument("--payload-file", help="Read the JSON object from a file")
    parser.add_argument("--fixture", type=Path)
    parser.add_argument("--output", type=Path, help="Write redacted Markdown review details")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    if sum(bool(value) for value in (args.payload, args.payload_file, args.fixture)) > 1:
        parser.error("--payload, --payload-file, and --fixture are mutually exclusive")

    try:
        if args.fixture:
            payload: dict[str, Any] = load_fixture(args.fixture)
        elif args.payload:
            parsed = json.loads(args.payload)
            if not isinstance(parsed, dict):
                parser.error("payload must be a JSON object")
            payload = parsed
        elif args.payload_file:
            parsed = json.loads(Path(args.payload_file).read_text(encoding="utf-8"))
            if not isinstance(parsed, dict):
                parser.error("payload-file must contain a JSON object")
            payload = parsed
        else:
            parsed = json.load(sys.stdin)
            if not isinstance(parsed, dict):
                parser.error("stdin payload must be a JSON object")
            payload = parsed

        result = run_adversarial_pr_review(payload, supplied=None)
        safe_output = build_safe_cli_output(result)
        if args.output:
            args.output.write_text(build_safe_cli_markdown(result), encoding="utf-8")
        if args.json:
            print(json.dumps(safe_output, indent=2, sort_keys=True))
        else:
            print(
                "Adversarial PR review completed. "
                "Use --output to write redacted Markdown review details.",
                end="\n",
            )
        return 0
    except (
        OSError,
        RuntimeError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        json.JSONDecodeError,
    ) as exc:
        print(json.dumps(build_safe_cli_error(exc), sort_keys=True))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
