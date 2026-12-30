"""Canonical closeout session events and compatibility view rendering.

This module owns immutable session evidence under ``.codex/sessions/<pr>/``.
It never writes runtime SHA data into ``.secrets.baseline`` and it regenerates
PDA/accountability/changelog compatibility views from sealed events.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

REPO_ROOT = Path(__file__).resolve().parents[2]
SESSIONS_DIR = REPO_ROOT / ".codex" / "sessions"
COMPATIBILITY_DIR = REPO_ROOT / ".codex" / "compatibility"
PDA_COMPATIBILITY = REPO_ROOT / ".codex" / "compatibility" / "pda_iterations.jsonl"
ACCOUNTABILITY_COMPATIBILITY = REPO_ROOT / ".codex" / "compatibility" / "accountability.md"
CHANGELOG_COMPATIBILITY = REPO_ROOT / ".codex" / "compatibility" / "CHANGELOG.md"
ROOT_CHANGELOG = REPO_ROOT / "CHANGELOG.md"
LEGACY_PDA = REPO_ROOT / ".codex" / "aftermath" / "pda_iterations.jsonl"

EVENT_SCHEMA_VERSION = "1.0"


def utc_timestamp() -> str:
    return datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_date() -> str:
    return datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")


def _canonical_sha(value: str, *, field_name: str) -> str:
    normalized = str(value or "unknown").strip().lower()
    if normalized in {"", "unknown", "none", "n/a"}:
        return "unknown"
    if re.fullmatch(r"[0-9a-f]{40}", normalized):
        return normalized
    raise ValueError(f"Invalid {field_name}: expected 40 hexadecimal characters or 'unknown'")


def _safe_pr(pr_number: str | int) -> str:
    value = str(pr_number).strip()
    return value if value.isdigit() else "unknown"


def event_id_for(
    *,
    repository: str,
    pr_number: str | int,
    branch: str,
    base_sha: str,
    head_sha: str,
    kind: str,
    summary: str,
    outcome: str = "",
    actor: str = "",
    session_id: str = "",
    validation: Mapping[str, Any] | None = None,
    mutation_flags: Mapping[str, Any] | None = None,
) -> str:
    payload = {
        "repository": repository,
        "pr_number": _safe_pr(pr_number),
        "branch": branch,
        "base_sha": base_sha,
        "head_sha": head_sha,
        "kind": kind,
        "summary": summary,
        "outcome": outcome,
        "actor": actor,
        "session_id": session_id,
        "validation": dict(validation or {}),
        "mutation_flags": dict(mutation_flags or {}),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "evt-" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


def seal_event(
    *,
    repository: str,
    pr_number: str | int,
    branch: str,
    base_sha: str,
    head_sha: str,
    kind: str,
    outcome: str,
    summary: str,
    actor: str = "direct-execution",
    session_id: str = "",
    validation: Mapping[str, Any] | None = None,
    mutation_flags: Mapping[str, Any] | None = None,
    timestamp: str | None = None,
) -> tuple[dict[str, Any], bool]:
    """Seal one canonical event, returning ``(event, created)``.

    The event file is immutable: an existing event ID is verified for identical
    content and is never overwritten.
    """
    pr = _safe_pr(pr_number)
    base_sha = _canonical_sha(base_sha, field_name="base_sha")
    head_sha = _canonical_sha(head_sha, field_name="head_sha")
    event_id = event_id_for(
        repository=repository,
        pr_number=pr,
        branch=branch,
        base_sha=base_sha,
        head_sha=head_sha,
        kind=kind,
        summary=summary,
        outcome=outcome,
        actor=actor,
        session_id=session_id,
        validation=dict(validation or {}),
        mutation_flags=dict(mutation_flags or {}),
    )
    event = {
        "schema_version": EVENT_SCHEMA_VERSION,
        "event_id": event_id,
        "session_id": session_id,
        "repository": repository,
        "pr_number": int(pr) if pr.isdigit() else None,
        "branch": branch,
        "base_sha": base_sha,
        "head_sha": head_sha,
        "timestamp": timestamp or utc_timestamp(),
        "actor": actor,
        "kind": kind,
        "outcome": outcome,
        "summary": summary,
        "validation": dict(validation or {}),
        "mutation_flags": dict(mutation_flags or {}),
    }

    event_dir = SESSIONS_DIR / pr
    event_dir.mkdir(parents=True, exist_ok=True)
    event_path = event_dir / f"{event_id}.json"

    def semantically_equal(existing: Mapping[str, Any]) -> bool:
        identity_fields = (
            "schema_version",
            "repository",
            "pr_number",
            "branch",
            "base_sha",
            "head_sha",
            "actor",
            "session_id",
            "kind",
            "outcome",
            "summary",
            "validation",
            "mutation_flags",
        )
        return all(existing.get(field) == event.get(field) for field in identity_fields)

    if event_path.exists():
        existing = json.loads(event_path.read_text(encoding="utf-8"))
        if not semantically_equal(existing):
            raise ValueError(f"Event ID collision for {event_id}: existing identity differs")
        return existing, False

    encoded = json.dumps(event, indent=2, sort_keys=True) + "\n"
    try:
        descriptor = os.open(event_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        existing = json.loads(event_path.read_text(encoding="utf-8"))
        if not semantically_equal(existing):
            raise ValueError(f"Event ID collision for {event_id}: existing identity differs")
        return existing, False

    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        try:
            event_path.unlink(missing_ok=True)
        except OSError:
            # Rollback cleanup is best-effort; preserve the original write/fsync exception.
            pass
        raise
    return event, True


def load_events(pr_number: str | int | None = None) -> list[dict[str, Any]]:
    pr = _safe_pr(pr_number) if pr_number is not None else None
    roots = (
        [SESSIONS_DIR / pr]
        if pr is not None
        else (
            [path for path in SESSIONS_DIR.iterdir() if path.is_dir()]
            if SESSIONS_DIR.exists()
            else []
        )
    )
    events: list[dict[str, Any]] = []
    for root in roots:
        if not root.exists():
            continue
        for event_path in sorted(root.glob("*.json")):
            try:
                event = json.loads(event_path.read_text(encoding="utf-8"))
                if isinstance(event, dict):
                    events.append(event)
            except (json.JSONDecodeError, OSError):
                continue
    events.sort(key=lambda item: (str(item.get("timestamp", "")), str(item.get("event_id", ""))))
    return events


def closeout_status(pr_number: str | int | None = None) -> dict[str, Any]:
    """Return PR-scoped immutable closeout readiness derived from canonical events."""
    events = load_events(pr_number)
    closeout_events = [event for event in events if event.get("kind") == "closeout"]
    latest = closeout_events[-1] if closeout_events else None
    normalized_pr = str(pr_number)
    return {
        "ok": bool(closeout_events),
        "pr_number": int(normalized_pr) if normalized_pr.isdigit() else None,
        "event_count": len(closeout_events),
        "latest_event_id": latest.get("event_id") if latest else None,
        "latest_head_sha": latest.get("head_sha") if latest else None,
        "latest_timestamp": latest.get("timestamp") if latest else None,
    }


def verify_closeout(
    pr_number: str | int,
    head_sha: str | None = None,
) -> dict[str, Any]:
    """Verify canonical closeout evidence for one PR and optional exact head SHA."""
    pr = _safe_pr(pr_number)
    if pr == "unknown":
        return {"ok": False, "reason": "PR number is required"}

    normalized_head = ""
    if head_sha:
        normalized_head = str(head_sha).strip().lower()
        if not re.fullmatch(r"[0-9a-f]{40}", normalized_head):
            return {"ok": False, "reason": "invalid head SHA", "head_sha": normalized_head}

    events = [
        event
        for event in load_events(pr)
        if event.get("kind") == "closeout"
        and (not normalized_head or str(event.get("head_sha", "")).lower() == normalized_head)
    ]
    accountability_ready = any(
        isinstance(event.get("validation"), dict)
        and event.get("validation", {}).get("req4") is True
        for event in events
    )
    changelog_ready = any(
        isinstance(event.get("validation"), dict)
        and event.get("validation", {}).get("req5") is True
        for event in events
    )
    pda_ready = any(
        isinstance(event.get("validation"), dict)
        and (
            event.get("validation", {}).get("pda_date")
            or event.get("mutation_flags", {}).get("append_pda") is False
        )
        for event in events
    )
    latest = events[-1] if events else None
    return {
        "ok": bool(events),
        "pr_number": int(pr),
        "head_sha": normalized_head or None,
        "event_count": len(events),
        "event_ids": [event.get("event_id") for event in events],
        "latest_event_id": latest.get("event_id") if latest else None,
        "accountability_ready": accountability_ready,
        "changelog_ready": changelog_ready,
        "pda_ready": pda_ready,
    }


def render_pda_compatibility(pr_number: str | int | None = None) -> Path:
    COMPATIBILITY_DIR.mkdir(parents=True, exist_ok=True)
    events = load_events(pr_number)
    lines = []
    for event in events:
        lines.append(
            json.dumps(
                {
                    "type": "session",
                    "timestamp": event.get("timestamp", ""),
                    "session": event.get("session_id") or event.get("event_id"),
                    "pr_number": event.get("pr_number"),
                    "branch": event.get("branch", ""),
                    "git_sha": event.get("head_sha", ""),
                    "base_sha": event.get("base_sha", ""),
                    "pattern_id": event.get("kind", "session-event"),
                    "summary": event.get("summary", ""),
                    "status": (
                        "success"
                        if event.get("outcome") in {"success", "completed", "ready"}
                        else str(event.get("outcome", "unknown"))
                    ),
                    "outcome": event.get("outcome", "unknown"),
                    "event_id": event.get("event_id", ""),
                    "validation": event.get("validation", {}),
                    "mutation_flags": event.get("mutation_flags", {}),
                },
                sort_keys=True,
            )
            + "\n"
        )
    PDA_COMPATIBILITY.write_text("".join(lines), encoding="utf-8")
    return PDA_COMPATIBILITY


def render_accountability_compatibility(pr_number: str | int | None = None) -> Path:
    COMPATIBILITY_DIR.mkdir(parents=True, exist_ok=True)
    events = load_events(pr_number)
    lines = [
        "# Derived Session Accountability\n",
        "\n",
        "Generated from `.codex/sessions/` immutable events.\n",
        "\n",
    ]
    for event in events:
        lines.extend(
            [
                f"## {event.get('kind', 'session')} — {event.get('event_id', '')}\n",
                f"- Repository: `{event.get('repository', '')}`\n",
                f"- PR: #{event.get('pr_number', 'unknown')}\n",
                f"- Branch: `{event.get('branch', '')}`\n",
                f"- Base SHA: `{event.get('base_sha', '')}`\n",
                f"- Head SHA: `{event.get('head_sha', '')}`\n",
                f"- Timestamp: `{event.get('timestamp', '')}`\n",
                f"- Outcome: `{event.get('outcome', '')}`\n",
                f"- Summary: {event.get('summary', '')}\n",
                "\n",
            ]
        )
    ACCOUNTABILITY_COMPATIBILITY.write_text(
        "".join(lines).rstrip() + "\n",
        encoding="utf-8",
    )
    return ACCOUNTABILITY_COMPATIBILITY


def _render_root_changelog_compatibility(
    events: list[dict[str, Any]],
    pr_number: str | int,
) -> None:
    if not ROOT_CHANGELOG.is_file() or not events:
        return
    pr = _safe_pr(pr_number)
    changelog_events = [
        event
        for event in events
        if isinstance(event.get("validation"), dict)
        and event.get("validation", {}).get("req5") is True
    ]
    if not changelog_events:
        return
    event = changelog_events[-1]
    heading = f"### Fixed (canonical session evidence — PR #{pr})"
    entry = (
        f"{heading}\n"
        f"- {utc_date()}: {event.get('summary', 'Rendered canonical closeout evidence')} "
        f"[direct-execution] ({event.get('event_id', '')}).\n"
    )
    content = ROOT_CHANGELOG.read_text(encoding="utf-8")
    unreleased = re.search(r"^## \[Unreleased\]\s*$", content, re.MULTILINE)
    if unreleased is None:
        return
    next_h2 = re.search(r"^## ", content[unreleased.end() :], re.MULTILINE)
    section_end = unreleased.end() + next_h2.start() if next_h2 is not None else len(content)
    section = content[unreleased.end() : section_end]
    existing = re.compile(
        rf"^{re.escape(heading)}$.*?(?=^### |^## |\Z)",
        re.MULTILINE | re.DOTALL,
    )
    if existing.search(section):
        section = existing.sub(entry.rstrip() + "\n", section, count=1)
    else:
        section = "\n\n" + entry + section.lstrip("\n")
    ROOT_CHANGELOG.write_text(
        content[: unreleased.end()] + section + content[section_end:],
        encoding="utf-8",
    )


def render_changelog_compatibility(pr_number: str | int | None = None) -> Path:
    COMPATIBILITY_DIR.mkdir(parents=True, exist_ok=True)
    events = load_events(pr_number)
    lines = ["# Changelog Compatibility View\n", "\n", "## [Unreleased]\n", "\n"]
    for event in events:
        lines.append(
            f"- PR #{event.get('pr_number', 'unknown')} — `{event.get('head_sha', '')}` — "
            f"{event.get('summary', '')} ({event.get('event_id', '')})\n"
        )
    CHANGELOG_COMPATIBILITY.write_text("".join(lines), encoding="utf-8")
    if pr_number is not None:
        _render_root_changelog_compatibility(events, pr_number)
    return CHANGELOG_COMPATIBILITY


def render_compatibility_views(pr_number: str | int | None = None) -> dict[str, str]:
    pda = render_pda_compatibility(pr_number)
    accountability = render_accountability_compatibility(pr_number)
    changelog = render_changelog_compatibility(pr_number)
    return {
        "pda": str(pda),
        "accountability": str(accountability),
        "changelog": str(changelog),
    }


def migrate_legacy_pda(pr_number: str | int | None = None) -> dict[str, Any]:
    """Seal legacy PDA JSONL rows as immutable migration events without
    appending or rewriting the legacy file.
    """
    if not LEGACY_PDA.exists():
        return {"created": 0, "existing": 0, "events": []}

    created = 0
    existing = 0
    events: list[dict[str, Any]] = []
    for line in LEGACY_PDA.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(row, dict):
            continue
        row_pr = row.get("pr_number")
        if pr_number is not None and str(row_pr) != str(pr_number):
            continue
        event, was_created = seal_event(
            repository="Aries-Serpent/_codex_",
            pr_number=row_pr if row_pr is not None else "unknown",
            branch=str(row.get("branch") or "unknown"),
            base_sha="unknown",
            head_sha=(
                str(row.get("git_sha") or "unknown")
                if re.fullmatch(r"[0-9a-fA-F]{40}", str(row.get("git_sha") or ""))
                else "unknown"
            ),
            kind="legacy-pda-migration",
            outcome=str(row.get("outcome") or row.get("status") or "unknown"),
            summary=str(row.get("summary") or row.get("session") or "Migrated legacy PDA event"),
            timestamp=str(row.get("timestamp") or utc_timestamp()),
            validation={"migrated": True},
            mutation_flags={"source": "legacy-pda", "legacy_append": True},
        )
        events.append(event)
        created += int(was_created)
        existing += int(not was_created)

    views = render_compatibility_views(pr_number)
    return {"created": created, "existing": existing, "events": events, "views": views}
