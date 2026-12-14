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
    safe_statuses = {"pass", "fail", "blocked", "unknown", "inconclusive"}
    safe_convergences = {
        "converged_for_authorized_decision",
        "stop_safely",
        "continue",
        "continue_bounded",
        "irreducible_uncertainty",
    }
    safe_result = {
        "status": (result.get("status") if result.get("status") in safe_statuses else "unknown"),
        "convergence": (
            result.get("convergence")
            if result.get("convergence") in safe_convergences
            else "continue"
        ),
        "approval_authority": False,
        "execution_authorized": False,
        "patch_authored": False,
        "mutation_authorized": False,
        "publication_authorized": False,
        "authenticated_review": False,
        "production_proof": False,
        "finding_count": (
            sum(
                len(lane.get("findings"))
                for lane in result.get("lane_outputs", [])
                if isinstance(lane, dict) and isinstance(lane.get("findings"), list)
            )
            + len(result.get("blockers"))
            if isinstance(result.get("blockers"), list)
            else sum(
                len(lane.get("findings"))
                for lane in result.get("lane_outputs", [])
                if isinstance(lane, dict) and isinstance(lane.get("findings"), list)
            )
        ),
        "lane_output_count": (
            len(result.get("lane_outputs")) if isinstance(result.get("lane_outputs"), list) else 0
        ),
        "blocker_count": (
            len(result.get("blockers")) if isinstance(result.get("blockers"), list) else 0
        ),
    }
    print(json.dumps(safe_result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
