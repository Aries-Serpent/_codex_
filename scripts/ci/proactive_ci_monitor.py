#!/usr/bin/env python3
"""Proactive CI Monitor — scan ALL open PRs for failed CI and post Copilot rescue comments.

This script is the engine behind ``proactive-ci-monitor.yml``.  It is the
**authoritative** safety net: any CI failure that was NOT caught by the
per-push self-healing cascade will be surfaced here on the next scheduled run.

Algorithm
---------
1. List all open PRs in the repository.
2. For each PR, fetch the most-recent workflow runs for its HEAD commit.
3. Classify each failure with the ``ci.health.analyzer`` pattern catalogue.
4. If a failure has no existing Copilot rescue comment for this (run_id, sha):
   a. Post a structured RCA comment with @copilot tag.
   b. Apply the SHA-scoped upsert marker so subsequent failures on the same
      commit are appended rather than creating new comments.
5. Skip transient-infra failures that self-resolve on re-run.
6. Emit a JSON report to stdout (captured as artifact by the workflow).

Usage::

    python scripts/ci/proactive_ci_monitor.py \\
        --repo Aries-Serpent/_codex_ \\
        --token "<caller-supplied-token>" \\
        [--dry-run]

Credentials must be supplied explicitly through ``--token`` (or the existing
Python ``token`` argument); this script does not discover credentials.

Environment variables
---------------------
PROACTIVE_DRY_RUN   Set to ``1`` to skip comment posting (print only).
PROACTIVE_MAX_AGE_H Max age in hours of failed runs to consider (default 24).
"""

from __future__ import annotations

import argparse
import importlib
import json
import logging
import os
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from email.message import Message
from pathlib import Path
from typing import Any

try:
    token_resolver = importlib.import_module("scripts.ci._token_resolver")
except ImportError:
    token_resolver = importlib.import_module("_token_resolver")

resolve_credential = token_resolver.resolve_credential

logger = logging.getLogger("proactive_ci_monitor")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
REPO_ROOT = Path(__file__).resolve().parents[2]

# ---------------------------------------------------------------------------
# ci.health.analyzer skill — primary classification engine
# ---------------------------------------------------------------------------

try:
    from codex.skills.ci_health_analyzer.handler import run as _ci_health_run

    _CI_HEALTH_AVAILABLE = True
except ImportError:
    _CI_HEALTH_AVAILABLE = False
    logger.debug("ci.health.analyzer skill unavailable; falling back to built-in patterns")

# ---------------------------------------------------------------------------
# Failure categories we actively escalate vs. silently skip
# ---------------------------------------------------------------------------

_SKIP_CATEGORIES = {"transient-infra"}  # auto-retry; no need for @copilot comment

# Known patterns — lightweight copy of ci_health_analyzer rules for script use
_PATTERNS: list[dict] = [
    {
        "id": "RP-COMMENT-GATE",
        "category": "pre-flight-gate",
        "confidence": 0.95,
        "regex": re.compile(r"blocking comment.*unaddressed|comment.review.gate.*failed", re.I),
        "fix": "Reply to every BLOCKING comment, then push a new commit.",
    },
    {
        "id": "RP-CHANGELOG-GATE",
        "category": "pre-flight-gate",
        "confidence": 0.95,
        "regex": re.compile(r"CHANGELOG.*not updated|Verify CHANGELOG", re.I),
        "fix": "Add ### Fixed (SN) entry to CHANGELOG.md + update accountability report.",
    },
    {
        "id": "RP-P23",
        "category": "supply-chain",
        "confidence": 0.90,
        "regex": re.compile(r"No such \w+Detector", re.I),
        "fix": "python scripts/ci/auto_fix_common_issues.py --pattern 23",
    },
    {
        "id": "RP-P22",
        "category": "pre-flight-gate",
        "confidence": 0.90,
        "regex": re.compile(r"files were modified by hook.*sync-tracked", re.I),
        "fix": "python scripts/ci/sync_tracked_files.py --fix && git add -A && git commit",
    },
    {
        "id": "RP-RUFF",
        "category": "code-fix-required",
        "confidence": 0.90,
        "regex": re.compile(r"\.py:\d+:\d+: [EFW]\d{3,4}", re.I),
        "fix": "python -m ruff check --fix src/ tests/",
    },
    {
        "id": "RP-009",
        "category": "code-fix-required",
        "confidence": 0.85,
        "regex": re.compile(r"\d+ error.*?>\s*\d+", re.I),
        "fix": "Fix type errors: python scripts/ci/mypy_baseline.py",
    },
    {
        "id": "RP-019",
        "category": "code-fix-required",
        "confidence": 0.85,
        "regex": re.compile(r"ModuleNotFoundError", re.I),
        "fix": "Check for src. absolute import regression (P19).",
    },
    {
        "id": "RP-TRANSIENT-API503",
        "category": "transient-infra",
        "confidence": 0.95,
        "regex": re.compile(
            r"An error occurred while processing your request|HTTP 503|runner.*shutdown",
            re.I,
        ),
        "fix": "Re-run workflow — transient GitHub infrastructure failure.",
    },
    {
        "id": "RP-ACTIONLINT",
        "category": "workflow-config",
        "confidence": 0.90,
        "regex": re.compile(r"actionlint.*\.github/workflows/", re.I),
        "fix": "Fix YAML/shell issue in the reported workflow file.",
    },
    {
        "id": "RP-UNKNOWN",
        "category": "unknown",
        "confidence": 0.0,
        "regex": re.compile(r""),  # catch-all
        "fix": "Inspect full logs; check GitHub Actions run URL for step-level error.",
    },
]


def _classify(log_text: str, history: list[dict] | None = None) -> dict:
    """Return a classification dict for *log_text*.

    When the ``ci.health.analyzer`` skill is importable it is used as the
    primary engine (which also computes a ``trend`` from *history* when
    provided).  Falls back to the local ``_PATTERNS`` list when the skill
    is not available (e.g. running in a minimal environment).

    Parameters
    ----------
    log_text:
        Raw CI log text to classify.
    history:
        Optional list of previous :func:`_classify` results for the same PR,
        most-recent-last.  Passed to ``ci.health.analyzer`` so it can compute
        recurrence and flap trends.
    """
    if _CI_HEALTH_AVAILABLE:
        payload: dict[str, Any] = {"run_logs": log_text}
        if history:
            # Translate our result dicts to the shape ci_health_analyzer expects
            payload["history"] = [
                {
                    "pattern_id": h.get("pattern_id", ""),
                    "category": h.get("category", "unknown"),
                    "confidence": h.get("confidence", 0.0),
                }
                for h in history
            ]
        try:
            skill_result = _ci_health_run(payload)
            return {
                "id": skill_result.get("pattern_id", "RP-UNKNOWN"),
                "category": skill_result.get("category", "unknown"),
                "confidence": skill_result.get("confidence", 0.0),
                "fix": " ".join(skill_result.get("fix_commands", [])),
                "trend": skill_result.get("trend"),
            }
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "ci.health.analyzer raised %s; falling back to built-in",
                exc,
                exc_info=True,
            )

    # ── Built-in fallback ────────────────────────────────────────────────────
    for pat in _PATTERNS:
        if pat["id"] == "RP-UNKNOWN":
            continue
        if pat["regex"].search(log_text):
            return pat
    return _PATTERNS[-1]  # RP-UNKNOWN


# ---------------------------------------------------------------------------
# GitHub API helpers
# ---------------------------------------------------------------------------


_GITHUB_API_ORIGIN = "https://api.github.com"
_MAX_RESPONSE_BYTES = 1024 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _github_url(path: str) -> str:
    """Accept only escaped, origin-relative API paths without traversal."""
    if (
        not isinstance(path, str)
        or not path.startswith("/")
        or path.startswith("//")
        or not path.isascii()
        or re.search(r"[\x00-\x20\x7f\\#]", path)
        or re.search(r"%(?![0-9a-fA-F]{2})", path)
    ):
        raise ValueError("invalid GitHub API path")
    parsed = urllib.parse.urlsplit(path)
    decoded = urllib.parse.unquote(path)
    decoded_path = urllib.parse.unquote(parsed.path)
    if (
        parsed.scheme
        or parsed.netloc
        or parsed.fragment
        or re.search(r"[\x00-\x1f\x7f\\]", decoded)
        or decoded_path.startswith("//")
        or any(segment in {".", ".."} for segment in decoded_path.split("/"))
    ):
        raise ValueError("invalid GitHub API path")
    return _GITHUB_API_ORIGIN + path


def _error_label(exc: Exception) -> str:
    """Describe denied reads without echoing URLs, bodies or credentials."""
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP {exc.code}"
    return type(exc).__name__


def _gh(
    path: str,
    token: str,
    method: str = "GET",
    body: dict | None = None,
) -> Any:
    """Use only the explicit token, fixed origin and bounded, direct transport."""
    url = _github_url(path)
    if (
        not isinstance(token, str)
        or not token
        or not token.strip("*")
        or any(ord(char) <= 32 or ord(char) >= 127 for char in token)
    ):
        raise ValueError("explicit GitHub API token required")
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
        },
    )
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        with opener.open(req, timeout=30) as resp:
            body_bytes = resp.read(_MAX_RESPONSE_BYTES + 1)
            if len(body_bytes) > _MAX_RESPONSE_BYTES:
                raise ValueError("GitHub API response exceeds size limit")
            try:
                return json.loads(body_bytes)
            except (json.JSONDecodeError, UnicodeDecodeError):
                raise ValueError("invalid JSON from GitHub API") from None
    except urllib.error.HTTPError as exc:
        status = exc.code
        exc.close()
        logger.warning("GitHub API request failed: HTTP %d", status)
        raise urllib.error.HTTPError(
            _GITHUB_API_ORIGIN, status, "GitHub API request failed", Message(), None
        ) from None
    except urllib.error.URLError:
        raise urllib.error.URLError("GitHub API transport failed") from None


def _list_open_prs(repo: str, token: str) -> list[dict]:
    """Return all open PRs (paginated)."""
    return _read_pages(f"/repos/{repo}/pulls?state=open&per_page=50", token, page_size=50)


def _latest_runs_for_sha(repo: str, sha: str, token: str) -> list[dict]:
    """Return workflow runs for a specific commit SHA."""
    return _read_pages(
        f"/repos/{repo}/actions/runs?head_sha={sha}&per_page=50",
        token,
        key="workflow_runs",
        page_size=50,
    )


def _read_pages(
    path: str, token: str, *, key: str | None = None, page_size: int = 100
) -> list[dict]:
    """Read every page; denied, malformed or capped results are incomplete."""
    items: list[dict] = []
    for page in range(1, 101):
        data = _gh(f"{path}&page={page}", token)
        batch = data.get(key) if key and isinstance(data, dict) else data
        if not isinstance(batch, list) or any(not isinstance(item, dict) for item in batch):
            raise ValueError("Malformed paginated response")
        items.extend(batch)
        total = data.get("total_count") if key else None
        if isinstance(total, int) and len(items) >= total:
            return items
        if len(batch) < page_size:
            if isinstance(total, int) and len(items) < total:
                raise ValueError("Incomplete paginated response")
            return items
    raise ValueError("Pagination limit reached; results are incomplete")


def _get_run_logs_text(repo: str, run_id: int, token: str) -> str:
    """Return failed step names, not full logs; propagate incomplete reads."""
    jobs = _read_pages(
        f"/repos/{repo}/actions/runs/{run_id}/jobs?filter=latest&per_page=100",
        token,
        key="jobs",
    )
    snippets: list[str] = []
    for job in jobs:
        if job.get("conclusion") not in {"failure", "cancelled", "timed_out"}:
            continue
        for step in job.get("steps", []):
            if step.get("conclusion") == "failure":
                snippets.append(f"{job['name']} › {step['name']}")
    return "\n".join(snippets)


def _existing_rescue_comment(
    repo: str,
    pr_number: int,
    sha12: str,
    run_id: int,
    token: str,
) -> bool:
    """Return True if a rescue/healing comment for this (sha12, run_id) exists."""
    comments = _read_pages(
        f"/repos/{repo}/issues/{pr_number}/comments?per_page=100",
        token,
    )
    marker_sha = f"<!-- copilot-healing:{sha12}:"
    marker_run = f"ci-rescue:3856:run-{run_id}"
    marker_run_generic = f"ci-rescue-rca:3856:sha-{sha12}"
    marker_monitor = f"<!-- proactive-ci-monitor:{sha12}:{run_id} -->"
    for c in comments:
        body = c.get("body", "")
        if any(
            marker in body
            for marker in (marker_sha, marker_run, marker_run_generic, marker_monitor)
        ):
            return True
    return False


def _post_rescue_comment(
    repo: str,
    pr_number: int,
    pr_sha: str,
    run: dict,
    pattern: dict,
    dry_run: bool,
    token: str,
) -> bool:
    """Post a structured RCA + @copilot tag comment to the PR."""
    sha12 = pr_sha[:12]
    run_id = run["id"]
    workflow_name = run.get("name", "Unknown workflow")
    run_url = run.get("html_url", "")
    branch = run.get("head_branch", "")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # ── ci.health.analyzer trend block (CB-006 wiring) ──────────────────────
    trend = pattern.get("trend")
    trend_section = ""
    if trend and isinstance(trend, dict) and trend.get("run_count", 0) > 0:
        trend_label = trend.get("trend_label", "unknown")
        run_count = trend.get("run_count", 0)
        dominant = trend.get("dominant_category", "unknown")
        flap_rate_raw = trend.get("flap_rate", 0.0)
        flap_rate = flap_rate_raw if isinstance(flap_rate_raw, (int, float)) else 0.0
        recurring = trend.get("recurring_pattern_ids", [])
        recurring_str = ", ".join(f"`{p}`" for p in recurring) if recurring else "_none_"
        trend_section = (
            f"\n### 📊 Trend Analysis (ci.health.analyzer — last {run_count} runs)\n\n"
            f"| Metric | Value |\n"
            f"|--------|-------|\n"
            f"| Trend label | `{trend_label}` |\n"
            f"| Dominant category | `{dominant}` |\n"
            f"| Flap rate | {flap_rate:.0%} |\n"
            f"| Recurring patterns | {recurring_str} |\n\n"
        )

    body = (
        f"<!-- proactive-ci-monitor:{sha12}:{run_id} -->\n"
        f"## 🔍 Proactive CI Monitor — Failure Detected\n\n"
        f"**Workflow:** `{workflow_name}`  \n"
        f"**Run:** [{run_id}]({run_url})  \n"
        f"**Branch:** `{branch}`  \n"
        f"**Commit:** `{sha12}`  \n"
        f"**Detected at:** {now}  \n"
        f"**Pattern:** `{pattern['id']}` ({pattern['category']})\n\n"
        f"### Fix\n\n"
        f"```\n{pattern['fix']}\n```\n\n"
        f"{trend_section}"
        f'@copilot Fix the failing CI workflow "{workflow_name}" (run #{run_id}).\n\n'
        f"**Steps:**\n"
        f"1. Load `.codex/CODEBASE_AGENCY_POLICY.md` (§0 — fix ALL issues)\n"
        f"2. Check logs: {run_url}\n"
        f"3. Apply pattern fix above\n"
        f"4. Run `python scripts/ci/auto_fix_common_issues.py --check-only` to verify\n"
        f"5. Update `docs/accountability/.codex/archive/reports/AGENT_ACCOUNTABILITY_REPORT.md`\n"
        f"6. Push fix and confirm CI is green\n\n"
        f"_Posted by: proactive-ci-monitor.yml (authoritative safety net)_\n"
        f"_[🔗 Workflow run]({run_url})_\n"
    )

    if dry_run:
        logger.info(
            "[DRY-RUN] Would post comment to PR #%d for run %d (%s)",
            pr_number,
            run_id,
            pattern["id"],
        )
        return False

    try:
        _gh(
            f"/repos/{repo}/issues/{pr_number}/comments",
            token,
            method="POST",
            body={"body": body},
        )
        logger.info(
            "Posted rescue comment to PR #%d (run %d, %s)",
            pr_number,
            run_id,
            pattern["id"],
        )
        return True
    except Exception as exc:
        logger.error("Failed to post comment to PR #%d: %s", pr_number, _error_label(exc))
        return False


# ---------------------------------------------------------------------------
# Main logic
# ---------------------------------------------------------------------------

_HISTORY_MAX_OBSERVATIONS = 100


def _validated_history_path(history_path: str | Path) -> Path:
    raw = Path(history_path)
    lexical = Path(os.path.abspath(raw if raw.is_absolute() else REPO_ROOT / raw))
    monitor_root = Path(os.path.abspath(REPO_ROOT / ".codex" / "monitor"))
    if lexical == monitor_root or monitor_root not in lexical.parents:
        raise ValueError("history path must be inside .codex/monitor")
    current = REPO_ROOT
    for part in lexical.relative_to(REPO_ROOT).parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("history path must not contain symlinks")
    return lexical


def _empty_proactive_history() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "observations": 0,
        "prs": {},
        "last_updated_at": None,
    }


def _load_proactive_history(history_path: Path) -> dict[str, Any]:
    history_path = _validated_history_path(history_path)
    if not history_path.is_file():
        return _empty_proactive_history()
    try:
        payload = json.loads(history_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f"invalid proactive history: {type(exc).__name__}") from None
    if not isinstance(payload, dict) or not isinstance(payload.get("prs"), dict):
        raise ValueError("invalid proactive history: prs must be a dictionary")
    for pr_key, entry in payload["prs"].items():
        if not isinstance(pr_key, str) or not isinstance(entry, dict):
            raise ValueError("invalid proactive history: malformed PR entry")
        history = entry.get("history")
        if not isinstance(history, list) or any(
            not isinstance(item, dict)
            or not isinstance(item.get("pattern_id"), str)
            or not isinstance(item.get("category"), str)
            or not isinstance(item.get("confidence"), (int, float))
            or isinstance(item.get("confidence"), bool)
            or ("sha" in item and not isinstance(item["sha"], str))
            or (
                "run_id" in item
                and (isinstance(item["run_id"], bool) or not isinstance(item["run_id"], int))
            )
            or ("timestamp" in item and not isinstance(item["timestamp"], str))
            for item in history
        ):
            raise ValueError("invalid proactive history: malformed classification")
    return payload


def _atomic_write_history(history_path: Path, payload: dict[str, Any]) -> None:
    history_path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=history_path.parent,
            prefix=f".{history_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temporary = Path(stream.name)
            json.dump(payload, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, history_path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _persist_proactive_history(
    history_path: Path,
    payload: dict[str, Any],
) -> dict[str, Any]:
    history_path = _validated_history_path(history_path)
    bounded_prs: dict[str, Any] = {}
    total = 0
    for pr_key, entry in payload["prs"].items():
        history = entry.get("history", [])[-_HISTORY_MAX_OBSERVATIONS:]
        observations = len(history)
        bounded_prs[pr_key] = {
            "observations": observations,
            "history": history,
            "last_updated_at": entry.get("last_updated_at"),
        }
        total += observations
    payload = {
        "schema_version": 1,
        "observations": total,
        "prs": bounded_prs,
        "last_updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    _atomic_write_history(history_path, payload)
    return payload


def scan(
    repo: str,
    token: str,
    dry_run: bool,
    max_age_h: int,
    target_pr: int = 0,
    min_confidence: float = 0.5,
    history_path: str | Path | None = None,
) -> dict:
    """Scan open PRs and post rescue comments for unhandled failures.

    Parameters
    ----------
    repo:         ``owner/repo`` string.
    token:        GitHub PAT with ``repo`` + ``workflow`` + ``pull-requests`` scopes.
    dry_run:      If True, analyse but do not post any comments.
    max_age_h:    Only consider failures younger than this many hours.
    target_pr:    When > 0, scan only this PR number (single-PR mode).
    min_confidence: Only escalate patterns whose confidence is at or above this
                  threshold (0.0 = all, 1.0 = only 100% certain matches).
    """
    report: dict = {
        "scanned_prs": 0,
        "failed_runs": 0,
        "escalated": 0,
        "skipped_transient": 0,
        "below_confidence": 0,
        "already_addressed": 0,
        "planned": 0,
        "complete": True,
        "exit_code": 0,
        "errors": [],
        "details": [],
        "config": {
            "dry_run": dry_run,
            "max_age_h": max_age_h,
            "target_pr": target_pr,
            "min_confidence": min_confidence,
        },
    }

    selected_history_path = Path(history_path) if history_path is not None else None
    history_payload = _empty_proactive_history()
    if selected_history_path is not None:
        try:
            history_payload = _load_proactive_history(selected_history_path)
        except ValueError as exc:
            report["complete"] = False
            report["exit_code"] = 1
            report["errors"].append(str(exc))
            return report

    now = datetime.now(timezone.utc)
    age_cutoff_s = max_age_h * 3600

    # ── Fetch PRs (single-PR mode or all-open) ─────────────────────────────
    if target_pr > 0:
        logger.info("Single-PR mode: scanning PR #%d in %s", target_pr, repo)
        try:
            pr_data = _gh(f"/repos/{repo}/pulls/{target_pr}", token)
            prs = [pr_data]
        except Exception as exc:
            logger.error("Could not fetch PR #%d: %s", target_pr, _error_label(exc))
            report["complete"] = False
            report["exit_code"] = 1
            report["errors"].append(f"PR #{target_pr}: {_error_label(exc)}")
            return report
    else:
        logger.info("All-open-PR mode: fetching PRs for %s …", repo)
        try:
            prs = _list_open_prs(repo, token)
        except Exception as exc:
            report["complete"] = False
            report["exit_code"] = 1
            report["errors"].append(f"Open PR listing: {_error_label(exc)}")
            return report

    logger.info("Scanning %d open PR(s).", len(prs))
    report["scanned_prs"] = len(prs)

    # Per-PR classification history: maps pr_number → list of prior result dicts.
    # Passed to ci.health.analyzer so it can detect recurrence / flap trends.
    _pr_history: dict[int, list[dict]] = {}
    _loaded_pr_history: set[int] = set()

    for pr in prs:
        pr_number: int = pr["number"]
        pr_sha: str = pr["head"]["sha"]
        if selected_history_path is not None and pr_number not in _loaded_pr_history:
            entry = history_payload["prs"].get(str(pr_number), {})
            persistent_history = entry.get("history", []) if isinstance(entry, dict) else []
            _pr_history[pr_number] = list(persistent_history)[-_HISTORY_MAX_OBSERVATIONS:]
            _loaded_pr_history.add(pr_number)
        sha12 = pr_sha[:12]

        try:
            runs = _latest_runs_for_sha(repo, pr_sha, token)
        except Exception as exc:
            report["complete"] = False
            report["errors"].append(f"PR #{pr_number} runs: {_error_label(exc)}")
            continue
        for run in runs:
            conclusion = run.get("conclusion")
            if conclusion not in {"failure", "cancelled", "timed_out"}:
                continue

            # Age filter
            updated_at = run.get("updated_at", "")
            if updated_at:
                try:
                    run_dt = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
                    if (now - run_dt).total_seconds() > age_cutoff_s:
                        continue
                except ValueError:  # malformed timestamp — skip age-filtering for this run
                    logger.debug("Suppressed exception in handler", exc_info=True)
            report["failed_runs"] += 1
            run_id: int = run["id"]
            workflow_name: str = run.get("name", "")

            # Classify — pass accumulated history for this PR so ci.health.analyzer
            # can compute recurrence / flap trends across runs in this scan.
            try:
                log_text = _get_run_logs_text(repo, run_id, token)
            except Exception as exc:
                report["complete"] = False
                report["errors"].append(f"Run #{run_id} jobs: {_error_label(exc)}")
                continue
            log_text = f"{workflow_name}\n{log_text}"
            prior_history = _pr_history.get(pr_number, [])
            pattern = _classify(log_text, history=prior_history)

            detail: dict = {
                "pr": pr_number,
                "sha": sha12,
                "run_id": run_id,
                "workflow": workflow_name,
                "pattern_id": pattern["id"],
                "category": pattern["category"],
                "confidence": pattern["confidence"],
                "trend": pattern.get("trend"),
                "action": None,
            }

            # Accumulate this result into per-PR history for subsequent runs
            _pr_history.setdefault(pr_number, []).append(
                {
                    "pattern_id": pattern["id"],
                    "category": pattern["category"],
                    "confidence": pattern["confidence"],
                    "sha": pr_sha,
                    "run_id": run_id,
                    "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
            )

            if selected_history_path is not None:
                pr_history = _pr_history[pr_number][-_HISTORY_MAX_OBSERVATIONS:]
                history_payload["prs"][str(pr_number)] = {
                    "observations": len(pr_history),
                    "history": pr_history,
                    "last_updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
                try:
                    history_payload = _persist_proactive_history(
                        selected_history_path,
                        history_payload,
                    )
                except (OSError, TypeError, ValueError) as exc:
                    report["complete"] = False
                    report["exit_code"] = 1
                    report["errors"].append(
                        f"PR #{pr_number} trend history write failed: {type(exc).__name__}"
                    )
                    detail["action"] = "history-write-failed"
                    report["details"].append(detail)
                    continue

            # Skip transient
            if pattern["category"] in _SKIP_CATEGORIES:
                report["skipped_transient"] += 1
                detail["action"] = "skipped-transient"
                report["details"].append(detail)
                continue

            # Confidence gate
            if pattern["confidence"] < min_confidence:
                report["below_confidence"] += 1
                detail["action"] = f"below-confidence-{pattern['confidence']:.2f}"
                report["details"].append(detail)
                logger.debug(
                    "PR #%d run %d: pattern %s confidence %.2f < threshold %.2f — skipping",
                    pr_number,
                    run_id,
                    pattern["id"],
                    pattern["confidence"],
                    min_confidence,
                )
                continue

            # Duplicate check
            try:
                already = _existing_rescue_comment(repo, pr_number, sha12, run_id, token)
            except Exception as exc:
                report["complete"] = False
                report["errors"].append(f"PR #{pr_number} comments: {_error_label(exc)}")
                detail["action"] = "incomplete"
                report["details"].append(detail)
                continue
            if already:
                report["already_addressed"] += 1
                detail["action"] = "already-addressed"
                report["details"].append(detail)
                continue

            # Escalate
            posted = _post_rescue_comment(repo, pr_number, pr_sha, run, pattern, dry_run, token)
            if dry_run:
                report["planned"] += 1
                detail["action"] = "dry-run"
            elif posted:
                report["escalated"] += 1
                detail["action"] = "escalated"
            else:
                report["complete"] = False
                report["errors"].append(f"PR #{pr_number} comment POST failed")
                detail["action"] = "post-failed"
            report["details"].append(detail)

    report["exit_code"] = 0 if report["complete"] else 1
    return report


def _summarize_monitor_trend(snapshots: list[dict[str, Any]]) -> dict[str, Any]:
    observations = len(snapshots)
    passing = sum(1 for item in snapshots if item.get("converged") is True)
    ratio = passing / observations if observations else 0.0
    if observations < 2:
        label = "insufficient-data"
    else:
        previous = snapshots[-2].get("converged") is True
        latest = snapshots[-1].get("converged") is True
        if latest and not previous:
            label = "improving"
        elif previous and not latest:
            label = "degrading"
        else:
            label = "stable"
    return {
        "observations": observations,
        "passing_observations": passing,
        "passing_ratio": ratio,
        "trend_label": label,
    }


def _load_monitor_trend_history(history_path: Path) -> dict[str, Any]:
    history_path = _validated_history_path(history_path)
    if not history_path.is_file():
        return {"observations": 0, "snapshots": [], "trend": _summarize_monitor_trend([])}
    try:
        payload = json.loads(history_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f"invalid trend history: {type(exc).__name__}") from None
    if not isinstance(payload, dict):
        raise ValueError("invalid trend history: payload must be a dictionary")
    snapshots = payload.get("snapshots")
    if not isinstance(snapshots, list) or any(
        not isinstance(item, dict) or not isinstance(item.get("iteration"), int)
        for item in snapshots
    ):
        raise ValueError("invalid trend history: snapshots must be dictionaries")
    if len(snapshots) > 100:
        snapshots = snapshots[-100:]
    return {"observations": len(snapshots), "snapshots": snapshots}


def _persist_monitor_trend_history(
    history_path: Path,
    snapshots: list[dict[str, Any]],
) -> dict[str, Any]:
    history_path = _validated_history_path(history_path)
    bounded = snapshots[-100:]
    payload = {
        "observations": len(bounded),
        "last_updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "snapshots": bounded,
        "trend": _summarize_monitor_trend(bounded),
    }
    _atomic_write_history(history_path, payload)
    return payload


def monitor_until_converged(
    reader: Callable[[], dict],
    *,
    max_iterations: int = 1,
    required_checks: Sequence[str] = (),
    history_path: str | Path | None = None,
) -> dict:
    """Observe injected local snapshots without fixes, posting or API access.

    Snapshots contain ``checks`` with ``name`` and ``status`` (``success`` or
    ``passed`` are positive evidence), plus an explicit ``complete`` flag.
    Missing required checks, informational/unknown checks and incomplete reads
    cannot establish convergence. Health/evolution execution is not integrated.
    """
    if (
        isinstance(max_iterations, bool)
        or not isinstance(max_iterations, int)
        or max_iterations <= 0
    ):
        raise ValueError("max_iterations must be a positive integer")
    report: dict[str, Any] = {
        "converged": False,
        "iterations": 0,
        "exit_code": 1,
        "read_only": True,
        "snapshots": [],
        "errors": [],
        "pending_integrations": ["maintained-health", "evolution", "local-fixer"],
    }
    trend_history: dict[str, Any] = {"observations": 0, "snapshots": []}
    selected_history_path = Path(history_path) if history_path is not None else None
    if selected_history_path is not None:
        try:
            trend_history = _load_monitor_trend_history(selected_history_path)
        except ValueError as exc:
            report["errors"].append(str(exc))
            return report
    iteration_offset = len(trend_history["snapshots"])
    for local_iteration in range(1, max_iterations + 1):
        iteration = iteration_offset + local_iteration
        report["iterations"] = local_iteration
        try:
            snapshot = reader()
            if not isinstance(snapshot, dict):
                raise ValueError("Snapshot must be a dictionary")
            checks = snapshot.get("checks")
            if not isinstance(checks, list) or any(
                not isinstance(check, dict) or not isinstance(check.get("name"), str)
                for check in checks
            ):
                raise ValueError("Snapshot checks must be named dictionaries")
            report["snapshots"].append(snapshot)
            if snapshot.get("complete") is not True:
                report["errors"].append("Incomplete snapshot")
                break
            names = {check["name"] for check in checks}
            converged = bool(
                checks
                and set(required_checks).issubset(names)
                and all(check.get("status") in {"passed", "success"} for check in checks)
            )
            trend_history["snapshots"].append(
                {
                    "iteration": iteration,
                    "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "complete": snapshot.get("complete") is True,
                    "required_checks": list(required_checks),
                    "check_statuses": {check["name"]: check.get("status") for check in checks},
                    "converged": converged,
                }
            )
            if selected_history_path is not None:
                try:
                    persisted = _persist_monitor_trend_history(
                        selected_history_path,
                        trend_history["snapshots"],
                    )
                    trend_history = persisted
                    report["trend"] = persisted["trend"]
                except (OSError, TypeError, ValueError) as exc:
                    report["errors"].append(f"Trend history write failed: {type(exc).__name__}")
                    break
            else:
                report["trend"] = _summarize_monitor_trend(trend_history["snapshots"])
            if converged:
                report["converged"] = True
                report["exit_code"] = 0
                break
        except Exception as exc:
            report["errors"].append(f"Reader failed: {_error_label(exc)}")
            break
    return report


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Proactive CI Monitor — scan open PRs for unaddressed failures and "
            "post @copilot rescue comments.\n\n"
            "IMMEDIATE USE (before merging to main):\n"
            "  gh workflow run 'proactive-ci-monitor.yml' \\\n"
            "    --ref copilot/research-ai-agent-skills-architecture \\\n"
            "    -f scope=all-open-prs -f dry_run=false\n\n"
            "Or from the GitHub Actions UI:\n"
            "  Actions → 🔍 Proactive CI Monitor → Run workflow\n"
            "  (select branch: copilot/research-ai-agent-skills-architecture)"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY", ""),
        help="owner/repo  (default: $GITHUB_REPOSITORY)",
    )
    parser.add_argument(
        "--token",
        default="",
        help="Optional explicit GitHub token; otherwise resolve the canonical read credential",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=os.environ.get("PROACTIVE_DRY_RUN", "0") == "1",
        help="Analyse only — do not post any comments",
    )
    parser.add_argument(
        "--max-age-h",
        type=int,
        default=int(os.environ.get("PROACTIVE_MAX_AGE_H", "24")),
        help="Only consider failures younger than N hours  (default: 24)",
    )
    parser.add_argument(
        "--target-pr",
        type=int,
        default=0,
        help="Scan only this PR number (0 = all open PRs)",
    )
    parser.add_argument(
        "--min-confidence",
        type=float,
        default=0.5,
        help="Minimum pattern confidence to escalate [0.0–1.0]  (default: 0.5)",
    )
    parser.add_argument(
        "--output",
        default="",
        help="Write JSON report to this path",
    )
    parser.add_argument(
        "--history-path",
        default=".codex/monitor/proactive-ci-trend-history.json",
        help="Persistent per-PR classification history path",
    )
    args = parser.parse_args()

    if not args.repo:
        logger.error("--repo is required (or set GITHUB_REPOSITORY)")
        return 1
    if not args.token:
        try:
            resolution = resolve_credential("read", repository=args.repo)
            if not resolution.authenticated:
                raise ValueError("canonical read credential is not authenticated")
            args.token = resolution.token
        except Exception as exc:
            logger.error("Canonical read credential unavailable: %s", type(exc).__name__)
            return 1

    report = scan(
        args.repo,
        args.token,
        args.dry_run,
        args.max_age_h,
        target_pr=args.target_pr,
        min_confidence=args.min_confidence,
        history_path=args.history_path,
    )

    print(json.dumps(report, indent=2))

    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
        logger.info("Report written to %s", args.output)

    logger.info(
        "Done — %d PR(s) | %d failed run(s) | %d escalated | "
        "%d transient skipped | %d below-confidence | %d already addressed",
        report["scanned_prs"],
        report["failed_runs"],
        report["escalated"],
        report["skipped_transient"],
        report.get("below_confidence", 0),
        report["already_addressed"],
    )
    return 0 if report["complete"] else 1


if __name__ == "__main__":
    sys.exit(main())
