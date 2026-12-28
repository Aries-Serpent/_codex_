#!/usr/bin/env python3
"""Build the deterministic startup health packet for a Copilot session."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from importlib import import_module
from pathlib import Path
from typing import Any

cdx_context = import_module("scripts.ci.cdx_context" if __package__ else "cdx_context")
CANDIDATE = cdx_context.CANDIDATE
CANDIDATE_ID = cdx_context.CANDIDATE_ID
LEGACY_CANDIDATE = cdx_context.LEGACY_CANDIDATE
build_cdx_context = cdx_context.build_cdx_context
refresh_cdx_context = cdx_context.refresh_cdx_context

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
MANIFEST = ROOT / ".codex" / "session_access_manifest.json"
CONTEXT = ROOT / ".codex" / "agent_context.json"
PACKET = ROOT / ".codex" / "session_startup_packet.json"
SESSION_DB = ROOT / ".codex" / "session_logs.db"
LIVING_DOC_PATHS = (
    ROOT / "docs/accountability/.codex/archive/reports/AGENT_ACCOUNTABILITY_REPORT.md",
    ROOT / "CHANGELOG.md",
    ROOT / ".codex/aftermath/pda_iterations.jsonl",
)
SESSION_CONTEXT_SCHEMA_VERSION = 1
_CAPABILITY_STATES = {
    "verified",
    "operation_denied",
    "protected_resource",
    "invalid_credential",
    "rate_limited",
    "transport_failure",
    "http_failure",
    "not_probed",
    "eligible_by_permission",
    "unverified",
    "requires_current_sha_evidence",
    "requires_protected_controls",
}
_MAX_AUTH_FIELD_CHARS = 160
_MAX_CAPABILITIES = 32
_MAX_CREDENTIALS = 16


def build_maintainer_context() -> dict:
    from scripts.autonomous.maintainer_control import load_catalog

    return {"maintainer_control_plane": load_catalog()}


def build_discovery_context() -> dict:
    return build_cdx_context() | build_maintainer_context()


def _bounded(value: Any) -> str | None:
    """Return a small scalar suitable for a redaction-safe session packet."""
    if not isinstance(value, str):
        return None
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", "?", value).strip()
    return cleaned[:_MAX_AUTH_FIELD_CHARS] if cleaned else None


def _bounded_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _parse_timestamp(value: Any) -> datetime | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _latest_session_end(db_path: Path) -> datetime | None:
    if not db_path.is_file():
        return None
    try:
        with sqlite3.connect(str(db_path)) as connection:
            row = connection.execute("""
                SELECT ts
                FROM session_events
                WHERE message LIKE '%session_end%' OR meta LIKE '%session_end%'
                ORDER BY ts DESC
                LIMIT 1
                """).fetchone()
    except sqlite3.Error:
        return None
    return _parse_timestamp(row[0]) if row else None


def _living_docs_stale(
    *,
    now: datetime | None = None,
    db_path: Path | None = None,
    paths: tuple[Path, ...] | None = None,
) -> bool:
    current = now or datetime.now(timezone.utc)
    selected_db = db_path or Path(
        os.environ.get("CODEX_SESSION_LOG_DB_PATH")
        or os.environ.get("CODEX_LOG_DB_PATH")
        or SESSION_DB
    )
    reference = _latest_session_end(selected_db) or current

    for path in paths or LIVING_DOC_PATHS:
        if not path.is_file():
            return True
        try:
            modified = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
        except OSError:
            return True
        if modified + timedelta(hours=24) < reference:
            return True
    return False


def _active_number(manifest: dict, *keys: str) -> int | None:
    for key in keys:
        value = _bounded_int(manifest.get(key))
        if value is not None and value > 0:
            return value
    for key in ("PR_NUMBER", "PULL_REQUEST_NUMBER", "GITHUB_EVENT_NUMBER"):
        value = _bounded_int(os.environ.get(key))
        if value is not None and value > 0:
            return value
    prs = manifest.get("open_prs")
    if isinstance(prs, list) and len(prs) == 1:
        value = _bounded_int(prs[0])
        return value if value is not None and value > 0 else None
    return None


def _active_task_id(manifest: dict) -> str | None:
    candidates = [
        manifest.get("active_task_id"),
        manifest.get("task_id"),
        os.environ.get("COPILOT_TASK_ID"),
        os.environ.get("COPILOT_AGENT_TASK_ID"),
        os.environ.get("GITHUB_COPILOT_TASK_ID"),
    ]
    active = manifest.get("active_task")
    if isinstance(active, dict):
        candidates.insert(0, active.get("id"))
    elif isinstance(active, str):
        candidates.insert(0, active)
    return next(
        (safe for item in candidates if (safe := _bounded(item)) is not None),
        None,
    )


def _authority_summary(raw: Any, *, now: datetime) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    observed_at = _bounded(raw.get("observed_at"))
    observed_dt = _parse_timestamp(observed_at)
    ttl = _bounded_int(raw.get("freshness_ttl_seconds"))
    ttl = ttl if ttl is not None and ttl > 0 else 300
    age = int((now - observed_dt).total_seconds()) if observed_dt is not None else None
    capabilities: dict[str, dict[str, Any]] = {}
    raw_matrix = raw.get("capability_matrix")
    if isinstance(raw_matrix, dict):
        for name, item in list(raw_matrix.items())[:_MAX_CAPABILITIES]:
            safe_name = _bounded(name)
            if safe_name is None or not isinstance(item, dict):
                continue
            state = _bounded(item.get("state"))
            if state not in _CAPABILITY_STATES:
                continue
            status = _bounded_int(item.get("http_status"))
            capabilities[safe_name] = {
                "state": state,
                "http_status": status,
                "required_permission": _bounded(item.get("required_permission")),
            }
    operation_plan: dict[str, dict[str, Any]] = {}
    raw_operations = raw.get("operation_plan")
    if isinstance(raw_operations, dict):
        for name, item in list(raw_operations.items())[:_MAX_CAPABILITIES]:
            safe_name = _bounded(name)
            if safe_name is None or not isinstance(item, dict):
                continue
            state = _bounded(item.get("state"))
            if state not in _CAPABILITY_STATES:
                continue
            operation_plan[safe_name] = {
                "state": state,
                "http_status": _bounded_int(item.get("http_status")),
                "required_permission": _bounded(item.get("required_permission")),
            }
    credentials: list[dict[str, Any]] = []
    raw_credentials = raw.get("credentials")
    if isinstance(raw_credentials, list):
        for item in raw_credentials[:_MAX_CREDENTIALS]:
            if not isinstance(item, dict):
                continue
            permissions = item.get("repository_permissions")
            credentials.append(
                {
                    "source": _bounded(item.get("source")),
                    "actor": _bounded(item.get("actor")),
                    "state": _bounded(item.get("state")),
                    "repository_permissions": (
                        {
                            str(name)[:_MAX_AUTH_FIELD_CHARS]: value
                            for name, value in permissions.items()
                            if isinstance(name, str) and isinstance(value, bool)
                        }
                        if isinstance(permissions, dict)
                        else {}
                    ),
                }
            )
    permissions = raw.get("repository_permissions")
    return {
        "observed_at": observed_at,
        "freshness_ttl_seconds": ttl,
        "freshness": (
            "fresh"
            if age is not None and 0 <= age <= ttl
            else "stale" if age is not None else "unknown"
        ),
        "selected_actor": _bounded(raw.get("selected_actor")),
        "selected_source": _bounded(raw.get("selected_source")),
        "repository_permissions": (
            {
                str(name)[:_MAX_AUTH_FIELD_CHARS]: value
                for name, value in permissions.items()
                if isinstance(name, str) and isinstance(value, bool)
            }
            if isinstance(permissions, dict)
            else {}
        ),
        "capability_matrix": capabilities,
        "operation_plan": operation_plan,
        "credentials": credentials,
    }


def build_session_context(manifest: dict, *, now: datetime | None = None) -> dict[str, Any]:
    """Build a bounded, credential-free authority and active-task snapshot."""
    current = now or datetime.now(timezone.utc)
    authority = _authority_summary(manifest.get("authority"), now=current)

    sha = next(
        (
            safe
            for candidate in (
                manifest.get("head_sha"),
                manifest.get("session_sha"),
                os.environ.get("SESSION_HEAD_SHA"),
                os.environ.get("GITHUB_SHA"),
            )
            if (safe := _bounded(candidate))
        ),
        None,
    )
    context = {
        "schema_version": SESSION_CONTEXT_SCHEMA_VERSION,
        "entry_contract_ack_required": True,
        "manifest_generated_at": _bounded(manifest.get("generated_at")),
        "repository": _bounded(manifest.get("repo")),
        "branch": _bounded(manifest.get("branch") or os.environ.get("GITHUB_HEAD_REF")),
        "active_task_id": _active_task_id(manifest),
        "active_pr_number": _active_number(
            manifest, "active_pr_number", "pr_number", "pull_request_number"
        ),
        "head_sha": sha,
        "authority": authority,
        "recommended_method": _bounded(manifest.get("recommended_method")),
        "token_contract_status": _bounded(manifest.get("token_contract_status")),
        "authority_artifacts": {
            "json": ".codex/session_authority.json",
            "markdown": ".codex/session_authority.md",
            "manifest": ".codex/session_access_manifest.json",
        },
    }
    return context


def _capability_fingerprint(context: dict[str, Any]) -> str:
    encoded = json.dumps(
        {
            "schema_version": context.get("schema_version"),
            "authority": context.get("authority"),
        },
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


def _escaped_json_hash(value: str) -> str:
    escaped: list[str] = []
    for index, character in enumerate(value):
        if index > 0 and index % 8 == 0:
            escaped.append(f"\\u{ord(character):04x}")
        else:
            escaped.append(character)
    return '"' + "".join(escaped) + '"'


def _serialize_packet(packet: dict[str, Any]) -> str:
    serialized = json.dumps(packet, indent=2)
    session_context = packet.get("session_context", {})
    hash_values = (
        session_context.get("head_sha") if isinstance(session_context, dict) else None,
        packet.get("head_sha"),
        packet.get("session_context_fingerprint"),
    )
    for value in dict.fromkeys(item for item in hash_values if isinstance(item, str)):
        if re.fullmatch(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})", value):
            serialized = serialized.replace(
                json.dumps(value),
                _escaped_json_hash(value),
                1,
            )
    return serialized + "\n"


def _score(
    manifest: dict,
    context: dict,
    token_ok: bool,
    *,
    living_doc_stale: bool = False,
) -> tuple[int, list[str]]:
    score = 100
    fixes: list[str] = []
    drift = manifest.get("branch_drift_severity", "UNKNOWN")
    if drift == "CRITICAL":
        score -= 30
        fixes.append("Rebase from latest main before editing")
    elif drift == "HIGH":
        score -= 15
        fixes.append("Review branch drift and enable sweep protection")
    elif drift == "UNKNOWN":
        fixes.append("Verify branch drift against origin/main")
    if not token_ok:
        score -= 5
        fixes.append("Review token-contract warnings")
    try:
        failure_rate = float(str(context.get("CODEX_CI_FAILURE_RATE", "0")).split(":")[0])
    except ValueError:
        failure_rate = 0
    try:
        threshold = float(context.get("CODEX_CI_FAILURE_THRESHOLD", 10))
    except (TypeError, ValueError):
        threshold = 10
    if failure_rate > threshold:
        score -= 10
        fixes.append("Investigate CI failure rate above threshold")
    if living_doc_stale:
        score -= 10
        fixes.append("Refresh stale living documentation")
    return max(0, min(100, score)), fixes


def build_packet(manifest: dict | None = None, context: dict | None = None) -> dict:
    """Build a packet with numeric CI rate; unavailable rates are ``None``."""
    if manifest is None:
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {}
    context = (
        context
        if context is not None
        else (json.loads(CONTEXT.read_text(encoding="utf-8")) if CONTEXT.exists() else {})
    )
    token_status = str(
        os.environ.get("TOKEN_CONTRACT_STATUS") or manifest.get("token_contract_status", "pass")
    )
    token_ok = token_status == "pass"
    ci_failure_rate_raw = str(context.get("CODEX_CI_FAILURE_RATE", "unknown"))
    rate_value, separator, rate_status = ci_failure_rate_raw.partition(":")
    try:
        ci_failure_rate_value = float(rate_value)
    except ValueError:
        ci_failure_rate_value = None
    ci_failure_status = (
        rate_status if separator and rate_value and ci_failure_rate_value is not None else None
    )
    living_doc_stale = _living_docs_stale()
    score, fixes = _score(
        manifest,
        context,
        token_ok,
        living_doc_stale=living_doc_stale,
    )
    packet = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "branch_drift_severity": manifest.get("branch_drift_severity", "UNKNOWN"),
        "main_commits_ahead": manifest.get("main_commits_ahead", 0),
        "ci_failure_rate": ci_failure_rate_value,
        "ci_failure_status": ci_failure_status,
        "ci_failure_rate_raw": ci_failure_rate_raw,
        "token_contract": token_status,
        "bootstrap_health_score": score,
        "status": "GREEN" if score >= 80 else "YELLOW" if score >= 50 else "RED",
        "living_doc_freshness": "stale" if living_doc_stale else "fresh",
        "must_fix_before_editing": fixes,
    }
    session_context = build_session_context(manifest)
    packet["session_context"] = session_context
    packet["authority"] = session_context["authority"]
    packet["session_context_fingerprint"] = _capability_fingerprint(session_context)
    packet.update(build_discovery_context())
    return packet


def validate_packet(packet: dict, *, require_fresh_authority: bool = True) -> None:
    """Reject omitted or stale catalog fields against current explicit local sources."""
    expected = build_discovery_context()
    if not isinstance(packet, dict) or any(key not in packet for key in expected):
        raise ValueError("startup packet CDX catalog missing or stale")
    try:
        actual = {key: packet[key] for key in expected}
        registry = actual["skills_registry"]
        actual["skills_registry"] = {key: registry[key] for key in expected["skills_registry"]}
        actual["skills_registry"]["skills"] = [
            row
            for row in registry["skills"]
            if isinstance(row, dict)
            and isinstance(row.get("id"), str)
            and row["id"].startswith(("cdx_", "cdx-"))
        ]
        actual["skills_registry"]["agent_candidates"] = [
            row
            for row in registry["agent_candidates"]
            if isinstance(row, dict)
            and (row.get("id") == CANDIDATE_ID or row.get("path") in {CANDIDATE, LEGACY_CANDIDATE})
        ]
        actual["maintainer_control_plane"] = packet["maintainer_control_plane"]
        actual_json = json.dumps(actual, sort_keys=True, allow_nan=False)
    except (ValueError, TypeError, KeyError) as exc:
        raise ValueError("startup packet CDX catalog missing or stale") from exc
    if actual_json != json.dumps(expected, sort_keys=True, allow_nan=False):
        raise ValueError("startup packet CDX catalog missing or stale")
    # Packets predating the session-context schema remain readable. New packets
    # must carry a complete, fresh, internally consistent capability snapshot.
    if "session_context" not in packet and "session_context_fingerprint" not in packet:
        return
    session_context = packet.get("session_context")
    if not isinstance(session_context, dict):
        raise ValueError("startup packet session capabilities missing or stale")
    if (
        session_context.get("schema_version") != SESSION_CONTEXT_SCHEMA_VERSION
        or session_context.get("entry_contract_ack_required") is not True
        or not isinstance(session_context.get("authority"), dict)
        or packet.get("session_context_fingerprint") != _capability_fingerprint(session_context)
        or ("authority" in packet and packet["authority"] != session_context["authority"])
    ):
        raise ValueError("startup packet session capabilities missing or stale")
    authority = session_context.get("authority")
    if isinstance(authority, dict):
        matrix = authority.get("capability_matrix")
        if not isinstance(matrix, dict) or len(matrix) > _MAX_CAPABILITIES:
            raise ValueError("startup packet session capabilities missing or stale")
        for name, observation in matrix.items():
            if (
                not isinstance(name, str)
                or len(name) > _MAX_AUTH_FIELD_CHARS
                or not isinstance(observation, dict)
                or observation.get("state") not in _CAPABILITY_STATES
            ):
                raise ValueError("startup packet session capabilities missing or stale")
        operations = authority.get("operation_plan", {})
        if not isinstance(operations, dict) or len(operations) > _MAX_CAPABILITIES:
            raise ValueError("startup packet session capabilities missing or stale")
        for name, observation in operations.items():
            if (
                not isinstance(name, str)
                or len(name) > _MAX_AUTH_FIELD_CHARS
                or not isinstance(observation, dict)
                or observation.get("state") not in _CAPABILITY_STATES
            ):
                raise ValueError("startup packet session capabilities missing or stale")
        if require_fresh_authority:
            observed_at = _parse_timestamp(authority.get("observed_at"))
            ttl = _bounded_int(authority.get("freshness_ttl_seconds"))
            if observed_at is None or ttl is None or ttl <= 0:
                raise ValueError("startup packet session capabilities missing or stale")
            age = int((datetime.now(timezone.utc) - observed_at).total_seconds())
            if age < 0 or age > ttl or authority.get("freshness") != "fresh":
                raise ValueError("startup packet session capabilities missing or stale")


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=PACKET)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--validate", action="store_true")
    actions.add_argument("--refresh-context", action="store_true")
    args = parser.parse_args(raw_argv)
    if args.validate or args.refresh_context:
        try:
            packet = json.loads(args.output.read_text(encoding="utf-8"))
            if not isinstance(packet, dict):
                raise ValueError("startup packet must be an object")
        except (OSError, ValueError):
            print("BLOCKED: startup packet could not be read as a JSON object")
            return 2
        if args.validate:
            try:
                validate_packet(packet, require_fresh_authority=False)
            except ValueError:
                print("BLOCKED: startup packet CDX catalog missing or stale")
                return 2
            print("Startup packet CDX catalog validated (offline)")
            return 0
        refresh_cdx_context(packet)
        packet.update(build_maintainer_context())
        session_context = packet.get("session_context")
        if isinstance(session_context, dict):
            packet["session_context_fingerprint"] = _capability_fingerprint(session_context)
    else:
        manifest_was_explicit = "--manifest" in raw_argv
        manifest_payload: dict[str, Any] | None = None
        if manifest_was_explicit:
            if not args.manifest.is_file():
                print("BLOCKED: explicit runtime manifest is missing")
                return 2
            try:
                parsed = json.loads(args.manifest.read_text(encoding="utf-8"))
                if not isinstance(parsed, dict):
                    raise ValueError("runtime manifest must be a JSON object")
            except (OSError, json.JSONDecodeError, ValueError):
                print("BLOCKED: explicit runtime manifest is missing or malformed")
                return 2
            manifest_payload = parsed
        elif args.manifest.is_file():
            try:
                parsed = json.loads(args.manifest.read_text(encoding="utf-8"))
                if isinstance(parsed, dict):
                    manifest_payload = parsed
            except (OSError, json.JSONDecodeError):
                manifest_payload = None
        packet = build_packet(manifest_payload)
    validate_packet(packet, require_fresh_authority=not args.refresh_context)
    args.output.write_text(_serialize_packet(packet), encoding="utf-8")
    gh_env = os.environ.get("GITHUB_ENV")
    if gh_env and not args.refresh_context:
        with open(gh_env, "a", encoding="utf-8") as handle:
            handle.write(f"SESSION_BOOTSTRAP_HEALTH={packet['bootstrap_health_score']}\n")
            handle.write(f"BRANCH_DRIFT_SEVERITY={packet['branch_drift_severity']}\n")
    print(json.dumps(packet, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
