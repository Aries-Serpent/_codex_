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
from datetime import datetime, timedelta, timezone
from pathlib import Path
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

MAX_FRESHNESS_WINDOW_DAYS = 90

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
    re.compile(
        r"\b(?:access[_ -]?token|refresh[_ -]?token|auth[_ -]?token|session[_ -]?token|"
        r"private[_ -]?key)\b.{0,24}\s*[:=]\s*[A-Za-z0-9._~+/=-]{12,}",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:client[_ -]?secret|secret|password|passwd|license[_ -]?key)\b"
        r"\s*[:=]\s*[A-Za-z0-9._~+/=-]{8,}",
        re.IGNORECASE,
    ),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
)

PII_PATTERNS = (
    re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE),
    re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b"),
    re.compile(
        r"(?<!\d)(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}" r"(?:25[0-5]|2[0-4]\d|1?\d?\d)(?!\d)"
    ),
    re.compile(r"(?!000|666|9\d{2})\d{3}-\d{2}-\d{4}"),
    re.compile(r"(?<!\d)\+[1-9]\d{1,2}(?:[ .-]?\(?\d{1,4}\)?){2,4}(?!\d)"),
    re.compile(
        r"\b[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-" r"[89ab][0-9a-f]{3}-[0-9a-f]{12}\b",
        re.IGNORECASE,
    ),
)

FORBIDDEN_PATHS = (
    "/.git/",
    "/.github/",
    "/.codex/",
    "/.vscode/",
)

CORE_REPOSITORY_MARKERS = (
    "/.git/",
    "/.github/",
    "/.codex/",
    "/.vscode/",
    "/src/",
    "/scripts/",
    "/tests/",
    "/docs/",
    "/configs/",
    "/conf/",
)

CORE_REPOSITORY_PREFIXES = (
    "src/",
    "scripts/",
    "tests/",
    "docs/",
    "configs/",
    "conf/",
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
    if type(value) in (int, float):
        if math.isfinite(value) and 0 <= value <= 1:
            return float(value)
    if isinstance(value, str):
        try:
            parsed = float(value.strip())
            if math.isfinite(parsed) and 0 <= parsed <= 1:
                return parsed
        except ValueError:
            return "unknown"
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


def _contains_core_repository_path(value: str) -> bool:
    if not isinstance(value, str):
        return False
    lower = value.lower().strip()
    if not lower:
        return False
    if ".." in lower:
        return True

    in_m365_scope = "custom-m365-copilot-agent/" in lower
    if in_m365_scope:
        for marker in ("/.git/", "/.github/", "/.codex/", "/.vscode/"):
            if marker in lower:
                return True
        return False

    for marker in CORE_REPOSITORY_MARKERS:
        if marker in lower:
            return True
    for prefix in CORE_REPOSITORY_PREFIXES:
        if lower.startswith(prefix):
            return True
    if lower.startswith(("./", "../")):
        return True
    if re.search(r"^aries-serpent[/\\]_codex_", lower):
        return True
    if re.search(r"/(?:home|workspace|workspaces)/[^/\s]+/[^/\s]+/", lower):
        return True
    if lower in {
        "pyproject.toml",
        "setup.cfg",
        "setup.py",
        "package.json",
        "pnpm-lock.yaml",
        "package-lock.json",
    }:
        return True
    return False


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
    if _contains_core_repository_path(value):
        raise ValueError(f"{location} contains a forbidden repository or core path")
    for pattern in PRIVATE_URL_PATTERNS:
        if pattern.search(value):
            raise ValueError(f"{location} contains a private or credential-bearing URL")
    for pattern in SECRET_PATTERNS:
        if pattern.search(value):
            raise ValueError(f"{location} contains secret-shaped content")
    for pattern in PII_PATTERNS:
        if pattern.search(value):
            raise ValueError(f"{location} contains private identity-shaped content")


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
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _normalize_evidence_row(
    item: dict[str, Any],
    index: int,
    tenant_scope: str = "",
    user_scope: str = "",
    source_cutoff: str = "",
    next_verification: str = "",
    confidence: Any = None,
) -> dict[str, Any]:
    entitlement = _normalized(item.get("entitlement") or item.get("license_entitlement"))
    tenant_policy = _normalized(item.get("tenant_policy") or item.get("policy"))
    assignment = _normalized(item.get("assignment") or item.get("user_assignment"))
    availability = _normalized(item.get("availability") or item.get("availability_status"))
    billing = _normalized(item.get("billing") or item.get("billing_status"))
    knowledge_permissions = _normalized(item.get("knowledge_permissions") or item.get("knowledge"))
    lifecycle = _normalized(item.get("lifecycle") or item.get("agent_lifecycle"))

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

    evidence_refs = _string_list(
        item.get("evidence_refs") or item.get("evidence_references") or item.get("evidence")
    )
    raw_source_urls = _string_list(
        item.get("source_urls") or item.get("source_url") or item.get("official_source_urls")
    )
    evidence_source = _text(item.get("evidence_source")) or ""
    if re.match(r"https?://", evidence_source, re.IGNORECASE):
        raw_source_urls = list(dict.fromkeys([*raw_source_urls, evidence_source]))
    source_urls, rejected_source_urls = _official_source_urls(raw_source_urls)
    contradictory = _string_list(item.get("contradictory_evidence") or item.get("contradictions"))
    for rejected_url in rejected_source_urls:
        contradictory.append(f"Unverified or unsupported source URL: {rejected_url}")
    contradictory = list(dict.fromkeys(contradictory))

    attribution = _normalized(item.get("attribution") or item.get("source_attribution"))
    if attribution not in {"supplied", "observed", "documented", "unknown"}:
        attribution = "unknown"

    tenant_scope = _text(item.get("tenant_scope")) or tenant_scope
    user_scope = _text(item.get("user_scope")) or user_scope
    evidence_date = _text(
        item.get("evidence_date") or item.get("evidence_as_of") or item.get("as_of")
    )
    evidence_type = _text(item.get("evidence_type") or item.get("type")) or "unknown"
    freshness = _text(item.get("freshness") or item.get("freshness_status")) or "unknown"
    row_source_cutoff = _text(
        item.get("source_cutoff")
        or item.get("evidence_cutoff")
        or item.get("cutoff_date")
        or item.get("cutoff")
        or source_cutoff
    )
    explicit_row_cutoff = _text(
        item.get("source_cutoff")
        or item.get("evidence_cutoff")
        or item.get("cutoff_date")
        or item.get("cutoff")
    )
    payload_cutoff = _parse_iso_date(source_cutoff)
    row_cutoff = _parse_iso_date(explicit_row_cutoff)
    if (
        explicit_row_cutoff
        and explicit_row_cutoff != "unknown"
        and payload_cutoff is not None
        and row_cutoff is not None
        and payload_cutoff != row_cutoff
    ):
        contradictory.append(
            f"Conflicting source cutoffs: payload={source_cutoff}; " f"row={explicit_row_cutoff}"
        )
        contradictory = list(dict.fromkeys(contradictory))
    explicit_row_cutoff = _text(
        item.get("source_cutoff")
        or item.get("evidence_cutoff")
        or item.get("cutoff_date")
        or item.get("cutoff")
    )
    payload_cutoff = _parse_iso_date(source_cutoff)
    row_cutoff = _parse_iso_date(explicit_row_cutoff)
    if (
        explicit_row_cutoff
        and explicit_row_cutoff != "unknown"
        and payload_cutoff is not None
        and row_cutoff is not None
        and payload_cutoff != row_cutoff
    ):
        contradictory.append(
            f"Conflicting source cutoffs: payload={source_cutoff}; " f"row={explicit_row_cutoff}"
        )
        contradictory = list(dict.fromkeys(contradictory))
    next_verification = (
        _text(
            item.get("next_verification")
            or item.get("next_verification_test")
            or item.get("next_test")
        )
        or next_verification
    )

    confidence_value = item.get("confidence")
    if confidence_value is None:
        confidence_value = confidence

    missing_required_fields: list[str] = []
    for field_name, value in (
        ("capability", _text(item.get("capability") or item.get("name"))),
        ("scope", _text(item.get("scope"))),
        ("tenant_scope", tenant_scope),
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
        ("next_verification", next_verification),
    ):
        if not value or value == "unknown":
            missing_required_fields.append(field_name)

    return {
        "id": _text(item.get("id")) or f"CAP-{index:03d}",
        "capability": _text(item.get("capability") or item.get("name")) or "unknown",
        "scope": _text(item.get("scope")) or "unknown",
        "evidence_source": evidence_source,
        "tenant_scope": tenant_scope,
        "user_scope": user_scope,
        "source_cutoff": row_source_cutoff,
        "entitlement": entitlement,
        "tenant_policy": tenant_policy,
        "assignment": assignment,
        "availability": availability,
        "billing": billing,
        "knowledge_permissions": knowledge_permissions,
        "lifecycle": lifecycle,
        "outcome": explicit_outcome,
        "confidence": _confidence(confidence_value),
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
        "next_verification": next_verification,
    }


def _evidence_is_fresh(
    row: dict[str, Any],
    source_cutoff: str,
    freshness_window_days: int,
    accessed_at: str = "",
) -> bool:
    freshness = _normalized(row["freshness"])
    if freshness not in {"fresh", "current", "valid"}:
        return False
    evidence_date = _parse_iso_date(row["evidence_date"])
    cutoffs: list[datetime] = []
    payload_cutoff_text = _text(source_cutoff)
    if payload_cutoff_text and payload_cutoff_text != "unknown":
        payload_cutoff = _parse_iso_date(payload_cutoff_text)
        if payload_cutoff is None:
            return False
        cutoffs.append(payload_cutoff)
    row_cutoff_text = _text(row.get("source_cutoff"))
    if row_cutoff_text and row_cutoff_text != "unknown":
        row_cutoff = _parse_iso_date(row_cutoff_text)
        if row_cutoff is None:
            return False
        cutoffs.append(row_cutoff)
    if evidence_date is None or not cutoffs:
        return False
    cutoff = min(cutoffs)
    if payload_cutoff_text and payload_cutoff_text != "unknown" and row_cutoff_text:
        payload_cutoff = _parse_iso_date(payload_cutoff_text)
        row_cutoff = _parse_iso_date(row_cutoff_text)
        if payload_cutoff is not None and row_cutoff is not None and payload_cutoff != row_cutoff:
            return False
    now = datetime.now(timezone.utc)
    latest_allowed = now
    if accessed_at:
        accessed = _parse_iso_date(accessed_at)
        if accessed is None:
            return False
        if accessed > now or now - accessed > timedelta(hours=24):
            return False
        latest_allowed = accessed
    if evidence_date > cutoff or cutoff > latest_allowed:
        return False
    if evidence_date > now or cutoff > now:
        return False
    window_days = max(1, min(MAX_FRESHNESS_WINDOW_DAYS, freshness_window_days))
    cutoff_age_days = (cutoff - evidence_date).total_seconds() / 86400
    access_age_days = (latest_allowed - evidence_date).total_seconds() / 86400
    return cutoff_age_days <= window_days and access_age_days <= window_days


def _has_discriminating_evidence(
    row: dict[str, Any],
    source_cutoff: str,
    freshness_window_days: int,
    accessed_at: str = "",
) -> bool:
    evidence_present = bool(row["evidence_refs"] or row["source_urls"])
    provenance_present = bool(
        row["evidence_source"]
        and row["evidence_type"] != "unknown"
        and row["attribution"] != "unknown"
    )
    dated_and_fresh = _evidence_is_fresh(
        row,
        source_cutoff,
        freshness_window_days,
        accessed_at,
    )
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
    entitled = row["entitlement"] in {
        "per_user_license",
        "copilot_chat_basic",
        "copilot_chat_premium",
        "copilot_studio",
        "payg",
    }
    policy_enabled = row["tenant_policy"] == "enabled"
    assigned = row["assignment"] in {"all_users", "specific_users_groups"}
    availability_supported = row["availability"] in {
        "generally_available",
        "frontier_preview",
    }
    billing_supported = row["billing"] in {"included", "not_applicable"}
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
    confidence_supported = isinstance(row["confidence"], float) and 0 < row["confidence"] <= 1
    return (
        entitled
        and policy_enabled
        and assigned
        and availability_supported
        and billing_supported
        and knowledge_supported
        and lifecycle_supported
        and confidence_supported
    )


def _explicit_outcome_supported(row: dict[str, Any]) -> bool:
    explicit = row["outcome"]
    if explicit == "CONFIRMED_ENABLED":
        return _confirmed_enabled_supported(row)
    if explicit == "CONFIRMED_DISABLED":
        return (
            row["entitlement"] == "no_license"
            or row["tenant_policy"] == "disabled"
            or row["availability"] == "unsupported"
            or row["lifecycle"] in {"blocked", "removed", "soft_deleted"}
        )
    if explicit == "LICENSE_PRESENT_FEATURE_DISABLED":
        return row["entitlement"] not in {"no_license", "unknown"} and row["tenant_policy"] in {
            "disabled",
            "partially_enabled",
            "admin_action_required",
            "policy_conflict",
        }
    if explicit == "LICENSE_PRESENT_ASSIGNMENT_MISSING":
        return (
            row["entitlement"] not in {"no_license", "unknown"}
            and row["assignment"] in {"no_users", "not_assigned", "unknown"}
            and row["assignment"] != "unknown"
        )
    if explicit == "ADMIN_ACTION_REQUIRED":
        return (
            row["tenant_policy"] == "admin_action_required"
            or row["lifecycle"] == "requested"
            or row["billing"] in {"paygo_required", "spending_policy_required"}
        )
    if explicit == "BILLING_REQUIRED":
        return row["billing"] in {
            "paygo_required",
            "spending_policy_required",
            "budget_limit",
        }
    if explicit == "POLICY_BLOCKED":
        return (
            row["tenant_policy"] in {"disabled", "partially_enabled", "policy_conflict"}
            or row["knowledge_permissions"] == "permission_blocked"
        )
    if explicit == "ROLLOUT_DEPENDENT":
        return (
            row["availability"]
            in {
                "rollout_dependent",
                "region_restricted",
                "mobile_restricted",
                "frontier_preview",
            }
            or row["availability"] == "unknown"
        )
    if explicit == "PERMISSION_BLOCKED":
        return row["knowledge_permissions"] == "permission_blocked"
    if explicit in {"NOT_APPLICABLE", "INSUFFICIENT_EVIDENCE"}:
        return True
    return False


def classify(
    row: dict[str, Any],
    source_cutoff: str = "unknown",
    freshness_window_days: int = 90,
    accessed_at: str = "",
) -> str:
    explicit = row["outcome"]
    contradiction = bool(row["contradictory_evidence"])

    if contradiction:
        return "INSUFFICIENT_EVIDENCE"
    if not _has_discriminating_evidence(
        row,
        source_cutoff,
        freshness_window_days,
        accessed_at,
    ):
        return "INSUFFICIENT_EVIDENCE"
    if explicit == "CONFIRMED_ENABLED":
        if _confirmed_enabled_supported(row):
            return "CONFIRMED_ENABLED"
        return "INSUFFICIENT_EVIDENCE"
    if explicit != "unknown":
        if _explicit_outcome_supported(row):
            return explicit
        return "INSUFFICIENT_EVIDENCE"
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
    if row["entitlement"] in {
        "per_user_license",
        "copilot_chat_basic",
        "copilot_chat_premium",
        "copilot_studio",
        "payg",
    }:
        if row["tenant_policy"] == "enabled":
            if row["assignment"] in {"no_users", "not_assigned", "unknown"}:
                if row["assignment"] == "unknown":
                    return "INSUFFICIENT_EVIDENCE"
                return "LICENSE_PRESENT_ASSIGNMENT_MISSING"
            if _confirmed_enabled_supported(row):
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
    tenant_scope = _text(payload.get("tenant_scope") or payload.get("tenant")) or "unknown"
    user_scope = _text(payload.get("user_scope") or payload.get("scope")) or "unknown"
    accessed_at = _text(payload.get("accessed_at")) or ""
    source_cutoff = (
        _text(
            payload.get("source_cutoff")
            or payload.get("evidence_cutoff")
            or payload.get("cutoff_date")
            or payload.get("cutoff")
        )
        or "unknown"
    )
    freshness_window_days = payload.get("freshness_window_days")
    if type(freshness_window_days) is not int or freshness_window_days <= 0:
        freshness_window_days = 90
    else:
        freshness_window_days = min(
            MAX_FRESHNESS_WINDOW_DAYS,
            freshness_window_days,
        )
    default_next_verification = _text(
        payload.get("next_verification")
        or payload.get("next_verification_test")
        or payload.get("next_test")
    )
    default_confidence = payload.get("confidence")

    rows: list[dict[str, Any]] = []
    for index, raw in enumerate(_list_payload(payload), 1):
        row = _normalize_evidence_row(
            raw,
            index,
            tenant_scope=tenant_scope,
            user_scope=user_scope,
            source_cutoff=source_cutoff,
            next_verification=default_next_verification,
            confidence=default_confidence,
        )
        if tenant_scope != "unknown" and row["tenant_scope"] not in {"", "unknown"}:
            if row["tenant_scope"] != tenant_scope:
                row["contradictory_evidence"].append(
                    f"Mixed tenant scope: payload={tenant_scope}; " f"row={row['tenant_scope']}"
                )
        if user_scope != "unknown" and row["user_scope"] not in {"", "unknown"}:
            if row["user_scope"] != user_scope:
                row["contradictory_evidence"].append(
                    f"Mixed user scope: payload={user_scope}; " f"row={row['user_scope']}"
                )
        row["contradictory_evidence"] = list(dict.fromkeys(row["contradictory_evidence"]))
        row["outcome"] = classify(
            row,
            source_cutoff,
            freshness_window_days,
            accessed_at,
        )
        rows.append(row)

    tenant_scopes = {
        row["tenant_scope"] for row in rows if row["tenant_scope"] not in {"", "unknown"}
    }
    if len(tenant_scopes) > 1:
        message = f"Mixed tenant scopes: {sorted(tenant_scopes)}"
        for row in rows:
            row["contradictory_evidence"].append(message)
            row["contradictory_evidence"] = list(dict.fromkeys(row["contradictory_evidence"]))
            row["outcome"] = classify(
                row,
                source_cutoff,
                freshness_window_days,
                accessed_at,
            )

    user_scopes = {row["user_scope"] for row in rows if row["user_scope"] not in {"", "unknown"}}
    if len(user_scopes) > 1:
        message = f"Mixed user scopes: {sorted(user_scopes)}"
        for row in rows:
            row["contradictory_evidence"].append(message)
            row["contradictory_evidence"] = list(dict.fromkeys(row["contradictory_evidence"]))
            row["outcome"] = classify(
                row,
                source_cutoff,
                freshness_window_days,
                accessed_at,
            )

    counts = {state: 0 for state in OUTCOME_STATES}
    for row in rows:
        counts[row["outcome"]] += 1

    contradictions: list[str] = []
    evidence_refs: list[str] = []
    source_urls: list[str] = []
    tenant_actions: list[str] = []
    test_plan: list[str] = []
    package_paths: list[str] = []
    missing_evidence: list[str] = []
    for row in rows:
        evidence_refs.extend(row["evidence_refs"])
        source_urls.extend(row["source_urls"])
        contradictions.extend(row["contradictory_evidence"])
        tenant_actions.extend(row["required_tenant_action"])
        missing_evidence.extend(row["missing_required_fields"])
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
    missing_evidence = list(dict.fromkeys(missing_evidence))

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
        "objective": objective,
        "tenant_scope": tenant_scope,
        "user_scope": user_scope,
        "evidence_cutoff": source_cutoff,
        "current_state": current_state,
        "confirmed_enablement": [
            row["capability"] for row in rows if row["outcome"] == "CONFIRMED_ENABLED"
        ],
        "confirmed_disabled": [
            row["capability"]
            for row in rows
            if row["outcome"]
            in {
                "CONFIRMED_DISABLED",
                "LICENSE_PRESENT_FEATURE_DISABLED",
                "LICENSE_PRESENT_ASSIGNMENT_MISSING",
            }
        ],
        "insufficient_evidence": [
            row["capability"] for row in rows if row["outcome"] == "INSUFFICIENT_EVIDENCE"
        ],
        "missing_evidence": missing_evidence,
        "tenant_action_required": tenant_actions,
        "evidence_refs": evidence_refs,
        "source_urls": source_urls,
        "next_verification_tests": test_plan,
        "accessed_at": _text(payload.get("accessed_at")) or "",
        "recommended_package_change": _text(payload.get("recommended_package_change")) or "",
        "package_paths": package_paths,
        "package_actions": package_paths,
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
        "live_mutation": False,
        "deployment_authorized": False,
        "production_proof": False,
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
        "missing_evidence": missing_evidence,
        "next_verification_tests": test_plan,
        "source_references": {
            "evidence_refs": evidence_refs,
            "source_urls": source_urls,
        },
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
            if _contains_core_repository_path(value):
                raise ValueError("Input path must remain outside the repository core")
            input_path = Path(value)
            raw = input_path.read_text(encoding="utf-8")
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
            shared_fields = (
                "objective",
                "tenant_scope",
                "user_scope",
                "source_cutoff",
                "evidence_cutoff",
                "cutoff_date",
                "freshness_window_days",
                "accessed_at",
                "target_agent_or_skill",
                "recommended_package_change",
                "tenant_owner",
                "confidence",
                "next_verification",
                "next_verification_test",
                "next_test",
            )
            payload: dict[str, Any] = {}
            cleaned_rows: list[dict[str, Any]] = []
            for row in rows:
                cleaned = dict(row)
                for field_name in shared_fields:
                    value_text = _text(cleaned.get(field_name))
                    if value_text:
                        if field_name == "freshness_window_days":
                            try:
                                payload[field_name] = int(value_text)
                            except ValueError:
                                payload[field_name] = 90
                        else:
                            payload.setdefault(field_name, value_text)
                    cleaned.pop(field_name, None)
                cleaned_rows.append(cleaned)
            payload["evidence"] = cleaned_rows
            return payload
        except csv.Error as exc:
            raise ValueError(f"Input must be JSON or CSV: {exc}") from exc


def _safe_output_text(value: Any, max_chars: int = 160) -> str:
    """Redact private values before a JSON or Markdown stdout sink."""
    text = _text(value)
    if not text:
        return "[REDACTED]"
    for pattern in PII_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    for pattern in SECRET_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    for forbidden in (".github/", ".codex/", "/.git/", "/.vscode/"):
        text = re.sub(re.escape(forbidden), "[REDACTED_PATH]", text, flags=re.IGNORECASE)
    text = re.sub(r"\bhttps?://[^\s<|]+", "[REDACTED_URL]", text, flags=re.IGNORECASE)
    return text[:max_chars]


def _safe_output_date(value: Any) -> str:
    text = _text(value)
    return text if _parse_iso_date(text) is not None else "unknown"


def _safe_output_result(result: dict[str, Any]) -> dict[str, Any]:
    """Build an allowlisted stdout payload without raw free-text evidence."""
    summary = result.get("summary")
    if not isinstance(summary, dict):
        summary = {}
    safe_summary = {state: int(summary.get(state, 0)) for state in sorted(OUTCOME_STATES)}

    allowed_enums = {
        "entitlement": ENTITLEMENT_VALUES,
        "tenant_policy": POLICY_VALUES,
        "assignment": ASSIGNMENT_VALUES,
        "availability": AVAILABILITY_VALUES,
        "billing": BILLING_VALUES,
        "knowledge_permissions": KNOWLEDGE_VALUES,
        "lifecycle": LIFECYCLE_VALUES,
    }
    safe_rows: list[dict[str, Any]] = []
    for row in result.get("capability_matrix", []):
        if not isinstance(row, dict):
            continue
        safe_row = {
            "id": _safe_output_text(row.get("id"), 80),
            "capability": _safe_output_text(
                row.get("capability") or row.get("name"),
                80,
            ),
            "scope": _safe_output_text(row.get("scope"), 80),
            "outcome": (
                row.get("outcome")
                if row.get("outcome") in OUTCOME_STATES
                else "INSUFFICIENT_EVIDENCE"
            ),
            "entitlement": (
                row.get("entitlement")
                if row.get("entitlement") in allowed_enums["entitlement"]
                else "unknown"
            ),
            "tenant_policy": (
                row.get("tenant_policy")
                if row.get("tenant_policy") in allowed_enums["tenant_policy"]
                else "unknown"
            ),
            "assignment": (
                row.get("assignment")
                if row.get("assignment") in allowed_enums["assignment"]
                else "unknown"
            ),
            "availability": (
                row.get("availability")
                if row.get("availability") in allowed_enums["availability"]
                else "unknown"
            ),
            "billing": (
                row.get("billing") if row.get("billing") in allowed_enums["billing"] else "unknown"
            ),
            "knowledge_permissions": (
                row.get("knowledge_permissions")
                if row.get("knowledge_permissions") in allowed_enums["knowledge_permissions"]
                else "unknown"
            ),
            "lifecycle": (
                row.get("lifecycle")
                if row.get("lifecycle") in allowed_enums["lifecycle"]
                else "unknown"
            ),
            "evidence_date": _safe_output_date(row.get("evidence_date")),
            "evidence_type": _safe_output_text(row.get("evidence_type"), 80),
            "attribution": _safe_output_text(row.get("attribution"), 40),
            "freshness": _safe_output_text(row.get("freshness"), 40),
            "evidence_ref_count": (
                len(row.get("evidence_refs", []))
                if isinstance(row.get("evidence_refs"), list)
                else 0
            ),
            "source_url_count": (
                len(row.get("source_urls", [])) if isinstance(row.get("source_urls"), list) else 0
            ),
            "contradiction_count": (
                len(row.get("contradictory_evidence", []))
                if isinstance(row.get("contradictory_evidence"), list)
                else 0
            ),
            "missing_required_field_count": (
                len(row.get("missing_required_fields", []))
                if isinstance(row.get("missing_required_fields"), list)
                else 0
            ),
        }
        safe_rows.append(safe_row)

    handoff = result.get("handoff")
    if not isinstance(handoff, dict):
        handoff = {}
    target = _text(handoff.get("target_agent_or_skill"))
    if target not in {
        "m365-copilot-agent-architect",
        "m365-copilot-capacity-auditor",
        "rubber-duck-adversarial",
    }:
        target = "m365-copilot-agent-architect"
    current_state = _text(handoff.get("current_state"))
    if current_state not in {
        "insufficient-or-tenant-dependent",
        "confirmed-capabilities-only",
        "blocked-or-requires-action",
        "insufficient-evidence",
    }:
        current_state = "insufficient-evidence"
    confidence = _text(handoff.get("confidence"))
    if confidence not in {"high", "mixed", "unknown"}:
        confidence = "unknown"

    return {
        "schema": "m365.capacity-auditor.v1",
        "status": "pass" if result.get("status") == "pass" else "unknown",
        "objective": "[REDACTED_FREE_TEXT]",
        "tenant_scope": "[REDACTED]",
        "user_scope": "[REDACTED]",
        "source_cutoff": _safe_output_date(result.get("source_cutoff")),
        "summary": safe_summary,
        "capability_matrix": safe_rows,
        "missing_evidence": [
            _safe_output_text(item, 80)
            for item in result.get("missing_evidence", [])
            if isinstance(item, str)
        ],
        "next_verification_tests": [
            "[REDACTED_NEXT_VERIFICATION]" for _ in result.get("next_verification_tests", [])
        ],
        "source_references": {
            "evidence_ref_count": (
                len(result.get("source_references", {}).get("evidence_refs", []))
                if isinstance(result.get("source_references", {}), dict)
                else 0
            ),
            "source_url_count": len(
                _official_source_urls(
                    result.get("source_references", {}).get("source_urls", [])
                    if isinstance(result.get("source_references", {}), dict)
                    else []
                )[0]
            ),
        },
        "handoff": {
            "target_agent_or_skill": target,
            "objective": "[REDACTED_FREE_TEXT]",
            "tenant_scope": "[REDACTED]",
            "user_scope": "[REDACTED]",
            "evidence_cutoff": _safe_output_date(handoff.get("evidence_cutoff")),
            "current_state": current_state,
            "confirmed_enablement_count": len(handoff.get("confirmed_enablement", [])),
            "confirmed_disabled_count": len(handoff.get("confirmed_disabled", [])),
            "insufficient_evidence_count": len(handoff.get("insufficient_evidence", [])),
            "missing_evidence_count": len(handoff.get("missing_evidence", [])),
            "tenant_action_count": len(handoff.get("tenant_action_required", [])),
            "evidence_ref_count": len(handoff.get("evidence_refs", [])),
            "source_url_count": len(handoff.get("source_urls", [])),
            "next_verification_test_count": len(handoff.get("next_verification_tests", [])),
            "package_action_count": len(handoff.get("package_actions", [])),
            "contradiction_count": len(handoff.get("contradictions", [])),
            "confidence": confidence,
            "external_feedback_needed": True,
            "approval_authority": False,
            "live_mutation": False,
            "deployment_authorized": False,
            "production_proof": False,
        },
        "authorization": {
            "live_mutation": False,
            "approval_authority": False,
            "deployment_authorized": False,
            "production_proof": False,
        },
        "error": _safe_output_text(result.get("error"), 160) if result.get("error") else None,
    }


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

    safe_result = _safe_output_result(result)
    if args.json:
        print(json.dumps(safe_result, indent=2, sort_keys=True))
        return 0

    print("# M365 Copilot Capacity Audit")
    print()
    print(f"- Objective: {safe_result.get('objective', 'unknown')}")
    print(f"- Tenant scope: {safe_result.get('tenant_scope', 'unknown')}")
    print(f"- User scope: {safe_result.get('user_scope', 'unknown')}")
    print(f"- Source cutoff: {safe_result.get('source_cutoff', 'unknown')}")
    print(f"- Status: {safe_result.get('status', 'unknown')}")
    if safe_result.get("error"):
        print(f"- Error: {safe_result['error']}")
    print()
    print("## Capability matrix")
    print()
    print(
        "| ID | Capability | Scope | Outcome | Entitlement | Tenant policy | Assignment "
        "| Availability | Billing | Knowledge permissions | Lifecycle "
        "| Evidence source | Evidence date | Evidence type | Attribution | Freshness "
        "| Evidence refs | Source URLs | Contradictions | Next verification |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for row in safe_result.get("capability_matrix", []):
        print(
            "| "
            + " | ".join(
                [
                    str(row.get("id", "unknown")),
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
                    str(row.get("evidence_source", "unknown")),
                    str(row.get("evidence_date", "unknown")),
                    str(row.get("evidence_type", "unknown")),
                    str(row.get("attribution", "unknown")),
                    str(row.get("freshness", "unknown")),
                    str(row.get("evidence_ref_count", 0)),
                    str(row.get("source_url_count", 0)),
                    str(row.get("contradiction_count", 0)),
                    "[REDACTED_NEXT_VERIFICATION]",
                ]
            )
            + " |"
        )
    print()
    print("## Missing evidence")
    print()
    missing = safe_result.get("missing_evidence", [])
    if missing:
        for item in missing:
            print(f"- {item}")
    else:
        print("- none")
    print()
    print("## Next verification tests")
    print()
    next_tests = safe_result.get("next_verification_tests", [])
    if next_tests:
        for item in next_tests:
            print(f"- {item}")
    else:
        print("- none")
    print()
    print("## Agent Architect handoff")
    print()
    print("```json")
    print(json.dumps(safe_result.get("handoff", {}), indent=2, sort_keys=True))
    print("```")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
