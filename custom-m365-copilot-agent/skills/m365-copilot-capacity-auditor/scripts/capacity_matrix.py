#!/usr/bin/env python3
"""Offline capacity-matrix normalizer for uploaded M365 Copilot evidence."""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import re
import sys
from datetime import datetime
from typing import Any, Iterable

OUTCOME_STATES = {
    "CONFIRMED_ENABLED",
    "CONFIRMED_DISABLED",
    "LICENSE_PRESENT_FEATURE_DISABLED",
    "LICENSE_PRESENT_ASSIGNMENT_MISSING",
    "ADMIN_ACTION_REQUIRED",
    "BILLING_REQUIRED",
    "POLICY_BLOCKED",
    "ROLLOUT_DEPENDENT",
    "PERMISSION_BLOCKED",
    "NOT_APPLICABLE",
    "INSUFFICIENT_EVIDENCE",
}

ENTITLEMENT_VALUES = {
    "no_license",
    "per_user_license",
    "copilot_chat_basic",
    "copilot_chat_premium",
    "copilot_studio",
    "payg",
    "readiness_candidate",
    "unknown",
}

POLICY_VALUES = {
    "enabled",
    "disabled",
    "partially_enabled",
    "admin_action_required",
    "policy_conflict",
    "unknown",
}

ASSIGNMENT_VALUES = {
    "all_users",
    "specific_users_groups",
    "no_users",
    "not_assigned",
    "unknown",
}

AVAILABILITY_VALUES = {
    "generally_available",
    "frontier_preview",
    "rollout_dependent",
    "region_restricted",
    "mobile_restricted",
    "unsupported",
    "unknown",
}

BILLING_VALUES = {
    "included",
    "paygo_required",
    "spending_policy_required",
    "budget_limit",
    "not_applicable",
    "unknown",
}

KNOWLEDGE_VALUES = {
    "public",
    "sharepoint_onedrive",
    "teams_outlook_meetings",
    "copilot_connector",
    "cross_tenant_external",
    "permission_blocked",
    "unknown",
}

LIFECYCLE_VALUES = {
    "available",
    "requested",
    "approved",
    "deployed_assigned",
    "blocked",
    "removed",
    "soft_deleted",
    "unknown",
}

SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----", re.IGNORECASE),
    re.compile(
        r"\b(?:api[_ -]?key|apikey|bearer[_ -]?token)\b.{0,24}\s*[:=]\s*[A-Za-z0-9._~+/=-]{12,}",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,})\b"),
    re.compile(
        r"\b(?:password|passwd|client[_ -]?secret|license[_ -]?key)\b.{0,24}"
        r"\s*[:=]\s*[A-Za-z0-9._~+/=-]{8,}",
        re.IGNORECASE,
    ),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
)

FORBIDDEN_PATHS = (
    "/.git/",
    "/.github/",
    "/.codex/",
    "/.vscode/",
)

FORBIDDEN_PATH_PATTERNS = (
    re.compile(r"/(?:home|workspace|workspaces)/[^/\s]+/[^/\s]+/", re.IGNORECASE),
    re.compile(r"[A-Za-z0-9-]+[/\\]_[A-Za-z0-9_-]+_", re.IGNORECASE),
    re.compile(r"(?:^|[/\\])(?:\.git|\.github|\.codex|\.vscode)(?:[/\\]|$)", re.IGNORECASE),
)

OFFICIAL_SOURCE_HOSTS = {
    "learn.microsoft.com",
    "support.microsoft.com",
    "techcommunity.microsoft.com",
    "www.microsoft.com",
    "microsoft.com",
}

PRIVATE_URL_PATTERNS = (
    re.compile(
        r"\bhttps?://(?:localhost|127(?:\.\d{1,3}){3}|10(?:\.\d{1,3}){3}|"
        r"192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2})(?::\d+)?\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bhttps?://[^/\s]*(?:\.sharepoint\.com|\.office\.com|\.office365\.com|"
        r"\.windows\.net|\.azure\.com|\.powerplatform\.com|graph\.microsoft\.com)\b",
        re.IGNORECASE,
    ),
)


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    return ""


def _normalized(value: Any) -> str:
    text = _text(value)
    if not text:
        return "unknown"
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "unknown"


def _confidence(value: Any) -> float | str:
    if type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 1:
        return float(value)
    return "unknown"


def _string_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [item.strip() for item in value if isinstance(item, str) and item.strip()]
    if isinstance(value, str) and value.strip():
        text = value.strip()
        parts = [part.strip() for part in re.split(r"[;|]", text)]
        if len(parts) == 1:
            parts = [part.strip() for part in text.split(",") if part.strip()]
        return [part for part in parts if part]
    return []


def _reject_sensitive_text(value: Any, location: str) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            _reject_sensitive_text(key, location)
            _reject_sensitive_text(child, location)
        return
    if isinstance(value, list):
        for child in value:
            _reject_sensitive_text(child, location)
        return
    if not isinstance(value, str):
        return
    lower = value.lower()
    for forbidden in FORBIDDEN_PATHS:
        if forbidden.lower() in lower:
            raise ValueError(f"{location} contains a forbidden repository or core path")
    for pattern in FORBIDDEN_PATH_PATTERNS:
        if pattern.search(value):
            raise ValueError(f"{location} contains a forbidden repository or core path")
    for pattern in PRIVATE_URL_PATTERNS:
        if pattern.search(value):
            raise ValueError(f"{location} contains a private or credential-bearing URL")
    for pattern in SECRET_PATTERNS:
        if pattern.search(value):
            raise ValueError(f"{location} contains secret-shaped content")


def _official_source_urls(values: Iterable[str]) -> tuple[list[str], list[str]]:
    official: list[str] = []
    rejected: list[str] = []
    for value in values:
        text = value.strip()
        match = re.match(r"https?://([^/]+)", text, re.IGNORECASE)
        if not match:
            rejected.append(text)
            continue
        host = match.group(1).lower().split("@", 1)[-1].split(":", 1)[0]
        if host not in OFFICIAL_SOURCE_HOSTS:
            rejected.append(text)
            continue
        if text.lower().startswith("http://"):
            rejected.append(text)
            continue
        official.append(text)
    return list(dict.fromkeys(official)), list(dict.fromkeys(rejected))


def _parse_iso_date(value: str) -> datetime | None:
    text = _text(value)
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.replace(tzinfo=None)
        return parsed
    except (TypeError, ValueError):
        return None


def _normalize_evidence_row(item: dict[str, Any], index: int) -> dict[str, Any]:
    entitlement = _normalized(item.get("entitlement"))
    tenant_policy = _normalized(item.get("tenant_policy"))
    assignment = _normalized(item.get("assignment"))
    availability = _normalized(item.get("availability"))
    billing = _normalized(item.get("billing"))
    knowledge_permissions = _normalized(item.get("knowledge_permissions") or item.get("knowledge"))
    lifecycle = _normalized(item.get("lifecycle"))

    entitlement = entitlement if entitlement in ENTITLEMENT_VALUES else "unknown"
    tenant_policy = tenant_policy if tenant_policy in POLICY_VALUES else "unknown"
    assignment = assignment if assignment in ASSIGNMENT_VALUES else "unknown"
    availability = availability if availability in AVAILABILITY_VALUES else "unknown"
    billing = billing if billing in BILLING_VALUES else "unknown"
    knowledge_permissions = (
        knowledge_permissions if knowledge_permissions in KNOWLEDGE_VALUES else "unknown"
    )
    lifecycle = lifecycle if lifecycle in LIFECYCLE_VALUES else "unknown"

    explicit_outcome = _text(item.get("outcome") or item.get("state")).upper()
    explicit_outcome = re.sub(r"[^A-Z0-9]+", "_", explicit_outcome).strip("_")
    if explicit_outcome not in OUTCOME_STATES:
        explicit_outcome = "unknown"

    evidence_refs = _string_list(item.get("evidence_refs") or item.get("evidence"))
    raw_source_urls = _string_list(item.get("source_urls") or item.get("source_url"))
    source_urls, rejected_source_urls = _official_source_urls(raw_source_urls)
    contradictory = _string_list(item.get("contradictory_evidence") or item.get("contradictions"))
    for rejected_url in rejected_source_urls:
        contradictory.append(f"Unverified or unsupported source URL: {rejected_url}")
    contradictory = list(dict.fromkeys(contradictory))

    attribution = _normalized(item.get("attribution"))
    if attribution not in {"supplied", "observed", "documented", "unknown"}:
        attribution = "unknown"

    evidence_source = _text(item.get("evidence_source")) or ""
    tenant_scope = _text(item.get("tenant_scope")) or ""
    evidence_date = _text(item.get("evidence_date")) or ""
    evidence_type = _text(item.get("evidence_type")) or "unknown"
    freshness = _text(item.get("freshness")) or "unknown"

    missing_required_fields: list[str] = []
    for field_name, value in (
        ("capability", _text(item.get("capability"))),
        ("scope", _text(item.get("scope"))),
        ("entitlement", entitlement),
        ("tenant_policy", tenant_policy),
        ("assignment", assignment),
        ("availability", availability),
        ("billing", billing),
        ("knowledge_permissions", knowledge_permissions),
        ("lifecycle", lifecycle),
        ("evidence_source", evidence_source),
        ("evidence_date", evidence_date),
        ("evidence_type", evidence_type),
        ("attribution", attribution),
        ("freshness", freshness),
    ):
        if not value or value == "unknown":
            missing_required_fields.append(field_name)

    return {
        "id": _text(item.get("id")) or f"CAP-{index:03d}",
        "capability": _text(item.get("capability")) or "unknown",
        "scope": _text(item.get("scope")) or "unknown",
        "evidence_source": evidence_source,
        "tenant_scope": tenant_scope,
        "entitlement": entitlement,
        "tenant_policy": tenant_policy,
        "assignment": assignment,
        "availability": availability,
        "billing": billing,
        "knowledge_permissions": knowledge_permissions,
        "lifecycle": lifecycle,
        "outcome": explicit_outcome,
        "confidence": _confidence(item.get("confidence")),
        "evidence_refs": evidence_refs,
        "source_urls": source_urls,
        "evidence_date": evidence_date,
        "evidence_type": evidence_type,
        "attribution": attribution,
        "contradictory_evidence": contradictory,
        "freshness": freshness,
        "missing_required_fields": missing_required_fields,
        "required_tenant_action": _string_list(
            item.get("required_tenant_action") or item.get("tenant_action_required")
        ),
        "tenant_owner": _text(item.get("tenant_owner")) or "",
        "next_verification": _text(item.get("next_verification")) or "",
    }


def _evidence_is_fresh(
    row: dict[str, Any],
    source_cutoff: str,
    freshness_window_days: int,
) -> bool:
    freshness = _normalized(row["freshness"])
    if freshness in {"stale", "expired", "outdated"}:
        return False
    evidence_date = _parse_iso_date(row["evidence_date"])
    cutoff = _parse_iso_date(source_cutoff)
    if evidence_date is None or cutoff is None:
        return False
    if evidence_date > cutoff:
        return False
    age_days = (cutoff - evidence_date).total_seconds() / 86400
    return age_days <= max(1, freshness_window_days)


def _has_discriminating_evidence(
    row: dict[str, Any],
    source_cutoff: str,
    freshness_window_days: int,
) -> bool:
    evidence_present = bool(row["evidence_refs"] or row["source_urls"])
    provenance_present = bool(
        row["evidence_source"]
        and row["evidence_type"] != "unknown"
        and row["attribution"] != "unknown"
    )
    dated_and_fresh = _evidence_is_fresh(row, source_cutoff, freshness_window_days)
    no_contradiction = not bool(row["contradictory_evidence"])
    required_dimensions_present = not bool(row["missing_required_fields"])
    return (
        evidence_present
        and provenance_present
        and dated_and_fresh
        and no_contradiction
        and required_dimensions_present
    )


def _confirmed_enabled_supported(row: dict[str, Any]) -> bool:
    entitled = row["entitlement"] in ENTITLEMENT_VALUES - {"no_license", "unknown"}
    policy_enabled = row["tenant_policy"] == "enabled"
    assigned = row["assignment"] in {"all_users", "specific_users_groups"}
    availability_supported = row["availability"] in {
        "generally_available",
        "frontier_preview",
    }
    billing_supported = row["billing"] not in {"unknown", "budget_limit"}
    knowledge_supported = row["knowledge_permissions"] not in {
        "unknown",
        "permission_blocked",
        "cross_tenant_external",
    }
    lifecycle_supported = row["lifecycle"] in {
        "available",
        "approved",
        "deployed_assigned",
    }
    return (
        entitled
        and policy_enabled
        and assigned
        and availability_supported
        and billing_supported
        and knowledge_supported
        and lifecycle_supported
    )


def classify(
    row: dict[str, Any],
    source_cutoff: str = "unknown",
    freshness_window_days: int = 90,
) -> str:
    explicit = row["outcome"]
    contradiction = bool(row["contradictory_evidence"])

    if contradiction:
        return "INSUFFICIENT_EVIDENCE"
    if not _has_discriminating_evidence(row, source_cutoff, freshness_window_days):
        return "INSUFFICIENT_EVIDENCE"
    if explicit == "CONFIRMED_ENABLED":
        if _confirmed_enabled_supported(row):
            return "CONFIRMED_ENABLED"
        return "INSUFFICIENT_EVIDENCE"
    if explicit != "unknown":
        return explicit
    if row["tenant_policy"] == "policy_conflict":
        return "POLICY_BLOCKED"
    if row["tenant_policy"] == "admin_action_required":
        return "ADMIN_ACTION_REQUIRED"
    if row["tenant_policy"] == "disabled":
        return "CONFIRMED_DISABLED"
    if row["knowledge_permissions"] == "permission_blocked":
        return "PERMISSION_BLOCKED"
    if row["billing"] in {"paygo_required", "spending_policy_required", "budget_limit"}:
        return "BILLING_REQUIRED"
    if row["availability"] in {"rollout_dependent", "region_restricted", "mobile_restricted"}:
        return "ROLLOUT_DEPENDENT"
    if row["lifecycle"] in {"removed", "soft_deleted", "blocked"}:
        return "CONFIRMED_DISABLED"
    if row["entitlement"] == "no_license":
        return "CONFIRMED_DISABLED"
    if row["entitlement"] in ENTITLEMENT_VALUES - {"no_license", "unknown"}:
        if row["tenant_policy"] == "enabled":
            if row["assignment"] in {"no_users", "not_assigned", "unknown"}:
                if row["assignment"] == "unknown":
                    return "INSUFFICIENT_EVIDENCE"
                return "LICENSE_PRESENT_ASSIGNMENT_MISSING"
            if row["availability"] == "generally_available" and row["lifecycle"] in {
                "available",
                "deployed_assigned",
            }:
                return "CONFIRMED_ENABLED"
            if row["availability"] == "unknown" or row["lifecycle"] == "unknown":
                return "INSUFFICIENT_EVIDENCE"

    return "INSUFFICIENT_EVIDENCE"


def _list_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows = payload.get("capabilities")
    if rows is None:
        rows = payload.get("matrix")
    if rows is None:
        rows = payload.get("evidence")
    if isinstance(rows, list):
        return [row for row in rows if isinstance(row, dict)]
    return []


def build_matrix(payload: dict[str, Any]) -> dict[str, Any]:
    _reject_sensitive_text(payload, "payload")
    objective = _text(payload.get("objective")) or "Audit M365 Copilot capacity enablement"
    tenant_scope = _text(payload.get("tenant_scope")) or "unknown"
    user_scope = _text(payload.get("user_scope")) or "unknown"
    source_cutoff = _text(payload.get("source_cutoff")) or "unknown"
    freshness_window_days = payload.get("freshness_window_days")
    if type(freshness_window_days) is not int or freshness_window_days <= 0:
        freshness_window_days = 90

    rows: list[dict[str, Any]] = []
    for index, raw in enumerate(_list_payload(payload), 1):
        row = _normalize_evidence_row(raw, index)
        row["outcome"] = classify(row, source_cutoff, freshness_window_days)
        rows.append(row)

    counts = {state: 0 for state in OUTCOME_STATES}
    for row in rows:
        counts[row["outcome"]] += 1

    contradictions: list[str] = []
    evidence_refs: list[str] = []
    source_urls: list[str] = []
    tenant_actions: list[str] = []
    test_plan: list[str] = []
    package_paths: list[str] = []
    for row in rows:
        evidence_refs.extend(row["evidence_refs"])
        source_urls.extend(row["source_urls"])
        contradictions.extend(row["contradictory_evidence"])
        tenant_actions.extend(row["required_tenant_action"])
        if row["next_verification"]:
            test_plan.append(row["next_verification"])
        if row["outcome"] == "INSUFFICIENT_EVIDENCE":
            package_paths.extend(_string_list(payload.get("package_paths")))

    evidence_refs = list(dict.fromkeys(evidence_refs))
    source_urls = list(dict.fromkeys(source_urls))
    contradictions = list(dict.fromkeys(contradictions))
    tenant_actions = list(dict.fromkeys(tenant_actions))
    test_plan = list(dict.fromkeys(test_plan))
    package_paths = list(dict.fromkeys(package_paths))

    if counts["INSUFFICIENT_EVIDENCE"] or counts["ROLLOUT_DEPENDENT"]:
        current_state = "insufficient-or-tenant-dependent"
    elif rows and counts["CONFIRMED_ENABLED"] == len(rows):
        current_state = "confirmed-capabilities-only"
    elif any(
        counts[state] > 0
        for state in (
            "CONFIRMED_DISABLED",
            "LICENSE_PRESENT_FEATURE_DISABLED",
            "LICENSE_PRESENT_ASSIGNMENT_MISSING",
            "ADMIN_ACTION_REQUIRED",
            "BILLING_REQUIRED",
            "POLICY_BLOCKED",
            "PERMISSION_BLOCKED",
        )
    ):
        current_state = "blocked-or-requires-action"
    else:
        current_state = "insufficient-evidence"

    handoff = {
        "target_agent_or_skill": _text(payload.get("target_agent_or_skill"))
        or "m365-copilot-agent-architect",
        "current_state": current_state,
        "confirmed_enablement": [
            row["capability"] for row in rows if row["outcome"] == "CONFIRMED_ENABLED"
        ],
        "tenant_action_required": tenant_actions,
        "evidence_refs": evidence_refs,
        "source_urls": source_urls,
        "accessed_at": _text(payload.get("accessed_at")) or "",
        "recommended_package_change": _text(payload.get("recommended_package_change")) or "",
        "package_paths": package_paths,
        "test_plan": test_plan,
        "confidence": (
            "high"
            if rows and all(row["confidence"] == 1.0 for row in rows)
            else ("mixed" if rows else "unknown")
        ),
        "contradictions": contradictions,
        "tenant_owner": _text(payload.get("tenant_owner")) or "",
        "external_feedback_needed": True,
        "approval_authority": False,
    }

    return {
        "schema": "m365.capacity-auditor.v1",
        "status": (
            "pass"
            if rows and all(row["outcome"] == "CONFIRMED_ENABLED" for row in rows)
            else "unknown"
        ),
        "objective": objective,
        "tenant_scope": tenant_scope,
        "user_scope": user_scope,
        "source_cutoff": source_cutoff,
        "summary": counts,
        "capability_matrix": rows,
        "contradictions": contradictions,
        "handoff": handoff,
        "authorization": {
            "live_mutation": False,
            "approval_authority": False,
            "deployment_authorized": False,
            "production_proof": False,
        },
    }


def load_payload(value: str | None) -> dict[str, Any]:
    if value:
        if value == "-":
            raw = sys.stdin.read()
        else:
            lower_value = value.lower()
            if any(marker in lower_value for marker in FORBIDDEN_PATHS):
                raise ValueError("Input path must remain outside the repository core")
            if any(pattern.search(value) for pattern in FORBIDDEN_PATH_PATTERNS):
                raise ValueError("Input path must remain outside the repository core")
            with open(value, "r", encoding="utf-8") as handle:
                raw = handle.read()
    else:
        raw = sys.stdin.read()
    if not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError("JSON input must be an object")
        return parsed
    except json.JSONDecodeError:
        try:
            reader = csv.DictReader(io.StringIO(raw))
            rows = [dict(row) for row in reader]
            return {"evidence": rows}
        except csv.Error as exc:
            raise ValueError(f"Input must be JSON or CSV: {exc}") from exc


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Normalize uploaded M365 Copilot capacity evidence offline"
    )
    parser.add_argument("input", nargs="?", help="JSON or CSV input file; omit to read stdin")
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of Markdown")
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        payload = load_payload(args.input)
        result = build_matrix(payload)
    except (ValueError, OSError, csv.Error) as exc:
        result = {
            "schema": "m365.capacity-auditor.v1",
            "status": "unknown",
            "error": str(exc),
            "capability_matrix": [],
            "handoff": {
                "target_agent_or_skill": "m365-copilot-agent-architect",
                "approval_authority": False,
                "external_feedback_needed": True,
            },
            "authorization": {
                "live_mutation": False,
                "approval_authority": False,
                "deployment_authorized": False,
                "production_proof": False,
            },
        }

    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0

    print("# M365 Copilot Capacity Audit")
    print()
    print(f"- Objective: {result.get('objective', 'unknown')}")
    print(f"- Tenant scope: {result.get('tenant_scope', 'unknown')}")
    print(f"- User scope: {result.get('user_scope', 'unknown')}")
    print(f"- Source cutoff: {result.get('source_cutoff', 'unknown')}")
    print(f"- Status: {result.get('status', 'unknown')}")
    if result.get("error"):
        print(f"- Error: {result['error']}")
    print()
    print("## Capability matrix")
    print()
    print(
        "| Capability | Scope | Outcome | Entitlement | Tenant policy | Assignment "
        "| Availability | Billing | Knowledge permissions | Lifecycle "
        "| Evidence date | Evidence type | Attribution | Evidence refs | Source URLs |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for row in result.get("capability_matrix", []):
        print(
            "| "
            + " | ".join(
                [
                    str(row.get("capability", "unknown")),
                    str(row.get("scope", "unknown")),
                    str(row.get("outcome", "INSUFFICIENT_EVIDENCE")),
                    str(row.get("entitlement", "unknown")),
                    str(row.get("tenant_policy", "unknown")),
                    str(row.get("assignment", "unknown")),
                    str(row.get("availability", "unknown")),
                    str(row.get("billing", "unknown")),
                    str(row.get("knowledge_permissions", "unknown")),
                    str(row.get("lifecycle", "unknown")),
                    str(row.get("evidence_date", "unknown")),
                    str(row.get("evidence_type", "unknown")),
                    str(row.get("attribution", "unknown")),
                    "<br>".join(str(ref) for ref in row.get("evidence_refs", [])) or "none",
                    "<br>".join(str(url) for url in row.get("source_urls", [])) or "none",
                ]
            )
            + " |"
        )
    print()
    print("## Agent Architect handoff")
    print()
    print("```json")
    print(json.dumps(result.get("handoff", {}), indent=2, sort_keys=True))
    print("```")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
