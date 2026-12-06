#!/usr/bin/env python3
"""Bounded exact-SHA CI watch using mission preflight as the evidence core."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Callable, Mapping

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.ci.mission_preflight import preflight


def classify_check(check: Mapping[str, Any]) -> str:
    status = str(check.get("status") or "").strip().lower()
    conclusion = str(check.get("conclusion") or "").strip().lower()
    if status in {"queued", "in_progress", "waiting", "requested", "pending"}:
        return "pending"
    if conclusion in {"success", "neutral", "skipped", "pass", "passed"}:
        return conclusion if conclusion in {"neutral", "skipped"} else "passed"
    if conclusion == "startup_failure":
        return "startup_failure"
    if conclusion == "action_required":
        return "action_required"
    if conclusion == "cancelled":
        return "cancelled"
    if conclusion:
        return "failed"
    return "unknown"


def summarize_pending(check_rollup: object) -> dict[str, Any]:
    checks = []
    if isinstance(check_rollup, Mapping):
        raw = check_rollup.get("check_runs")
        if isinstance(raw, list):
            checks = [item for item in raw if isinstance(item, Mapping)]
    elif isinstance(check_rollup, list):
        checks = [item for item in check_rollup if isinstance(item, Mapping)]

    counts = {name: 0 for name in (
        "passed", "pending", "failed", "neutral", "skipped",
        "startup_failure", "action_required", "cancelled", "unknown",
    )}
    names: dict[str, list[str]] = {name: [] for name in counts}
    for check in checks:
        state = classify_check(check)
        counts[state] += 1
        name = str(check.get("name") or check.get("context") or "unnamed-check")
        names[state].append(name)
    return {**counts, "names": names}


def watch_exact_sha(
    repo: str,
    pr: int,
    base: str,
    sha: str,
    *,
    max_polls: int = 6,
    interval_seconds: float = 30.0,
    sleeper: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    if max_polls < 1:
        raise ValueError("max_polls must be at least 1")

    observations = []
    for poll in range(1, max_polls + 1):
        report = preflight(repo, pr, base, sha)
        required = report.get("gate", {}).get("required_check", {})
        observation = {
            "poll": poll,
            "recommendation": report.get("recommendation"),
            "head_sha": report.get("head_sha"),
            "sha_match": report.get("sha_match"),
            "passed": int(required.get("passed", 0) or 0),
            "pending": int(required.get("pending", 0) or 0),
            "failed": int(required.get("failed", 0) or 0),
            "failed_names": list(required.get("failures", []) or []),
            "unresolved_threads": report.get("unresolved_threads"),
        }
        observations.append(observation)
        if report.get("recommendation") != "wait":
            return {"repo": repo, "pr": pr, "base": base, "requested_sha": sha, "terminal": True, "observations": observations, "latest": report}
        if poll < max_polls:
            sleeper(interval_seconds)

    return {"repo": repo, "pr": pr, "base": base, "requested_sha": sha, "terminal": False, "observations": observations, "latest": observations[-1]}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default="Aries-Serpent/_codex_")
    parser.add_argument("--pr", required=True, type=int)
    parser.add_argument("--base", choices=("0D_base_", "main"), required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--max-polls", type=int, default=6)
    parser.add_argument("--interval", type=float, default=30.0)
    parser.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = watch_exact_sha(
            args.repo,
            args.pr,
            args.base,
            args.sha,
            max_polls=args.max_polls,
            interval_seconds=args.interval,
        )
    except Exception as exc:
        report = {"repo": args.repo, "pr": args.pr, "sha": args.sha, "recommendation": "stop", "error": f"{type(exc).__name__}: {exc}"}

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(json.dumps(report, indent=2, sort_keys=True))

    recommendation = report.get("recommendation") or report.get("latest", {}).get("recommendation")
    if recommendation == "merge":
        return 0
    if recommendation == "wait" or (report.get("terminal") is False):
        return 2
    if recommendation == "fix":
        return 1
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
