#!/usr/bin/env python3
"""Compile a deterministic, objective-scoped EASM context packet."""

from __future__ import annotations

import hashlib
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


def is_superseded(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    status = str(value.get("status", "")).strip().lower()
    if status in {"superseded", "obsolete", "replaced"}:
        return True
    return bool(value.get("superseded", False))


def stable_id(record: dict[str, Any]) -> str:
    return str(
        record.get("canonical_id")
        or record.get("source_id")
        or record.get("stable_id")
        or record.get("record_id")
        or record.get("id")
        or record.get("name")
        or "[unidentified]"
    )


def parse_time(value: object) -> float | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    except (TypeError, ValueError):
        return None


def collect_records(value: object) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []

    def visit(item: object) -> None:
        if isinstance(item, dict):
            if any(
                field in item
                for field in (
                    "canonical_id",
                    "source_id",
                    "stable_id",
                    "record_id",
                    "name",
                    "id",
                    "status",
                )
            ):
                records.append(item)
            for key, child in item.items():
                if key in {
                    "copilot_startup_protocol",
                    "response_contract",
                    "source_authority_policy",
                    "validation_summary",
                }:
                    continue
                visit(child)
        elif isinstance(item, list):
            for child in item:
                visit(child)

    visit(value)
    return records


def is_scope_applicable(
    record: dict[str, Any],
    requested_scope: str,
) -> bool:
    record_scope = (
        record.get("objective_scope") or record.get("scope") or record.get("environment") or ""
    )
    if isinstance(record_scope, list):
        normalized = {str(value).strip().lower() for value in record_scope if str(value).strip()}
        if not normalized:
            return False
        if requested_scope in {"", "unspecified"}:
            return "*" in normalized or "all" in normalized
        if requested_scope in {"all", "*"}:
            return True
        return "*" in normalized or "all" in normalized or requested_scope in normalized
    if isinstance(record_scope, str):
        normalized = record_scope.strip().lower()
        if not normalized:
            return False
        if requested_scope in {"", "unspecified"}:
            return normalized in {"*", "all"}
        if requested_scope in {"all", "*"}:
            return True
        return normalized in {"*", "all"} or requested_scope == normalized
    return False


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "Usage: main.py INPUT.json OUTPUT.json",
                }
            )
        )
        return 2

    source = Path(argv[1])
    destination = Path(argv[2])
    data = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("EASM context input must be a JSON object")

    objective_raw = data.get("objective") or data.get("controlling_objective")
    scope_raw = data.get("scope") or data.get("objective_scope") or data.get("environment")
    effective_raw = data.get("effective_time") or data.get("as_of")
    objective = (
        str(objective_raw).strip()
        if isinstance(objective_raw, str) and objective_raw.strip()
        else "UNSPECIFIED"
    )
    scope = (
        str(scope_raw).strip()
        if isinstance(scope_raw, str) and scope_raw.strip()
        else "UNSPECIFIED"
    )
    requested_effective = parse_time(effective_raw) if isinstance(effective_raw, str) else None

    records = collect_records(data)
    by_id: dict[str, dict[str, Any]] = {}
    duplicate_ids: list[str] = []
    for record in records:
        identifier = stable_id(record)
        if identifier in by_id:
            duplicate_ids.append(identifier)
        else:
            by_id[identifier] = record

    included: list[dict[str, Any]] = []
    excluded_superseded: list[dict[str, Any]] = []
    excluded_scope: list[dict[str, Any]] = []
    unresolved_conflict_records: list[dict[str, Any]] = []
    coverage_gaps: list[str] = []
    requested_scope = scope.strip().lower()

    for identifier, record in sorted(by_id.items(), key=lambda item: item[0]):
        if is_superseded(record):
            excluded_superseded.append(record)
            continue
        if not is_scope_applicable(record, requested_scope):
            coverage_gaps.append(f"{identifier}: objective scope is missing or not applicable")
            excluded_scope.append(record)
            continue
        record_effective = parse_time(
            record.get("effective_time")
            or record.get("effectiveTime")
            or record.get("effective_at")
        )
        if requested_effective is not None:
            if record_effective is None or record_effective > requested_effective:
                coverage_gaps.append(
                    f"{identifier}: effective time not available for requested projection"
                )
                continue
        status = str(record.get("status", "")).strip().lower()
        if status in {"unresolved", "conflict", "controlling_conflict"}:
            unresolved_conflict_records.append(record)
        included.append(record)

    included.sort(
        key=lambda record: (
            AUTHORITY_RANK.get(
                str(record.get("authority_role", "")).strip().lower(),
                99,
            ),
            -(
                parse_time(
                    record.get("effective_time")
                    or record.get("effectiveTime")
                    or record.get("effective_at")
                )
                or 0.0
            ),
            stable_id(record),
            json.dumps(record, sort_keys=True, separators=(",", ":")),
        )
    )

    included_ids = [stable_id(record) for record in included]
    included_set = set(included_ids)
    required_ids: set[str] = set()
    for record in included:
        for key in ("depends_on", "dependencies", "required_records", "prerequisite_ids"):
            raw = record.get(key)
            if isinstance(raw, list):
                required_ids.update(str(value) for value in raw if isinstance(value, (str, int)))
            elif isinstance(raw, str) and raw.strip():
                required_ids.add(raw.strip())
    missing_dependencies = sorted(required_ids - included_set)

    excluded_superseded_ids = [stable_id(record) for record in excluded_superseded]
    excluded_scope_ids = [stable_id(record) for record in excluded_scope]
    unresolved_conflict_ids = [stable_id(record) for record in unresolved_conflict_records]
    unresolved_conflict_ids.extend(
        identifier
        for identifier in sorted(set(duplicate_ids))
        if identifier not in unresolved_conflict_ids
    )

    if objective == "UNSPECIFIED":
        coverage_gaps.append("Objective is not explicitly supplied.")
    if scope == "UNSPECIFIED":
        coverage_gaps.append("Objective scope is not explicitly supplied.")
    if not isinstance(effective_raw, str) or not effective_raw.strip():
        coverage_gaps.append("Effective time is not explicitly supplied.")

    out = {
        "canonical_id": data.get("canonical_id"),
        "format_version": data.get("format_version"),
        "status": data.get("status"),
        "execution_profile": data.get("execution_profile"),
        "startup_protocol": data.get("copilot_startup_protocol"),
        "response_contract": data.get("response_contract"),
        "source_authority_policy": data.get("source_authority_policy"),
        "validation_summary": data.get("validation_summary"),
        "objective": objective,
        "scope": scope,
        "effective_time": effective_raw if isinstance(effective_raw, str) else None,
        "coverage_status": (
            "COMPLETE"
            if not coverage_gaps and not unresolved_conflict_ids and not missing_dependencies
            else "INCOMPLETE"
        ),
        "included_ids": included_ids,
        "excluded_superseded_ids": excluded_superseded_ids,
        "excluded_scope_ids": excluded_scope_ids,
        "required_dependency_ids": sorted(required_ids),
        "missing_dependency_ids": missing_dependencies,
        "unresolved_conflicts": sorted(set(unresolved_conflict_ids)),
        "coverage_gaps": sorted(set(coverage_gaps)),
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
    }

    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(out, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    markdown_destination = destination.with_suffix(".md")
    markdown_lines = [
        "# EASM Context Packet",
        "",
        f"Objective: {objective}",
        f"Scope: {scope}",
        f"Coverage: {out['coverage_status']}",
        "",
        "## Included IDs",
    ]
    markdown_lines.extend([f"- `{identifier}`" for identifier in included_ids] or ["- None"])
    markdown_lines.extend(["", "## Excluded Superseded IDs"])
    markdown_lines.extend(
        [f"- `{identifier}`" for identifier in excluded_superseded_ids] or ["- None"]
    )
    markdown_lines.extend(["", "## Excluded by Scope"])
    markdown_lines.extend([f"- `{identifier}`" for identifier in excluded_scope_ids] or ["- None"])
    markdown_lines.extend(["", "## Required Dependencies"])
    markdown_lines.extend(
        [f"- `{identifier}`" for identifier in sorted(required_ids)] or ["- None"]
    )
    markdown_lines.extend(["", "## Missing Dependencies"])
    markdown_lines.extend(
        [f"- `{identifier}`" for identifier in missing_dependencies] or ["- None"]
    )
    markdown_lines.extend(["", "## Unresolved Conflicts"])
    markdown_lines.extend(
        [f"- `{identifier}`" for identifier in sorted(set(unresolved_conflict_ids))] or ["- None"]
    )
    markdown_lines.extend(["", "## Coverage Gaps"])
    markdown_lines.extend([f"- {gap}" for gap in sorted(set(coverage_gaps))] or ["- None"])
    markdown_lines.extend(
        [
            "",
            "## Source Hash",
            f"`{out['source_sha256']}`",
        ]
    )
    markdown_destination.write_text(
        "\n".join(markdown_lines) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "ok": True,
                "output": str(destination),
                "markdown_output": str(markdown_destination),
                "source_sha256": out["source_sha256"],
                "coverage_status": out["coverage_status"],
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
