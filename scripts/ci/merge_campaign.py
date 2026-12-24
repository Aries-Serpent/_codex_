#!/usr/bin/python3
"""Read-only-first merge campaign discovery and exact-SHA executor."""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.ci._token_resolver import resolve_credential
from scripts.ci.mission_preflight import preflight

GITHUB_API = "https://api.github.com"
DEFAULT_REPO = "Aries-Serpent/_codex_"


def _request_json(method: str, url: str, token: str, payload: dict[str, Any] | None = None) -> Any:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "codex-merge-campaign",
            "Content-Type": "application/json",
        },
        method=method,
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        if response.status == 204:
            return None
        return json.loads(response.read().decode("utf-8"))


def classify_pr(pr: dict[str, Any]) -> dict[str, Any]:
    base = str((pr.get("base") or {}).get("ref") or "")
    head = str((pr.get("head") or {}).get("ref") or "")
    owner = str(((pr.get("head") or {}).get("repo") or {}).get("owner", {}).get("login") or "")

    if base == "main" and head == "0D_base_":
        lane = "promotion"
        authorized = True
    elif base == "0D_base_" and head.startswith("dependabot/"):
        lane = "dependency-sub-pr"
        authorized = owner.lower() in {"aries-serpent", "dependabot", ""}
    elif base == "0D_base_" and head.startswith(("copilot/sub-pr-", "copilot/session-", "copilot/")):
        lane = "copilot-sub-pr"
        authorized = owner.lower() in {"aries-serpent", ""}
    elif base == "main" and head.startswith("dependabot/"):
        lane = "invalid-direct-main-sub-pr"
        authorized = False
    else:
        lane = "unknown"
        authorized = False

    return {
        "number": int(pr.get("number") or 0),
        "title": pr.get("title"),
        "base": base,
        "head": head,
        "head_sha": str((pr.get("head") or {}).get("sha") or ""),
        "mergeable": pr.get("mergeable"),
        "mergeable_state": pr.get("mergeable_state"),
        "lane": lane,
        "authorized": authorized,
        "url": pr.get("html_url"),
    }


def discover(repo: str) -> dict[str, Any]:
    cred = resolve_credential("read", repository=repo)
    pulls = _request_json("GET", f"{GITHUB_API}/repos/{repo}/pulls?state=open&per_page=100", cred.token)
    prs = [item for item in pulls if isinstance(item, dict)]
    classified = [classify_pr(pr) for pr in prs]
    return {
        "repo": repo,
        "open_count": len(classified),
        "prs": sorted(classified, key=lambda item: item["number"]),
    }


def execute_pr(repo: str, number: int, sha: str, dry_run: bool) -> dict[str, Any]:
    read_cred = resolve_credential("read", repository=repo)
    pr = _request_json("GET", f"{GITHUB_API}/repos/{repo}/pulls/{number}", read_cred.token)
    classification = classify_pr(pr)
    if classification["head_sha"].casefold() != sha.casefold():
        return {
            "number": number,
            "recommendation": "stop",
            "reason": "stale SHA",
            "expected_sha": sha,
            "live_sha": classification["head_sha"],
        }
    if classification["lane"] == "invalid-direct-main-sub-pr":
        return {
            "number": number,
            "recommendation": "fix",
            "reason": "dependency PR is routed directly to main; retarget to 0D_base_ first",
            "lane": classification["lane"],
        }
    if not classification["authorized"]:
        return {
            "number": number,
            "recommendation": "stop",
            "reason": "branch contract or owner is not authorized",
            "lane": classification["lane"],
        }

    report = preflight(repo, number, classification["base"] or "main", sha)
    recommendation = report.get("recommendation")
    if dry_run:
        return {
            "number": number,
            "recommendation": recommendation,
            "dry_run": True,
            "lane": classification["lane"],
            "head_sha": sha,
            "gate": report.get("gate"),
        }
    if recommendation != "merge" or not report.get("gate", {}).get("ready"):
        return {
            "number": number,
            "recommendation": recommendation,
            "dry_run": False,
            "lane": classification["lane"],
            "head_sha": sha,
            "gate": report.get("gate"),
        }

    write_cred = resolve_credential("pull_request_write", repository=repo)
    merge_result = _request_json(
        "PUT",
        f"{GITHUB_API}/repos/{repo}/pulls/{number}/merge",
        write_cred.token,
        {"commit_title": f"Merge PR #{number}", "commit_message": f"Merge PR #{number}\n\nAutomated exact-SHA integration; no skip directives.", "sha": sha, "merge_method": "squash"},
    )
    if not isinstance(merge_result, dict):
        return {"number": number, "recommendation": "stop", "reason": "merge response unavailable", "head_sha": sha}

    verified = _request_json("GET", f"{GITHUB_API}/repos/{repo}/pulls/{number}", read_cred.token)
    return {
        "number": number,
        "recommendation": "merge",
        "lane": classification["lane"],
        "head_sha": sha,
        "merge_sha": merge_result.get("sha"),
        "merged": merge_result.get("merged") is True,
        "verified_state": verified.get("state"),
        "verified_merged": verified.get("merged_at") is not None,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--discover", action="store_true")
    parser.add_argument("--execute-pr", type=int)
    parser.add_argument("--sha")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.discover:
            report = discover(args.repo)
        elif args.execute_pr:
            if not args.sha:
                report = {"number": args.execute_pr, "recommendation": "stop", "reason": "--sha is required"}
            else:
                report = execute_pr(args.repo, args.execute_pr, args.sha, args.dry_run)
        else:
            report = {"recommendation": "stop", "reason": "choose --discover or --execute-pr"}
    except Exception as exc:
        report = {"recommendation": "stop", "error": f"{type(exc).__name__}: {exc}"}

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report.get("recommendation") in {None, "merge", "wait"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
