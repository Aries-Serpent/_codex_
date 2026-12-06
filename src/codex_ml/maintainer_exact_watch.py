"""Packaged exact-SHA CI watch entrypoint."""

from __future__ import annotations

import argparse
import json
import time


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="codex-exact-watch", description="Bounded exact-SHA CI watch")
    parser.add_argument("--repo", default="Aries-Serpent/_codex_")
    parser.add_argument("--pr", required=True, type=int)
    parser.add_argument("--base", choices=("0D_base_", "main"), required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--max-polls", type=int, default=6)
    parser.add_argument("--interval", type=float, default=30.0)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        from scripts.ci.mission_preflight import preflight
    except (ImportError, ModuleNotFoundError, AttributeError) as exc:
        report = {"recommendation": "stop", "error": f"source-only mission preflight unavailable: {type(exc).__name__}"}
        print(json.dumps(report, indent=2, sort_keys=True))
        return 3

    observations = []
    for poll in range(1, max(1, args.max_polls) + 1):
        report = preflight(args.repo, args.pr, args.base, args.sha)
        gate = report.get("gate") or {}
        required = gate.get("required_check") or {}
        observations.append({
            "poll": poll,
            "recommendation": report.get("recommendation"),
            "passed": int(required.get("passed", 0) or 0),
            "pending": int(required.get("pending", 0) or 0),
            "failed": int(required.get("failed", 0) or 0),
            "sha_match": report.get("sha_match"),
        })
        if report.get("recommendation") != "wait" or poll == args.max_polls:
            break
        time.sleep(args.interval)

    report = {"repo": args.repo, "pr": args.pr, "base": args.base, "sha": args.sha, "observations": observations}
    print(json.dumps(report, indent=2, sort_keys=True))
    recommendation = observations[-1]["recommendation"]
    return 0 if recommendation == "merge" else 2 if recommendation == "wait" else 1


if __name__ == "__main__":
    raise SystemExit(main())
