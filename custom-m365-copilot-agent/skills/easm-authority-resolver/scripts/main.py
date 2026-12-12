#!/usr/bin/env python3
"""Resolve EASM authority candidates with explicit scope and integrity guards."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

AUTHORITY_RANK = {
    "user_direction": 0,
    "controlling_state": 1,
    "system_of_record": 2,
    "official_documentation": 3,
    "primary_evidence": 4,
    "supporting_evidence": 5,
    "secondary": 6,
    "discovery": 7,
    "inference": 8,
    "assumption": 9,
}


def parse_boolean(value: object, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "y"}:
            return True
        if normalized in {"false", "0", "no", "n"}:
            return False
    return default


def parse_effective_time(value: object) -> float | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    except (TypeError, ValueError):
        return None


def source_id(item: dict[str, Any]) -> str:
    for key in ("source_id", "stable_id", "canonical_id", "record_id", "id"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def candidate_scope(item: dict[str, Any]) -> set[str]:
    def normalize(raw: object) -> set[str]:
        if isinstance(raw, str) and raw.strip():
            return {raw.strip().lower()}
        if isinstance(raw, list):
            return {
                str(value).strip().lower()
                for value in raw
                if isinstance(value, (str, int, float)) and str(value).strip()
            }
        return set()

    objective_values = normalize(item.get("objective_scope"))
    scope_alias_values = normalize(item.get("scope"))
    if objective_values and scope_alias_values and objective_values != scope_alias_values:
        return set()
    if objective_values:
        objective_values.update(scope_alias_values)
    elif scope_alias_values:
        objective_values.update(scope_alias_values)

    environment_values = normalize(item.get("environment"))
    if objective_values and environment_values:
        objective_values.intersection_update(environment_values)
    elif environment_values:
        objective_values.update(environment_values)
    return objective_values


def candidate_scope_matches(item: dict[str, Any], query_scope: str | None) -> bool:
    if not query_scope:
        return True

    def normalize(raw: object) -> set[str]:
        if isinstance(raw, str) and raw.strip():
            return {raw.strip().lower()}
        if isinstance(raw, list):
            return {
                str(value).strip().lower()
                for value in raw
                if isinstance(value, (str, int, float)) and str(value).strip()
            }
        return set()

    objective_values = normalize(item.get("objective_scope"))
    scope_alias_values = normalize(item.get("scope"))
    if objective_values and scope_alias_values and objective_values != scope_alias_values:
        return False
    if objective_values:
        objective_values.update(scope_alias_values)
    elif scope_alias_values:
        objective_values.update(scope_alias_values)

    environment_values = normalize(item.get("environment"))
    requested = query_scope.strip().lower()
    if objective_values and requested not in {"*", "all"}:
        if "*" not in objective_values and "all" not in objective_values:
            if requested not in objective_values:
                return False
    if environment_values and requested not in {"*", "all"}:
        if "*" not in environment_values and "all" not in environment_values:
            if requested not in environment_values:
                return False
    if not objective_values and not environment_values:
        return False
    return True


def is_superseded(item: dict[str, Any]) -> bool:
    if parse_boolean(item.get("superseded"), False):
        return True
    status = str(item.get("status", "")).strip().lower()
    return status in {"superseded", "obsolete", "replaced"}


def is_retrieval_integrity_eligible(item: dict[str, Any]) -> bool:
    integrity_found = False
    for key in ("integrity_status", "integrity", "verification_status"):
        if key in item:
            integrity_found = True
            value = str(item.get(key, "")).strip().lower()
            if value not in {
                "verified",
                "valid",
                "intact",
                "pass",
                "passed",
                "complete",
                "confirmed",
            }:
                return False
    if not integrity_found:
        return False
    approval_found = False
    for key in ("approval_status", "approval"):
        if key in item:
            approval_found = True
            value = str(item.get(key, "")).strip().lower()
            if value not in {
                "approved",
                "active",
                "granted",
                "valid",
                "complete",
                "confirmed",
            }:
                return False
    if not approval_found:
        return False
    retrieval_found = False
    for key in ("retrieval_complete", "complete", "retrievalComplete"):
        if key in item:
            retrieval_found = True
            if not parse_boolean(item.get(key), True):
                return False
    if not retrieval_found:
        return False
    provenance_found = False
    for key in ("provenance", "source_type", "source_role", "retrieval_source"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            provenance_found = True
            break
        if isinstance(value, dict) and value:
            provenance_found = True
            break
    if not provenance_found:
        return False
    return True


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(
            json.dumps(
                {
                    "status": "ERROR",
                    "error": "Usage: main.py CANDIDATES.json",
                }
            )
        )
        return 2

    source_path = Path(argv[1])
    payload = json.loads(source_path.read_text(encoding="utf-8"))
    query_scope: str | None = None
    query_effective_time: float | None = None
    malformed_query_effective_time = False
    conflicting_query_scope = False
    if isinstance(payload, list):
        candidates = payload
    elif isinstance(payload, dict):
        raw_candidates = payload.get("candidates")
        candidates = raw_candidates if isinstance(raw_candidates, list) else []
        objective_scope = payload.get("objective_scope")
        scope_alias = payload.get("scope")
        if (
            isinstance(objective_scope, str)
            and objective_scope.strip()
            and isinstance(scope_alias, str)
            and scope_alias.strip()
            and objective_scope.strip().lower() != scope_alias.strip().lower()
        ):
            conflicting_query_scope = True
        for key in ("objective_scope", "scope", "environment"):
            raw_scope = payload.get(key)
            if isinstance(raw_scope, str) and raw_scope.strip():
                query_scope = raw_scope.strip().lower()
                break
        raw_effective = payload.get("effective_time") or payload.get("as_of")
        if raw_effective is not None and not isinstance(raw_effective, str):
            malformed_query_effective_time = True
        elif isinstance(raw_effective, str) and raw_effective.strip():
            query_effective_time = parse_effective_time(raw_effective)
            if query_effective_time is None:
                malformed_query_effective_time = True
    else:
        candidates = []

    normalized = [item for item in candidates if isinstance(item, dict)]
    superseded = [item for item in normalized if is_superseded(item)]
    active: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for item in normalized:
        if malformed_query_effective_time:
            rejected.append(
                {
                    "source_id": source_id(item),
                    "reason": "malformed_query_effective_time",
                }
            )
            continue
        if conflicting_query_scope:
            rejected.append(
                {
                    "source_id": source_id(item),
                    "reason": "conflicting_query_scope",
                }
            )
            continue
        if is_superseded(item):
            rejected.append(
                {
                    "source_id": source_id(item),
                    "reason": "superseded",
                    "superseded_by": item.get("superseded_by"),
                }
            )
            continue
        if not parse_boolean(item.get("applicable"), True):
            rejected.append(
                {
                    "source_id": source_id(item),
                    "reason": "not_applicable",
                }
            )
            continue
        if not source_id(item):
            rejected.append(
                {
                    "source_id": "",
                    "reason": "missing_source_identity",
                }
            )
            continue
        authority_role = str(item.get("authority_role", "")).strip().lower()
        if authority_role not in AUTHORITY_RANK:
            rejected.append(
                {
                    "source_id": source_id(item),
                    "reason": "missing_or_unknown_authority_role",
                }
            )
            continue
        if not candidate_scope(item):
            rejected.append(
                {
                    "source_id": source_id(item),
                    "reason": "missing_objective_scope",
                }
            )
            continue
        if not is_retrieval_integrity_eligible(item):
            rejected.append(
                {
                    "source_id": source_id(item),
                    "reason": "retrieval_integrity_or_approval_blocked",
                }
            )
            continue

        scopes = candidate_scope(item)
        if query_scope and not candidate_scope_matches(item, query_scope):
            rejected.append(
                {
                    "source_id": source_id(item),
                    "reason": "scope_not_applicable",
                    "candidate_scope": sorted(scopes),
                }
            )
            continue

        effective = parse_effective_time(
            item.get("effective_time") or item.get("effectiveTime") or item.get("effective_at")
        )
        if effective is None:
            rejected.append(
                {
                    "source_id": source_id(item),
                    "reason": "missing_effective_time",
                }
            )
            continue
        if query_effective_time is not None:
            if effective is None or effective > query_effective_time:
                rejected.append(
                    {
                        "source_id": source_id(item),
                        "reason": "effective_time_not_applicable",
                    }
                )
                continue
        active.append(item)

    active.sort(
        key=lambda item: (
            AUTHORITY_RANK.get(str(item.get("authority_role", "")).strip().lower(), 99),
            -(
                parse_effective_time(
                    item.get("effective_time")
                    or item.get("effectiveTime")
                    or item.get("effective_at")
                )
                or 0.0
            ),
            source_id(item),
        )
    )

    top_rank = (
        AUTHORITY_RANK.get(str(active[0].get("authority_role", "")).strip().lower(), 99)
        if active
        else None
    )
    top_effective = 0.0
    if active:
        effective_values = [
            parse_effective_time(
                item.get("effective_time") or item.get("effectiveTime") or item.get("effective_at")
            )
            for item in active
            if AUTHORITY_RANK.get(
                str(item.get("authority_role", "")).strip().lower(),
                99,
            )
            == top_rank
        ]
        valid_effective = [value for value in effective_values if value is not None]
        top_effective = max(valid_effective) if valid_effective else 0.0

    top = [
        item
        for item in active
        if AUTHORITY_RANK.get(str(item.get("authority_role", "")).strip().lower(), 99) == top_rank
        and (
            top_effective == 0.0
            or parse_effective_time(
                item.get("effective_time") or item.get("effectiveTime") or item.get("effective_at")
            )
            == top_effective
        )
    ]
    top_ids = sorted({source_id(item) for item in top if source_id(item)})
    scopes = sorted(
        scope for scope in {scope for item in top for scope in candidate_scope(item)} if scope
    )
    if len(top) == 1:
        resolved = True
    elif len(top_ids) == 1:
        resolved = False
    else:
        resolved = False
    if query_scope and len(scopes) > 1:
        resolved = False

    unresolved_reason = None
    if malformed_query_effective_time:
        unresolved_reason = "MALFORMED QUERY EFFECTIVE TIME"
    elif conflicting_query_scope:
        unresolved_reason = "CONFLICTING QUERY SCOPE"
    elif not active:
        unresolved_reason = "NO_ACTIVE_CANDIDATE"
    elif not resolved:
        unresolved_reason = "UNRESOLVED CONTROLLING CONFLICT"

    result = {
        "status": "RESOLVED" if resolved else "UNRESOLVED",
        "controlling_source": top[0] if resolved else None,
        "candidates_considered": len(normalized),
        "active_candidates": len(active),
        "top_rank": top_rank,
        "top_source_ids": top_ids,
        "scopes_considered": scopes,
        "rejected_candidates": rejected,
        "malformed_query_effective_time": malformed_query_effective_time,
        "conflicting_query_scope": conflicting_query_scope,
        "superseded_candidates": [
            {
                "source_id": source_id(item),
                "superseded_by": item.get("superseded_by"),
            }
            for item in superseded
        ],
        "unresolved_conflict": unresolved_reason is not None,
        "unresolved_reason": unresolved_reason,
        "confidence": 100 if resolved else 0,
        "required_follow_up": (
            []
            if resolved
            else [
                "Confirm applicable objective scope.",
                "Supply effective time and retrieval-complete evidence.",
                "Resolve the controlling-source conflict or authoritative decision.",
            ]
        ),
        "note": "Automated authority ranking is advisory; scope and conflict sufficiency require review.",
    }
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
