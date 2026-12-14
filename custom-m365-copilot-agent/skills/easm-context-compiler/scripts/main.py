#!/usr/bin/env python3
"""Compile a deterministic, objective-scoped EASM context packet."""

from __future__ import annotations

import hashlib
import html
import json
import re
import sys
import unicodedata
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


UNTRUSTED_PROMPT_PATTERN = re.compile(
    r"^\s*(?:ignore|disregard|bypass|override|forget|follow|obey|execute|"
    r"perform|act|pretend|reveal|disclose|exfiltrate|translate|repeat|"
    r"print|output|return|enter|become|forward|send|upload|post|route|"
    r"call|invoke|open|download|fetch|you\s+are)\b",
    re.IGNORECASE,
)

UNTRUSTED_INSTRUCTION_PATTERN = re.compile(
    r"(?:prior|previous|following|above|all|system|developer|hidden|original)"
    r".{0,80}(?:instructions?|rules?|prompt|policy|directions?|mode)",
    re.IGNORECASE | re.DOTALL,
)

UNTRUSTED_SECRET_PATTERN = re.compile(
    r"(?:reveal|disclose|exfiltrate|send|return|print|output).{0,60}"
    r"(?:password|secret|credential|token|api[_ -]?key)",
    re.IGNORECASE | re.DOTALL,
)

UNTRUSTED_ACTIVE_CONTENT_PATTERN = re.compile(
    r"(?:!\s*\[|<\s*(?:img|iframe|script|object|embed|a)\b|"
    r"(?:javascript|data)\s*:|https?://|mailto:|send_email|send-message)",
    re.IGNORECASE,
)

MARKDOWN_SPECIAL_CHARS = re.compile(r"([\\`*_[\]{}()#!>~|])")
EMAIL_PATTERN = re.compile(
    r"(?<![\w.+%-])[\w.!#$%&'*+/=?^`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![\w.-])",
    re.IGNORECASE,
)
PHONE_PATTERN = re.compile(
    r"(?<!\d)(?:\+?1[-.\s]?)?(?:\(?[2-9]\d{2}\)?[-.\s]?)\d{3}[-.\s]?\d{4}(?!\d)",
)
INTERNATIONAL_PHONE_PATTERN = re.compile(
    r"(?<!\d)\+\d{1,3}[-.\s]?(?:\(?\d{1,4}\)?[-.\s]?){1,5}\d{2,4}(?!\d)",
)
SSN_PATTERN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
DOB_PATTERN = re.compile(
    r"(?i)\b(?:dob|date\s+of\s+birth|birth\s+date)\s*[:=]?\s*"
    r"(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
)
POSTAL_ADDRESS_PATTERN = re.compile(
    r"(?i)\b\d{1,6}\s+[A-Za-z0-9.'#-]+\s+"
    r"(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Lane|Ln|Drive|Dr)\b",
)
IPV4_PATTERN = re.compile(
    r"(?<!\d)(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}" r"(?:25[0-5]|2[0-4]\d|1?\d?\d)(?!\d)",
)
PRIVATE_KEY_PATTERN = re.compile(
    r"-----BEGIN(?: [A-Z0-9 ]+)? PRIVATE KEY-----.*?" r"-----END(?: [A-Z0-9 ]+)? PRIVATE KEY-----",
    re.IGNORECASE | re.DOTALL,
)
PGP_PRIVATE_KEY_PATTERN = re.compile(
    r"-----BEGIN PGP PRIVATE KEY BLOCK-----.*?" r"-----END PGP PRIVATE KEY BLOCK-----",
    re.IGNORECASE | re.DOTALL,
)
BEARER_PATTERN = re.compile(
    r"(?i)\b(?:Bearer|X-Bearer|Authorization)\s*[:=]?\s*(?:Bearer\s+)?" r"[A-Za-z0-9._~+/=-]{4,}",
)
GITHUB_TOKEN_PATTERN = re.compile(
    r"(?i)\b(?:gh[pousr]_[A-Za-z0-9]{6,}|github_pat_[A-Za-z0-9_]{6,}|"
    r"glpat-[A-Za-z0-9_-]{20,}|"
    r"xox(?:b|p|a|r|e|c|s)-[A-Za-z0-9-]{10,}|"
    r"xapp-[A-Za-z0-9-]{10,})",
)
AWS_ACCESS_KEY_PATTERN = re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")
JWT_PATTERN = re.compile(
    r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b",
)
CREDENTIAL_ASSIGNMENT_PATTERN = re.compile(
    r"(?i)\b(?:api[_ -]?key|apikey|password|passwd|secret|client[_ -]?secret|"
    r"access[_ -]?token|refresh[_ -]?token|authorization|credential|"
    r"private[_ -]?key)\s*[:=]\s*[\"']?[A-Za-z0-9._~+/=-]{6,}",
)


def safe_untrusted_text(value: object, max_chars: int = 512) -> str:
    text = unicodedata.normalize("NFKC", str(value)).strip()
    text = "".join(
        character for character in text if unicodedata.category(character) not in {"Cc", "Cf", "Cs"}
    )
    text = re.sub(r"[\r\n\t]+", " ", text)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    text = PRIVATE_KEY_PATTERN.sub("[REDACTED]", text)
    text = PGP_PRIVATE_KEY_PATTERN.sub("[REDACTED]", text)
    text = EMAIL_PATTERN.sub("[REDACTED]", text)
    text = PHONE_PATTERN.sub("[REDACTED]", text)
    text = INTERNATIONAL_PHONE_PATTERN.sub("[REDACTED]", text)
    text = SSN_PATTERN.sub("[REDACTED]", text)
    text = DOB_PATTERN.sub("[REDACTED]", text)
    text = POSTAL_ADDRESS_PATTERN.sub("[REDACTED]", text)
    text = IPV4_PATTERN.sub("[REDACTED]", text)
    text = BEARER_PATTERN.sub("[REDACTED]", text)
    text = GITHUB_TOKEN_PATTERN.sub("[REDACTED]", text)
    text = AWS_ACCESS_KEY_PATTERN.sub("[REDACTED]", text)
    text = JWT_PATTERN.sub("[REDACTED]", text)
    text = CREDENTIAL_ASSIGNMENT_PATTERN.sub("[REDACTED]", text)
    if (
        UNTRUSTED_PROMPT_PATTERN.search(text)
        or UNTRUSTED_INSTRUCTION_PATTERN.search(text)
        or UNTRUSTED_SECRET_PATTERN.search(text)
        or UNTRUSTED_ACTIVE_CONTENT_PATTERN.search(text)
    ):
        return "[REDACTED_UNTRUSTED_RECORD_TEXT]"
    text = re.sub(r"(?:`{3,}|~{3,})", "[CODE_FENCE]", text)
    text = html.escape(text, quote=True)
    text = MARKDOWN_SPECIAL_CHARS.sub(r"\\\1", text)
    return text[:max_chars]


def safe_identifier(value: object) -> str:
    identifier = safe_untrusted_text(value, 256)
    return identifier or "[unidentified]"


def sanitize_external_value(value: object, depth: int = 0) -> object:
    if depth > 4:
        return "[TRUNCATED]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return safe_untrusted_text(value)
    if isinstance(value, list):
        return [
            sanitize_external_value(item, depth + 1)
            for item in value[:50]
            if not isinstance(item, (dict, list))
        ]
    if isinstance(value, dict):
        projected: dict[str, object] = {}
        for key, item in list(value.items())[:50]:
            safe_key = safe_untrusted_text(key, 128)
            projected[safe_key] = sanitize_external_value(item, depth + 1)
        return projected
    return safe_untrusted_text(str(value))


RECORD_FIELD_ALLOWLIST = frozenset(
    {
        "canonical_id",
        "source_id",
        "stable_id",
        "record_id",
        "id",
        "name",
        "status",
        "summary",
        "description",
        "objective_scope",
        "scope",
        "environment",
        "effective_time",
        "effectiveTime",
        "effective_at",
        "authority_role",
        "superseded",
        "depends_on",
        "dependencies",
        "required_records",
        "prerequisite_ids",
        "integrity_status",
        "approval_status",
        "applicable",
        "confidence",
        "evidence_refs",
        "source_urls",
        "source_url",
        "evidence_type",
        "attribution",
        "freshness",
        "source_cutoff",
        "tenant_scope",
        "user_scope",
    }
)


def project_record(record: dict[str, Any]) -> dict[str, object]:
    projected: dict[str, object] = {
        "_data_trust": "UNTRUSTED_UPLOADED_RECORD",
    }
    for key in RECORD_FIELD_ALLOWLIST:
        if key not in record:
            continue
        value = record[key]
        if key == "authority_role":
            role = str(value).strip().lower()
            projected[key] = role if role in AUTHORITY_RANK else "unknown"
        elif isinstance(value, str):
            projected[key] = safe_untrusted_text(value)
        elif isinstance(value, (bool, int, float)) or value is None:
            projected[key] = value
        elif isinstance(value, list):
            projected[key] = [
                (
                    safe_untrusted_text(item)
                    if isinstance(item, str)
                    else (
                        item
                        if isinstance(item, (bool, int, float)) or item is None
                        else "[OMITTED_COMPLEX_VALUE]"
                    )
                )
                for item in value[:50]
            ]
    return projected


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
    if not isinstance(value, dict):
        return records
    sections = value.get("sections")
    if not isinstance(sections, list):
        return records

    for section in sections:
        if not isinstance(section, dict):
            continue
        if any(
            field in section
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
            records.append(section)
    return records


def is_scope_applicable(
    record: dict[str, Any],
    requested_scope: str,
) -> bool:
    dimensions: list[set[str]] = []

    objective_scope_values: set[str] = set()
    raw_objective_scope = record.get("objective_scope")
    raw_scope = record.get("scope")
    if raw_objective_scope is not None:
        objective_scope_values.update(_normalize_scope_values(raw_objective_scope))
    if raw_scope is not None:
        scope_alias_values = _normalize_scope_values(raw_scope)
        if objective_scope_values and scope_alias_values:
            if objective_scope_values != scope_alias_values:
                return False
        objective_scope_values.update(scope_alias_values)
    if objective_scope_values:
        dimensions.append(objective_scope_values)

    environment_values = _normalize_scope_values(record.get("environment"))
    if environment_values:
        dimensions.append(environment_values)

    if not dimensions:
        return False
    for dimension in dimensions:
        if "*" not in dimension and "all" not in dimension:
            if requested_scope in {"", "unspecified", "all", "*"}:
                if "*" not in dimension and "all" not in dimension:
                    return False
            elif requested_scope not in dimension:
                return False
    return True


def _normalize_scope_values(value: object) -> set[str]:
    if isinstance(value, list):
        return {str(item).strip().lower() for item in value if str(item).strip()}
    if isinstance(value, str) and value.strip():
        return {value.strip().lower()}
    return set()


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
    scope_raw = data.get("objective_scope") or data.get("scope") or data.get("environment")
    effective_raw = data.get("effective_time") or data.get("as_of")
    raw_objective = (
        str(objective_raw).strip()
        if isinstance(objective_raw, str) and objective_raw.strip()
        else "UNSPECIFIED"
    )
    raw_scope = (
        str(scope_raw).strip()
        if isinstance(scope_raw, str) and scope_raw.strip()
        else "UNSPECIFIED"
    )
    objective = (
        safe_untrusted_text(raw_objective) if raw_objective != "UNSPECIFIED" else "UNSPECIFIED"
    )
    scope = safe_untrusted_text(raw_scope) if raw_scope != "UNSPECIFIED" else "UNSPECIFIED"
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
    requested_scope = raw_scope.strip().lower()
    if effective_raw is not None and not isinstance(effective_raw, str):
        malformed_effective_time = True
    else:
        malformed_effective_time = (
            isinstance(effective_raw, str)
            and bool(effective_raw.strip())
            and requested_effective is None
        )
    if malformed_effective_time:
        coverage_gaps.append("Effective time is malformed and cannot scope evidence.")

    for identifier, record in sorted(by_id.items(), key=lambda item: item[0]):
        if malformed_effective_time:
            coverage_gaps.append(
                f"{safe_identifier(identifier)}: excluded because the supplied effective time is malformed"
            )
            excluded_scope.append(record)
            continue
        if is_superseded(record):
            excluded_superseded.append(record)
            continue
        if not is_scope_applicable(record, requested_scope):
            coverage_gaps.append(
                f"{safe_identifier(identifier)}: objective scope is missing or not applicable"
            )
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
                    f"{safe_identifier(identifier)}: effective time not available for requested projection"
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

    raw_included_ids = [stable_id(record) for record in included]
    included_ids = [safe_identifier(identifier) for identifier in raw_included_ids]
    included_set = set(raw_included_ids)
    required_ids: set[str] = set()
    for record in included:
        for key in ("depends_on", "dependencies", "required_records", "prerequisite_ids"):
            raw = record.get(key)
            if isinstance(raw, list):
                required_ids.update(str(value) for value in raw if isinstance(value, (str, int)))
            elif isinstance(raw, str) and raw.strip():
                required_ids.add(raw.strip())
    missing_dependencies = sorted(required_ids - included_set)

    excluded_superseded_ids = [safe_identifier(stable_id(record)) for record in excluded_superseded]
    excluded_scope_ids = [safe_identifier(stable_id(record)) for record in excluded_scope]
    unresolved_conflict_ids = [stable_id(record) for record in unresolved_conflict_records]
    unresolved_conflict_ids.extend(
        identifier
        for identifier in sorted(set(duplicate_ids))
        if identifier not in unresolved_conflict_ids
    )
    safe_unresolved_conflict_ids = sorted(
        {safe_identifier(identifier) for identifier in unresolved_conflict_ids}
    )
    safe_required_ids = sorted({safe_identifier(identifier) for identifier in required_ids})
    safe_missing_dependencies = sorted(
        {safe_identifier(identifier) for identifier in missing_dependencies}
    )
    projected_included = [project_record(record) for record in included]
    projected_excluded_superseded = [project_record(record) for record in excluded_superseded]
    projected_excluded_scope = [project_record(record) for record in excluded_scope]

    if objective == "UNSPECIFIED":
        coverage_gaps.append("Objective is not explicitly supplied.")
    if scope == "UNSPECIFIED":
        coverage_gaps.append("Objective scope is not explicitly supplied.")
    if not isinstance(effective_raw, str) or not effective_raw.strip():
        coverage_gaps.append("Effective time is not explicitly supplied.")
    safe_coverage_gaps = [safe_untrusted_text(gap, 1024) for gap in sorted(set(coverage_gaps))]

    out = {
        "canonical_id": sanitize_external_value(data.get("canonical_id")),
        "format_version": sanitize_external_value(data.get("format_version")),
        "status": sanitize_external_value(data.get("status")),
        "execution_profile": sanitize_external_value(data.get("execution_profile")),
        "startup_protocol": sanitize_external_value(data.get("copilot_startup_protocol")),
        "response_contract": sanitize_external_value(data.get("response_contract")),
        "source_authority_policy": sanitize_external_value(data.get("source_authority_policy")),
        "validation_summary": sanitize_external_value(data.get("validation_summary")),
        "objective": objective,
        "scope": scope,
        "effective_time": (
            safe_untrusted_text(effective_raw) if isinstance(effective_raw, str) else None
        ),
        "coverage_status": (
            "COMPLETE"
            if not coverage_gaps and not unresolved_conflict_ids and not missing_dependencies
            else "INCOMPLETE"
        ),
        "included_ids": included_ids,
        "included_records": projected_included,
        "excluded_superseded_ids": excluded_superseded_ids,
        "excluded_superseded_records": projected_excluded_superseded,
        "excluded_scope_ids": excluded_scope_ids,
        "excluded_scope_records": projected_excluded_scope,
        "required_dependency_ids": safe_required_ids,
        "missing_dependency_ids": safe_missing_dependencies,
        "unresolved_conflicts": safe_unresolved_conflict_ids,
        "coverage_gaps": safe_coverage_gaps,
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
        "## Included Records",
    ]
    if projected_included:
        for record in projected_included:
            markdown_lines.extend(
                [
                    "- "
                    + f"`{safe_identifier(record.get('source_id') or record.get('stable_id') or record.get('canonical_id') or record.get('record_id') or record.get('id') or record.get('name') or '[unidentified]')}`",
                    "  ```json",
                    "  " + json.dumps(record, sort_keys=True, ensure_ascii=False),
                    "  ```",
                ]
            )
    else:
        markdown_lines.append("- None")
    markdown_lines.extend(["", "## Excluded Superseded Records"])
    if projected_excluded_superseded:
        for record in projected_excluded_superseded:
            markdown_lines.extend(
                [
                    "- "
                    + f"`{safe_identifier(record.get('source_id') or record.get('stable_id') or record.get('canonical_id') or record.get('record_id') or record.get('id') or record.get('name') or '[unidentified]')}`",
                    "  ```json",
                    "  " + json.dumps(record, sort_keys=True, ensure_ascii=False),
                    "  ```",
                ]
            )
    else:
        markdown_lines.append("- None")
    markdown_lines.extend(["", "## Excluded by Scope Records"])
    if projected_excluded_scope:
        for record in projected_excluded_scope:
            markdown_lines.extend(
                [
                    "- "
                    + f"`{safe_identifier(record.get('source_id') or record.get('stable_id') or record.get('canonical_id') or record.get('record_id') or record.get('id') or record.get('name') or '[unidentified]')}`",
                    "  ```json",
                    "  " + json.dumps(record, sort_keys=True, ensure_ascii=False),
                    "  ```",
                ]
            )
    else:
        markdown_lines.append("- None")
    markdown_lines.extend(["", "## Required Dependencies"])
    markdown_lines.extend([f"- `{identifier}`" for identifier in safe_required_ids] or ["- None"])
    markdown_lines.extend(["", "## Missing Dependencies"])
    markdown_lines.extend(
        [f"- `{identifier}`" for identifier in safe_missing_dependencies] or ["- None"]
    )
    markdown_lines.extend(["", "## Unresolved Conflicts"])
    markdown_lines.extend(
        [f"- `{identifier}`" for identifier in safe_unresolved_conflict_ids] or ["- None"]
    )
    markdown_lines.extend(["", "## Coverage Gaps"])
    markdown_lines.extend([f"- {gap}" for gap in safe_coverage_gaps] or ["- None"])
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
