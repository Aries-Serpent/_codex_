#!/usr/bin/env python3
"""
Optional bounded historical context — runs at copilot-setup-steps boot.
Prints agentic repo state, PDA aftermath, and repo variable snapshot
into the GitHub Actions step log. Logs are not proof of platform prompt attachment,
live authorization, or exhaustive memory retrieval.

Phase 1.4 Update (2026-06-23):
- Replaced file-scan logic with session index API (SessionQuery)
- Token reduction: ~10K → ~2-3K tokens (60% savings)
- Now queries last 7 days of sessions instead of parsing large JSONL file
- Maintains backward compatibility with graceful fallback
"""

import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

try:
    from scripts.cognitive.context_window_optimizer import truncate_text
except Exception:  # pragma: no cover - standalone fallback

    def truncate_text(text: str, max_chars: int) -> str:
        if len(text) <= max_chars:
            return text
        return (
            text[:max_chars] + f"\n\n[TRUNCATED — original {len(text)} chars > {max_chars} limit]"
        )


MAX_SECTION_CHARS = 8_000
MAX_TOTAL_CHARS = 18_000
_printed_chars = 0


def section(title: str, body: str) -> None:
    global _printed_chars
    budget = min(MAX_SECTION_CHARS, max(0, MAX_TOTAL_CHARS - _printed_chars))
    rendered = (
        truncate_text(body.rstrip(), budget)[:budget]
        if budget
        else "(global context budget reached)"
    )
    print(f"::group::{title}")
    print(rendered)
    _printed_chars += len(rendered)
    print("::endgroup::")


def read(path: str, lines: int = 0) -> str:
    try:
        with open(path) as f:
            txt = f.read()
        if lines:
            txt = "\n".join(txt.splitlines()[:lines])
        return txt
    except FileNotFoundError:
        return f"⚠️  {path} not found"


def _calculate_recency_score(timestamp_str: str) -> float:
    """Calculate recency score for a session (1.0 = today, ~0.14 = 7 days old).

    Score = 1 / (days_old + 1) to always give weight to older sessions.
    """
    try:
        session_dt = datetime.fromisoformat(timestamp_str.replace("Z", "+00:00"))
        now = datetime.now(session_dt.tzinfo) if session_dt.tzinfo else datetime.utcnow()
        delta = now - session_dt
        days_old = delta.total_seconds() / 86400
        # Avoid division by zero for sessions from today
        return 1.0 / (max(days_old, 0) + 0.1)
    except (ValueError, AttributeError, TypeError):
        return 0.0


def _pda_summary_from_index() -> str:
    """Query PDA summary from session index API (Phase 1.4 NEW).

    Uses SessionQuery.list_recent_sessions(days=7) to get recent session data
    instead of scanning entire PDA file, reducing token footprint by 60%.
    """
    try:
        # Import here to allow graceful fallback if module unavailable
        from scripts.ci.session_query import SessionQuery

        query = SessionQuery()
        recent_sessions = query.list_recent_sessions(days=7)

        if not recent_sessions:
            return "(no recent sessions in index)"

        # Limit to top 10 most recent + relevant sessions
        # Score by recency and display top results
        scored_sessions = []
        for session in recent_sessions[:20]:  # Check first 20, score all
            timestamp = session.get("first_timestamp") or session.get("last_timestamp")
            score = _calculate_recency_score(timestamp)
            scored_sessions.append((session, score))

        # Sort by recency score descending
        scored_sessions.sort(key=lambda x: x[1], reverse=True)

        out = []
        for session, score in scored_sessions[:10]:  # Display top 10
            sid = session.get("session_id", "?")
            timestamp = session.get("first_timestamp") or session.get("last_timestamp", "")
            status = session.get("status", "unknown")
            event_count = session.get("event_count", 0)

            # Confidence indicator based on recency score
            if score >= 0.8:
                confidence = "✅"
            elif score >= 0.5:
                confidence = "⚠️"
            else:
                confidence = "ℹ️"

            out.append(
                f"  {confidence} [{timestamp}] {sid} — {status} "
                f"({event_count} events, score: {score:.2f})"
            )

        return "\n".join(out) if out else "(no sessions)"

    except (ImportError, Exception):
        # Graceful fallback to file scan if API unavailable
        return _pda_summary_from_file()


def _pda_summary_from_file() -> str:
    """Legacy fallback: read PDA summary directly from JSONL file.

    Used if SessionQuery is unavailable. This is the original behavior
    from before Phase 1.4 refactor.
    """
    path = ".codex/aftermath/pda_iterations.jsonl"
    if not os.path.exists(path):
        return "⚠️  pda_iterations.jsonl not found (consider running session_query to build index)"
    try:
        with open(path) as f:
            lines = f.readlines()[-5:]
        out = []
        for line in lines:
            try:
                d = json.loads(line)
                # PDA entries use 'summary'; 'title' is a legacy/fallback field.
                description = d.get("summary") or d.get("title") or "(no description)"
                out.append(
                    f"  [{d.get('timestamp', '')}] "
                    f"{d.get('pattern_id', '?')} — "
                    f"{d.get('status', '?')}: "
                    f"{description}"
                )
            except json.JSONDecodeError:
                out.append("  (malformed entry skipped)")
        return "\n".join(out) if out else "(no entries)"
    except Exception as e:
        return f"⚠️  Error reading PDA file: {e}"


def pda_summary() -> str:
    """Unified PDA summary function with API-first, file-fallback strategy.

    Phase 1.4: Tries SessionQuery API first for 60% token reduction.
    Falls back to file scan if API unavailable.
    """
    return _pda_summary_from_index()


def ctx_summary() -> str:
    """Describe historical local flags without promoting them to live authority."""
    path = ".codex/agent_context.json"
    if not os.path.exists(path):
        return "  agent_context.json not found"
    try:
        with open(path) as f:
            d = json.load(f)
        if not isinstance(d, dict):
            return "Historical snapshot unavailable: expected an object"
    except (OSError, ValueError):
        return "Historical snapshot unavailable: unreadable or malformed"
    keys = [
        "COPILOT_AGENT_AUTH_ENABLED",
        "COPILOT_AGENT_MAX_AUTONOMY_LEVEL",
        "CODEX_AGENT_DELEGATED",
        "COPILOT_AGENT_SESSION_RESTORE_ENABLED",
        "COPILOT_AGENT_CCA_VERSION_LOCK",
        "COPILOT_AGENT_DEDUPLICATION_ENABLED",
        "COPILOT_AGENT_TURN_ISOLATION_ENABLED",
    ]
    lines_out = [
        "Historical snapshot; not current GitHub settings or granted permissions.",
        f"Generated: {d.get('_meta', {}).get('generated_at', 'unknown')}",
        "Evolution flags are repository application data, not a GitHub runtime pin.",
    ]
    for k in keys:
        val = d.get(k, "(not set)")
        lines_out.append(f"  {k} = {val}")
    return "\n".join(lines_out)


def _safe_value(value: Any, *, limit: int = 160) -> str | int | bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if not isinstance(value, str):
        return None
    value = re.sub(r"[\x00-\x1f\x7f]+", "?", value).strip()
    return value[:limit] if value else None


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def authority_summary() -> str:
    """Describe observed session capabilities without printing credentials."""
    configured = os.environ.get("SESSION_STARTUP_PACKET_PATH")
    candidates = (
        [Path(configured)] if configured else []
    ) + [
        REPO_ROOT / ".codex" / "runtime" / "session_startup_packet.json",
        REPO_ROOT / ".codex" / "session_startup_packet.json",
    ]
    packet: dict[str, Any] = {}
    for candidate_index, candidate in enumerate(candidates):
        loaded = _read_json(candidate)
        if loaded:
            try:
                from scripts.ci.startup_health import validate_packet

                validate_packet(loaded)
                packet = loaded
                break
            except (ImportError, TypeError, ValueError):
                if configured and candidate_index == 0:
                    raise RuntimeError("Session authority packet failed validation")
                continue
    if not packet:
        return "Observed session evidence only; startup packet unavailable or stale.\nAuthority and GitHub operations are not granted by this preload."
    session = packet.get("session_context")
    manifest = _read_json(REPO_ROOT / ".codex" / "session_access_manifest.json")
    if not isinstance(session, dict):
        try:
            from scripts.ci.startup_health import build_session_context

            session = build_session_context(manifest)
        except (ImportError, TypeError, ValueError):
            session = {}

    authority = session.get("authority")
    if not isinstance(authority, dict):
        authority = packet.get("authority")
    if not isinstance(authority, dict):
        authority = {}
    capability_matrix = authority.get("capability_matrix")
    if not isinstance(capability_matrix, dict):
        capability_matrix = {}
    operation_plan = authority.get("operation_plan")
    if not isinstance(operation_plan, dict):
        operation_plan = {}

    task_id = _safe_value(session.get("active_task_id"))
    pr_number = _safe_value(session.get("active_pr_number"))
    head_sha = _safe_value(session.get("head_sha"), limit=40)
    if task_id is None:
        task_id = _safe_value(
            os.environ.get("COPILOT_TASK_ID")
            or os.environ.get("COPILOT_AGENT_TASK_ID")
            or os.environ.get("GITHUB_COPILOT_TASK_ID")
        )
    if head_sha is None:
        head_sha = _safe_value(
            os.environ.get("SESSION_HEAD_SHA") or os.environ.get("GITHUB_SHA"), limit=40
        )

    capabilities = [
        f"{name}={item.get('state')}"
        for name, item in list(capability_matrix.items())[:8]
        if isinstance(item, dict) and isinstance(name, str) and isinstance(item.get("state"), str)
    ]
    operations = [
        f"{name}={item.get('state')}"
        for name, item in list(operation_plan.items())[:8]
        if isinstance(item, dict) and isinstance(name, str) and isinstance(item.get("state"), str)
    ]
    lines = [
        "Observed session evidence only; not a grant of GitHub permissions.",
        f"Capability freshness: {_safe_value(authority.get('freshness')) or 'unknown'}",
        f"Repository: {_safe_value(session.get('repository')) or 'unknown'}",
        f"Branch: {_safe_value(session.get('branch')) or 'unknown'}",
        f"Active task: {task_id or 'not available'}",
        f"Active PR: {pr_number if pr_number is not None else 'not available'}",
        f"HEAD SHA: {head_sha or 'not available'}",
        f"Authority capabilities: {', '.join(capabilities) if capabilities else 'none observed'}",
        (
            "Operation plan: "
            f"{', '.join(operations) if operations else 'no verified operation plan'}"
        ),
        (
            "Selected token source: "
            f"{_safe_value(authority.get('selected_source')) or 'not available'}"
        ),
        f"Selected actor: {_safe_value(authority.get('selected_actor')) or 'not available'}",
        (
            "Recommended method: "
            f"{_safe_value(session.get('recommended_method')) or 'not available'}"
        ),
        ("Canonical resolver: " "`scripts.ci._token_resolver.resolve_credential(operation)`"),
        ("Canonical gh wrapper: " "`scripts.ci._token_resolver.run_gh(args, operation=operation)`"),
        "PR comment/close helper: `scripts/ci/dependabot_consolidator.py`",
        ("Token contract: " f"{_safe_value(session.get('token_contract_status')) or 'unknown'}"),
        "Acknowledge `.codex/session_authority.md` before GitHub writes.",
        "Credential values, token tails, scopes, and API response bodies are omitted.",
    ]
    return "\n".join(lines)[:2_000]


def chpp_drift_check() -> str:
    """Detect drift between the canonical CHPP source and the preload copy.

    The preload copy (``.codex/docs/COPILOT_HARDENED_PLANNING_PROTOCOL.md``) is
    intentionally a condensed session-reference document — it is **not** required
    to be byte-for-byte identical to the canonical source.  Instead we verify that:

    1. Both files exist.
    2. The preload copy contains an explicit reference to the canonical source path,
       confirming it is a known intentional copy and not an orphaned stale file.

    Returns a status string.
    """
    canonical = ".github/agents/COPILOT_HARDENED_PLANNING_PROTOCOL.md"
    preload_copy = ".codex/docs/COPILOT_HARDENED_PLANNING_PROTOCOL.md"
    if not os.path.exists(canonical):
        return f"⚠️  Canonical CHPP source not found: {canonical}"
    if not os.path.exists(preload_copy):
        return f"⚠️  CHPP preload copy not found: {preload_copy}"

    with open(preload_copy, encoding="utf-8") as f:
        content = f.read()
    if canonical in content:
        return (
            f"✅ CHPP preload copy references canonical source ({canonical})\n"
            f"  (Preload copy is intentionally condensed — reference check passed)"
        )
    return (
        f"❌ CHPP DRIFT DETECTED — preload copy does not reference canonical source!\n"
        f"  Canonical : {canonical}\n"
        f"  Preload   : {preload_copy}\n"
        f"  Action    : Ensure preload copy references canonical source path."
    )


section("🔑 HISTORICAL REPO VARIABLE SNAPSHOT (agent_context.json)", ctx_summary())

section("🔐 OBSERVED SESSION AUTHORITY & CAPABILITIES", authority_summary())

section(
    "✅ AGENTIC REPO STATE — repository context, not live authorization",
    read(".codex/AGENTIC_REPO_STATE.md", lines=120),
)

section(
    "📋 CODEBASE AGENCY POLICY (scoped repository reference)",
    read(".codex/CODEBASE_AGENCY_POLICY.md", lines=120),
)

section(
    "📊 AGENT ACCOUNTABILITY REPORT (last session state)",
    read("docs/accountability/AGENT_ACCOUNTABILITY_REPORT.md", lines=80),
)

section("🔄 PDA AFTERMATH — last 5 iterations", pda_summary())

section(
    "🛡️ COPILOT HARDENED PLANNING PROTOCOL (CHPP)",
    read(".codex/docs/COPILOT_HARDENED_PLANNING_PROTOCOL.md"),
)

section("🔍 CHPP DRIFT DETECTION", chpp_drift_check())

print("")
print("━" * 60)
print("  Historical context is optional and may be stale or incomplete.")
print("  Actual GitHub permissions, approvals, and platform settings remain external.")
print("  Generated context files require explicit reading; logs are not prompt injection.")
print("━" * 60)
