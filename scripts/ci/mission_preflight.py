#!/usr/bin/env python3
"""Live, bounded mission preflight for an exact pull-request head."""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Mapping

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.ci._token_resolver import resolve_credential
from scripts.ci.copilot_merge_gate import evaluate_merge_gate

GITHUB_API = "https://api.github.com"
DEFAULT_REPO = "Aries-Serpent/_codex_"


def _get_json(url: str, token: str) -> Any:
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "codex-mission-preflight",
        },
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def _post_json(url: str, token: str, payload: Mapping[str, Any]) -> Any:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "codex-mission-preflight",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def _unresolved_review_threads(token: str, owner: str, name: str, number: int) -> int:
    query = """
    query($owner: String!, $name: String!, $number: Int!, $cursor: String) {
      repository(owner: $owner, name: $name) {
        pullRequest(number: $number) {
          reviewThreads(first: 100, after: $cursor) {
            pageInfo { hasNextPage endCursor }
            nodes { isResolved isOutdated }
          }
        }
      }
    }
    """
    unresolved = 0
    cursor = None
    for _ in range(100):
        result = _post_json(
            f"{GITHUB_API}/graphql",
            token,
            {
                "query": query,
                "variables": {"owner": owner, "name": name, "number": number, "cursor": cursor},
            },
        )
        if result.get("errors"):
            raise RuntimeError("GitHub GraphQL returned errors while resolving review threads")
        payload = result.get("data", {}).get("repository", {}).get("pullRequest", {})
        connection = payload.get("reviewThreads")
        if not isinstance(connection, dict):
            raise RuntimeError("GitHub GraphQL review-thread inventory is missing")
        nodes = connection.get("nodes")
        page_info = connection.get("pageInfo")
        if not isinstance(nodes, list) or not isinstance(page_info, dict):
            raise RuntimeError("GitHub GraphQL review-thread inventory is incomplete")
        unresolved += sum(
            1 for thread in nodes if isinstance(thread, dict) and not thread.get("isResolved")
        )
        if not page_info.get("hasNextPage"):
            return unresolved
        cursor = page_info.get("endCursor")
        if not isinstance(cursor, str) or not cursor:
            raise RuntimeError("GitHub GraphQL review-thread pagination lacks a cursor")
    raise RuntimeError("GitHub GraphQL review-thread pagination exceeded 100 pages")


def _wec_context(pr: Mapping[str, Any]) -> dict[str, Any]:
    body = pr.get("body") if isinstance(pr.get("body"), str) else ""
    marker = "Workflow Execution Checklist"
    state_path = REPO_ROOT / ".codex" / "wec_state.json"
    state: dict[str, Any] = {}
    if state_path.is_file():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            state = {"error": "wec_state.json unreadable"}
    return {
        "present_in_pr": marker in body,
        "canonical_marker_present": "## 🔄 Workflow Execution Checklist" in body,
        "state_file": str(state_path.relative_to(REPO_ROOT)) if state_path.exists() else None,
        "state": state,
    }


def _recommendation(gate: Mapping[str, Any], unresolved_threads: int, sha_match: bool) -> str:
    if not sha_match:
        return "stop"
    if unresolved_threads:
        return "fix"
    required = gate.get("required_check") or gate.get("required_checks") or {}
    failed = int(required.get("failed", 0) or 0)
    pending = int(required.get("pending", 0) or 0)
    if failed:
        return "fix"
    if pending:
        return "wait"
    return "merge" if gate.get("ready") else "fix"


def preflight(repo: str, pr_number: int, base: str, sha: str | None = None) -> dict[str, Any]:
    read_cred = resolve_credential("read", repository=repo)
    write_eligible = False
    write_source = None
    try:
        write_cred = resolve_credential("pull_request_write", repository=repo)
        write_eligible = bool(write_cred.authenticated)
        write_source = write_cred.source
    except Exception:
        write_eligible = False

    token = read_cred.token
    pr = _get_json(f"{GITHUB_API}/repos/{repo}/pulls/{pr_number}", token)
    head_sha = str((pr.get("head") or {}).get("sha") or "")
    sha_match = bool(not sha or sha.casefold() == head_sha.casefold())

    reviews = []
    for page in range(1, 101):
        page_payload = _get_json(
            f"{GITHUB_API}/repos/{repo}/pulls/{pr_number}/reviews?per_page=100&page={page}", token
        )
        if not isinstance(page_payload, list):
            raise RuntimeError("GitHub REST review inventory is malformed")
        reviews.extend(page_payload)
        if len(page_payload) < 100:
            break
    else:
        raise RuntimeError("GitHub REST review pagination exceeded 100 pages")

    owner, name = repo.split("/", 1)
    unresolved_threads = _unresolved_review_threads(token, owner, name, pr_number)

    check_runs = []
    for page in range(1, 101):
        check_payload = _get_json(
            f"{GITHUB_API}/repos/{repo}/commits/{head_sha}/check-runs?per_page=100&page={page}",
            token,
        )
        if not isinstance(check_payload, dict) or not isinstance(
            check_payload.get("check_runs"), list
        ):
            raise RuntimeError("GitHub REST check-run inventory is malformed")
        page_checks = check_payload["check_runs"]
        check_runs.extend(page_checks)
        if len(page_checks) < 100:
            break
    else:
        raise RuntimeError("GitHub REST check-run pagination exceeded 100 pages")

    status_payload = _get_json(f"{GITHUB_API}/repos/{repo}/commits/{head_sha}/status", token)
    for status in status_payload.get("statuses", []):
        check_runs.append(
            {
                "name": status.get("context"),
                "status": status.get("state"),
                "conclusion": status.get("state"),
            }
        )

    compare = None
    base_sha = str((pr.get("base") or {}).get("sha") or "")
    compare_ref = base_sha or base
    if compare_ref:
        compare = _get_json(
            f"{GITHUB_API}/repos/{repo}/compare/{urllib.parse.quote(compare_ref, safe='')}...{urllib.parse.quote(head_sha, safe='')}",
            token,
        )

    adversarial_review = None
    try:
        from scripts.ci.github_pr_adversarial_review import (
            collect_live_pr_context,
            run_adversarial_pr_review,
        )

        review_context = collect_live_pr_context(repo, pr_number, sha=head_sha)
        review_result = run_adversarial_pr_review(review_context, supplied=None)
        candidate = review_result.get("adversarial_review")
        if isinstance(candidate, dict):
            adversarial_review = candidate
    except (OSError, RuntimeError, ValueError) as exc:
        adversarial_review = {
            "passed": False,
            "head_sha": head_sha,
            "blocking_findings": "unavailable",
            "reason": f"adversarial review collection unavailable: {exc.__class__.__name__}",
        }

    mode = "promotion" if base == "main" else "sub_pr"
    gate = evaluate_merge_gate(
        pr,
        reviews=reviews,
        check_rollup={"check_runs": check_runs},
        compare=compare,
        merge_method="squash",
        mode=mode,
        sha=head_sha,
        unresolved_review_threads=unresolved_threads,
        adversarial_review=adversarial_review,
    )

    required = gate.get("required_check") or {}
    failed_names = list(required.get("failures", []) or [])
    changed_files = []
    try:
        files = _get_json(f"{GITHUB_API}/repos/{repo}/pulls/{pr_number}/files?per_page=100", token)
        changed_files = [item.get("filename") for item in files if item.get("filename")]
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError):
        changed_files = []

    return {
        "pr": pr_number,
        "repo": repo,
        "head_sha": head_sha,
        "requested_sha": sha,
        "sha_match": sha_match,
        "base_sha": base_sha,
        "base": base,
        "auth": {
            "read_source": read_cred.source,
            "write_eligible": write_eligible,
            "write_source": write_source,
        },
        "mergeability": gate.get("mergeability"),
        "unresolved_threads": unresolved_threads,
        "checks": {
            "passed": int(required.get("passed", 0) or 0),
            "pending": int(required.get("pending", 0) or 0),
            "failed": int(required.get("failed", 0) or 0),
            "missing": list(required.get("missing", []) or []),
            "failed_names": failed_names,
        },
        "branch_fresh": gate.get("branch_freshness", {}).get("pass") is True,
        "branch_freshness": gate.get("branch_freshness"),
        "exact_ai_review": gate.get("ai_review"),
        "wec": _wec_context(pr),
        "changed_files": changed_files,
        "gate": gate,
        "recommendation": _recommendation(gate, unresolved_threads, sha_match),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pr", required=True, type=int)
    parser.add_argument("--base", choices=("0D_base_", "main"), required=True)
    parser.add_argument("--sha")
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = preflight(args.repo, args.pr, args.base, args.sha)
    except (
        ValueError,
        RuntimeError,
        urllib.error.HTTPError,
        urllib.error.URLError,
        TimeoutError,
    ) as exc:
        report = {
            "pr": args.pr,
            "repo": args.repo,
            "auth": {"read_source": None, "write_eligible": False, "write_source": None},
            "unresolved_threads": None,
            "checks": {"passed": 0, "pending": 0, "failed": 0, "missing": [], "failed_names": []},
            "mergeability": None,
            "branch_fresh": False,
            "recommendation": "stop",
            "error": f"{type(exc).__name__}: {exc}",
        }
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"PR #{report['pr']} recommendation: {report['recommendation']}")
        print(json.dumps(report, indent=2, sort_keys=True))
    recommendation = report["recommendation"]
    return 0 if recommendation == "merge" else (2 if recommendation == "wait" else 1)


if __name__ == "__main__":
    raise SystemExit(main())
