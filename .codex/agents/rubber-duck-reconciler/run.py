#!/usr/bin/env python3
"""Read-only local runner for the Rubber-Duck Reconciler profile."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from aries_serpent_core.skills.assurance import (  # noqa: E402
    rubber_duck_adversarial_review,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the read-only rubber-duck/adversarial reconciler"
    )
    parser.add_argument("--payload", help="JSON object containing the review request")
    parser.add_argument("--payload-file", help="Read the JSON object from a file")
    args = parser.parse_args(argv)

    if args.payload and args.payload_file:
        parser.error("--payload and --payload-file are mutually exclusive")

    if args.payload:
        payload: Any = json.loads(args.payload)
    elif args.payload_file:
        payload = json.loads(Path(args.payload_file).read_text(encoding="utf-8"))
    else:
        payload = json.load(sys.stdin)
    if not isinstance(payload, dict):
        parser.error("payload must be a JSON object")

    result = rubber_duck_adversarial_review(payload)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
