#!/usr/bin/env python3
"""Parse uploaded Dataverse, audit, email, incident, or Flow evidence."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

CATALOG_ROOT = Path(__file__).resolve().parents[3]
MNT_DATA_ROOT = Path("/mnt/data")

EVIDENCE_STATES = (
    "VERIFIED",
    "CORROBORATED",
    "INFERRED",
    "CONTRADICTED",
    "UNVERIFIED",
    "SUPERSEDED",
    "EXHAUSTED",
)

MAX_INPUT_BYTES = 25 * 1024 * 1024
MAX_REGISTER_BYTES = 128 * 1024 * 1024

GUID_PATTERN = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-" r"[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
EMAIL_PATTERN = re.compile(
    r"(?<![\w.+%-])[\w.!#$%&'*+/=?^`{|}~-]+@[A-Za-z0-9-]+"
    r"(?:\.[A-Za-z0-9-]+)*(?:\.[A-Za-z]{2,})(?![\w.-])",
    re.IGNORECASE,
)
PHONE_PATTERN = re.compile(
    r"(?<!\d)(?:\+1[-.\s]?)?(?:\(?[2-9]\d{2}\)?[-.\s]?)\d{3}[-.\s]?\d{4}(?!\d)"
)
INTERNATIONAL_PHONE_PATTERN = re.compile(r"(?<!\d)\+[1-9]\d{1,2}(?:[ .-]?\(?\d{1,4}\)?){2,4}(?!\d)")
IPV4_PATTERN = re.compile(
    r"(?<!\d)(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}" r"(?:25[0-5]|2[0-4]\d|1?\d?\d)(?!\d)"
)
PRIVATE_KEY_PATTERN = re.compile(
    r"-----BEGIN (?:[A-Z0-9]+ )?PRIVATE KEY-----"
    r".*?"
    r"-----END (?:[A-Z0-9]+ )?PRIVATE KEY-----",
    re.DOTALL,
)
BEARER_PATTERN = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+")
JWT_PATTERN = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")
GITHUB_TOKEN_PATTERN = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{36,})\b"
)
AWS_ACCESS_KEY_PATTERN = re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")
MASKED_SECRET_PATTERN = re.compile(r"\*{3,}")
CREDENTIAL_ASSIGNMENT_PATTERN = re.compile(r"""(?ix)
    (?<![a-z0-9_-])
    (?P<name>
        "[^"\r\n]+" |
        '[^'\r\n]*' |
        [a-z][a-z0-9_-]*
    )
    \s*(?:[:=])\s*
    (?P<value>
        "[^"\r\n]*" |
        '[^'\r\n]*' |
        [^\r\n,;|&\)\]\}]*?
        (?=
            \s+[a-z][a-z0-9_-]*\s*(?:[:=]) |
            [,\;|&\)\]\}] |
            $
        )
    )
    """)

TRANSACTION_ALIASES = (
    "transactionid",
    "transaction_id",
    "_transactionid_value",
)
TIMESTAMP_ALIASES = (
    "createdon",
    "_createdon_value",
    "createdontimestamp",
    "timestamp",
    "audittimestamp",
    "auditdate",
    "operationtime",
    "eventtime",
    "eventtimestamp",
    "startedon",
    "_startedon_value",
    "starttime",
    "modifiedon",
)
OPERATION_ALIASES = (
    "operation",
    "operationname",
    "operationtype",
    "action",
    "event",
    "activityname",
    "changedfield",
    "attributename",
)
ENTITY_ALIASES = (
    "entity",
    "entityname",
    "logicalname",
    "objecttypecode",
    "table",
)
GUID_ALIASES = (
    "recordguid",
    "recordid",
    "objectid",
    "regardingobjectid",
    "incidentid",
    "caseid",
    "entityid",
    "id",
    "_objectid_value",
    "_recordid_value",
    "_regardingobjectid_value",
)
RECORD_STATE_ALIASES = ("statecode", "_statecode_value")
STATUS_STATE_ALIASES = ("statuscode", "_statuscode_value")
ACTIVITY_STATE_ALIASES = (
    "activitystate",
    "activitystatus",
    "runstatus",
    "eventstatus",
)


class EvidenceParseError(ValueError):
    """Raised when uploaded evidence cannot be normalized safely."""


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_key(value: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def is_secret_key(key: object) -> bool:
    compact = normalize_key(key)
    markers = (
        "password",
        "passwd",
        "secret",
        "apikey",
        "privatekey",
        "accesstoken",
        "refreshtoken",
        "bearertoken",
        "oauth",
        "authorization",
        "credential",
        "authtoken",
        "authheader",
        "clientsecret",
        "clienttoken",
        "accountkey",
        "connectionkey",
        "sharedsecret",
        "secretkey",
        "subscriptionkey",
        "consumerkey",
        "signingkey",
        "encryptionkey",
        "symmetrickey",
        "sharedaccesssignature",
        "sharedaccesskey",
        "signature",
        "token",
    )
    false_positive = {
        "assignment",
        "assignee",
        "design",
        "designation",
        "tokenization",
        "secretary",
        "secretariat",
        "sas",
        "sig",
        "sasl",
    }
    if compact in false_positive or compact.startswith(tuple(false_positive)):
        return False
    return (
        compact in markers
        or any(compact.endswith(marker) for marker in markers)
        or compact.startswith(markers)
    )


def sanitize_text(value: str) -> str:
    value = PRIVATE_KEY_PATTERN.sub("[REDACTED]", value)
    value = BEARER_PATTERN.sub("[REDACTED]", value)
    value = JWT_PATTERN.sub("[REDACTED]", value)
    value = GITHUB_TOKEN_PATTERN.sub("[REDACTED]", value)
    value = AWS_ACCESS_KEY_PATTERN.sub("[REDACTED]", value)
    value = MASKED_SECRET_PATTERN.sub("[REDACTED]", value)
    value = EMAIL_PATTERN.sub("[REDACTED]", value)
    value = PHONE_PATTERN.sub("[REDACTED]", value)
    value = INTERNATIONAL_PHONE_PATTERN.sub("[REDACTED]", value)
    value = IPV4_PATTERN.sub("[REDACTED]", value)

    def replace_assignment(match: re.Match[str]) -> str:
        if is_secret_key(match.group("name").strip("\"'")):
            return "[REDACTED]"
        return match.group(0)

    return CREDENTIAL_ASSIGNMENT_PATTERN.sub(replace_assignment, value)


def sanitize_object(value: object) -> object:
    if isinstance(value, dict):
        result: dict[str, object] = {}
        for key, child in value.items():
            redacted_key = sanitize_text(str(key))
            compact_key = normalize_key(redacted_key)
            if compact_key == "authorization" and isinstance(child, dict):
                result[redacted_key] = sanitize_object(child)
            elif is_secret_key(redacted_key):
                result[redacted_key] = "[REDACTED]"
            else:
                result[redacted_key] = sanitize_object(child)
        return result
    if isinstance(value, list):
        return [sanitize_object(child) for child in value]
    if isinstance(value, str):
        return sanitize_text(value)
    return value


def flatten_record(record: dict[str, Any]) -> dict[str, object]:
    flattened: dict[str, object] = {}

    def visit(mapping: dict[str, Any]) -> None:
        for key, value in mapping.items():
            normalized = normalize_key(key)
            if isinstance(value, dict):
                visit(value)
            elif isinstance(value, list):
                flattened[normalized] = sanitize_object(value)
            else:
                flattened[normalized] = sanitize_object(value)

    visit(record)
    return flattened


def find_value(record: dict[str, object], aliases: Iterable[str]) -> str:
    alias_set = {normalize_key(alias) for alias in aliases}
    for key, value in record.items():
        if key in alias_set:
            text = as_text(value)
            if text:
                return text
    return ""


def as_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float, bool)):
        return str(value)
    return ""


def extract_records(payload: object) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    container_names = {
        "value",
        "data",
        "records",
        "rows",
        "audit",
        "audits",
        "operations",
        "events",
        "history",
        "runs",
        "results",
        "activities",
    }
    evidence_names = {
        "transactionid",
        "transaction_id",
        "createdon",
        "_createdon_value",
        "timestamp",
        "operation",
        "operationname",
        "entity",
        "entityname",
        "recordguid",
        "objectid",
        "regardingobjectid",
        "status",
        "statecode",
        "statuscode",
    }

    def visit(value: object) -> None:
        if isinstance(value, list):
            for child in value:
                visit(child)
            return
        if not isinstance(value, dict):
            return
        normalized = {normalize_key(key): child for key, child in value.items()}
        nested_containers = False
        for key, child in normalized.items():
            if key in container_names and isinstance(child, (dict, list)):
                nested_containers = True
                visit(child)
        if any(key in evidence_names for key in normalized) or not nested_containers:
            records.append(value)

    visit(payload)
    return records


def read_json_bytes(data: bytes, label: str) -> object:
    try:
        return json.loads(data.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise EvidenceParseError(f"Evidence file must be UTF-8: {label}") from exc
    except json.JSONDecodeError as exc:
        raise EvidenceParseError(f"Evidence JSON is invalid: {label}: {exc}") from exc


def read_csv_bytes(data: bytes, label: str) -> list[dict[str, Any]]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise EvidenceParseError(f"Evidence file must be UTF-8: {label}") from exc
    reader = csv.DictReader(io.StringIO(text, newline=""))
    if reader.fieldnames is None:
        raise EvidenceParseError(f"Evidence CSV has no header: {label}")
    return [dict(row) for row in reader]


def deduplicate(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        key = json.dumps(item, sort_keys=True, ensure_ascii=False)
        if key not in seen:
            seen.add(key)
            output.append(item)
    return output


def canonical_source_label(label: str) -> str:
    if label == "<stdin>":
        return "<stdin>"
    try:
        name = Path(label).name.strip()
    except (OSError, ValueError):
        name = ""
    return name or "UNNAMED_SOURCE"


def merge_source_entries(
    existing: list[dict[str, Any]],
    incoming: dict[str, Any],
) -> list[dict[str, Any]]:
    merged = [dict(item) for item in existing]
    filename = str(incoming.get("filename") or "UNNAMED_SOURCE")
    digest = str(incoming.get("sha256") or "")
    for item in merged:
        if str(item.get("filename") or "") == filename and str(item.get("sha256") or "") == digest:
            item["observation_count"] = max(
                (
                    int(item.get("observation_count") or 0)
                    if str(item.get("observation_count") or "").isdigit()
                    else 0
                ),
                int(incoming.get("observation_count") or 0),
            )
            for key in (
                "source_cutoff",
                "coverage",
                "retention",
                "timezone",
                "zero_row_interpretation",
            ):
                candidate = str(incoming.get(key) or "").strip()
                if candidate and candidate != "UNVERIFIED":
                    item[key] = candidate
            return merged
    merged.append(incoming)
    return merged


def base_register(
    incident_id: str,
    objective: str,
    *,
    operator_context: str = "",
    source_cutoff: str = "",
    coverage: str = "",
    retention: str = "",
    timezone: str = "",
    zero_row_interpretation: str = "",
) -> dict[str, Any]:
    return {
        "schema": "m365.d365-evidence-register.v1",
        "incident_id": incident_id or "UNASSIGNED",
        "objective": sanitize_text(objective),
        "authorization": {
            "mode": "read-only",
            "operator_context": sanitize_text(operator_context) or "UNSPECIFIED",
            "handoff": "NOT_REQUIRED",
            "remediation": "requires explicit human authorization",
        },
        "source_context": {
            "source_cutoff": sanitize_text(source_cutoff) or "UNVERIFIED",
            "coverage": sanitize_text(coverage) or "UNVERIFIED",
            "retention": sanitize_text(retention) or "UNVERIFIED",
            "timezone": sanitize_text(timezone) or "UNVERIFIED",
            "zero_row_interpretation": sanitize_text(zero_row_interpretation) or "UNVERIFIED",
        },
        "evidence_states": list(EVIDENCE_STATES),
        "sources": [],
        "observations": [],
        "claims": [],
        "hypotheses": [],
        "timeline": [],
        "transaction_groups": {},
        "query_gate": {
            "status": "NOT_EVALUATED",
            "decisions": [],
        },
        "evidence_exhaustion": {
            "status": "NOT_EVALUATED",
            "disposition": None,
        },
        "revision_history": [],
        "remaining_actions": [],
    }


def merge_json_dict(existing: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    result = sanitize_object(existing)
    if not isinstance(result, dict):
        result = {}
    for key, incoming_value in incoming.items():
        existing_value = result.get(key)
        if isinstance(existing_value, dict) and isinstance(incoming_value, dict):
            result[key] = merge_json_dict(existing_value, incoming_value)
        elif isinstance(existing_value, list) and isinstance(incoming_value, list):
            result[key] = deduplicate(existing_value + incoming_value)
        else:
            result[key] = sanitize_object(incoming_value)
    return dict(sorted(result.items()))


def validate_register_identity(
    existing: dict[str, Any],
    incoming: dict[str, Any],
) -> None:
    existing_schema = existing.get("schema")
    incoming_schema = incoming.get("schema")
    if existing_schema and existing_schema != incoming_schema:
        raise EvidenceParseError(
            "Existing evidence register schema does not match the D365 evidence register"
        )
    existing_incident = str(existing.get("incident_id") or "UNASSIGNED").strip()
    incoming_incident = str(incoming.get("incident_id") or "UNASSIGNED").strip()
    if (
        existing_incident not in {"", "UNASSIGNED"}
        and incoming_incident not in {"", "UNASSIGNED"}
        and existing_incident != incoming_incident
    ):
        raise EvidenceParseError(
            "Existing evidence register incident_id does not match incoming evidence"
        )


def merge_register(existing: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    validate_register_identity(existing, incoming)

    existing_incident = str(existing.get("incident_id") or "UNASSIGNED").strip()
    incoming_incident = str(incoming.get("incident_id") or "UNASSIGNED").strip()
    resolved_incident = (
        existing_incident if existing_incident not in {"", "UNASSIGNED"} else incoming_incident
    )
    resolved_objective = str(existing.get("objective") or incoming.get("objective") or "")
    existing_authorization = existing.get("authorization")
    incoming_authorization = incoming.get("authorization")
    operator_context = ""
    for authorization in (
        existing_authorization if isinstance(existing_authorization, dict) else {},
        incoming_authorization if isinstance(incoming_authorization, dict) else {},
    ):
        candidate = str(authorization.get("operator_context") or "").strip()
        if candidate and candidate != "UNSPECIFIED":
            operator_context = candidate

    existing_source_context = existing.get("source_context")
    incoming_source_context = incoming.get("source_context")
    source_context_values: dict[str, str] = {}
    for source_context in (
        existing_source_context if isinstance(existing_source_context, dict) else {},
        incoming_source_context if isinstance(incoming_source_context, dict) else {},
    ):
        for key in (
            "source_cutoff",
            "coverage",
            "retention",
            "timezone",
            "zero_row_interpretation",
        ):
            candidate = str(source_context.get(key) or "").strip()
            if candidate and candidate != "UNVERIFIED":
                source_context_values[key] = candidate

    merged = base_register(
        resolved_incident,
        resolved_objective,
        operator_context=operator_context,
        source_cutoff=source_context_values.get("source_cutoff", ""),
        coverage=source_context_values.get("coverage", ""),
        retention=source_context_values.get("retention", ""),
        timezone=source_context_values.get("timezone", ""),
        zero_row_interpretation=source_context_values.get("zero_row_interpretation", ""),
    )
    if not isinstance(merged, dict):
        raise EvidenceParseError("Sanitized evidence register must remain an object")

    known_fields = set(merged)
    for key, value in existing.items():
        if key not in known_fields:
            merged[key] = sanitize_object(value)
    for key, value in incoming.items():
        if key not in known_fields:
            if key in merged and isinstance(merged[key], dict) and isinstance(value, dict):
                merged[key] = merge_json_dict(merged[key], value)
            elif key in merged and isinstance(merged[key], list) and isinstance(value, list):
                merged[key] = deduplicate(merged[key] + value)
            else:
                merged[key] = sanitize_object(value)

    authorization = merge_json_dict(
        existing_authorization if isinstance(existing_authorization, dict) else {},
        incoming_authorization if isinstance(incoming_authorization, dict) else {},
    )
    merged["authorization"] = merge_json_dict(
        merged["authorization"] if isinstance(merged["authorization"], dict) else {},
        authorization,
    )

    for key in (
        "sources",
        "observations",
        "claims",
        "hypotheses",
        "timeline",
        "revision_history",
        "remaining_actions",
        "completed_queries",
        "failed_queries",
        "reopening_conditions",
        "pending_queue",
        "warnings",
        "limitations",
        "superseded_claim_ids",
        "contradicted_claim_ids",
    ):
        values = existing.get(key, [])
        if not isinstance(values, list):
            values = []
        incoming_values = incoming.get(key, [])
        if not isinstance(incoming_values, list):
            incoming_values = []
        merged[key] = deduplicate(values + incoming_values)

    for key in ("query_gate", "evidence_exhaustion", "source_context"):
        existing_value = existing.get(key)
        incoming_value = incoming.get(key)
        if key == "source_context":
            merged_source_context = dict(existing_value if isinstance(existing_value, dict) else {})
            if isinstance(incoming_value, dict):
                for context_key, context_value in incoming_value.items():
                    incoming_text = str(context_value).strip()
                    if incoming_text and incoming_text != "UNVERIFIED":
                        merged_source_context[context_key] = sanitize_text(incoming_text)
            merged[key] = dict(sorted(merged_source_context.items()))
        else:
            merged[key] = merge_json_dict(
                existing_value if isinstance(existing_value, dict) else {},
                incoming_value if isinstance(incoming_value, dict) else {},
            )

    groups: dict[str, Any] = {}
    for register in (existing, incoming):
        existing_groups = register.get("transaction_groups", {})
        if not isinstance(existing_groups, dict):
            continue
        for transaction_id, raw_group in existing_groups.items():
            key = str(transaction_id)
            if not isinstance(raw_group, dict):
                continue
            group = dict(raw_group)
            group.setdefault("transaction_id", key)
            group.setdefault(
                "transaction_binding",
                "UNBOUND" if str(key).startswith("UNBOUND:") or key == "UNBOUND" else "BOUND",
            )
            group.setdefault("atomicity_assessment", "UNVERIFIED")
            group.setdefault("observations", [])
            if not isinstance(group["observations"], list):
                group["observations"] = []
            if key not in groups:
                groups[key] = group
            else:
                current = groups[key]
                current["observations"] = deduplicate(
                    current["observations"] + group["observations"]
                )
                for list_key in ("record_guids", "entities", "timestamps", "operations"):
                    old_values = current.get(list_key, [])
                    new_values = group.get(list_key, [])
                    if not isinstance(old_values, list):
                        old_values = []
                    if not isinstance(new_values, list):
                        new_values = []
                    current[list_key] = sorted(set(str(value) for value in old_values + new_values))
    merged["transaction_groups"] = groups
    sanitized = sanitize_object(merged)
    if not isinstance(sanitized, dict):
        raise EvidenceParseError("Sanitized evidence register must remain an object")
    return sanitized


def parse_source(
    label: str,
    data: bytes,
    register: dict[str, Any],
    *,
    source_context: dict[str, str] | None = None,
) -> None:
    if len(data) > MAX_INPUT_BYTES:
        raise EvidenceParseError(f"Evidence source exceeds 25 MB: {label}")
    suffix = Path(label).suffix.lower()
    if suffix == ".csv":
        records = read_csv_bytes(data, label)
    elif suffix == ".json" or label == "<stdin>":
        payload = read_json_bytes(data, label)
        records = extract_records(payload)
    else:
        raise EvidenceParseError(f"Unsupported evidence source type: {label}; use CSV or JSON")

    digest = sha256_bytes(data)
    normalized_source_context = {
        "source_cutoff": "UNVERIFIED",
        "coverage": "UNVERIFIED",
        "retention": "UNVERIFIED",
        "timezone": "UNVERIFIED",
        "zero_row_interpretation": "UNVERIFIED",
    }
    if source_context:
        normalized_source_context.update(
            {
                key: str(value).strip() or "UNVERIFIED"
                for key, value in source_context.items()
                if key in normalized_source_context
            }
        )
    canonical_label = canonical_source_label(label)
    existing_source_context = register.get("source_context")
    source_context_register = (
        existing_source_context if isinstance(existing_source_context, dict) else {}
    )
    register["source_context"] = merge_json_dict(
        source_context_register,
        normalized_source_context,
    )
    source_entry = {
        "filename": canonical_label,
        "sha256": digest,
        "type": suffix.lstrip(".").upper() or "JSON",
        "observation_count": len(records),
        "collected_at": utc_now(),
        "source_cutoff": normalized_source_context["source_cutoff"],
        "coverage": normalized_source_context["coverage"],
        "retention": normalized_source_context["retention"],
        "timezone": normalized_source_context["timezone"],
        "zero_row_interpretation": normalized_source_context["zero_row_interpretation"],
    }
    register["sources"] = merge_source_entries(
        register["sources"] if isinstance(register["sources"], list) else [],
        source_entry,
    )

    if not register["incident_id"] or register["incident_id"] == "UNASSIGNED":
        for record in records:
            flattened = flatten_record(record)
            candidate = find_value(
                flattened,
                ("incidentid", "caseid", "ticketid"),
            )
            if candidate:
                register["incident_id"] = candidate
                break

    for index, record in enumerate(records, start=1):
        flattened = flatten_record(record)
        transaction_id = find_value(flattened, TRANSACTION_ALIASES)
        transaction_binding = "BOUND" if transaction_id else "UNBOUND"
        observation_id = f"{digest[:12]}:{index}"
        transaction_key = transaction_id if transaction_id else f"UNBOUND:{observation_id}"
        timestamp = find_value(flattened, TIMESTAMP_ALIASES)
        operation = find_value(flattened, OPERATION_ALIASES)
        entity = find_value(flattened, ENTITY_ALIASES)
        record_guid = ""
        for candidate in (
            find_value(flattened, GUID_ALIASES),
            find_value(flattened, ("_primaryid_value", "primaryid")),
        ):
            match = GUID_PATTERN.search(candidate)
            if match:
                record_guid = match.group(0)
                break
        record_state = find_value(flattened, RECORD_STATE_ALIASES)
        status_state = find_value(flattened, STATUS_STATE_ALIASES)
        activity_state = find_value(flattened, ACTIVITY_STATE_ALIASES)

        observation = {
            "observation_id": observation_id,
            "state": "UNVERIFIED",
            "source": canonical_label,
            "source_sha256": digest,
            "transaction_binding": transaction_binding,
            "transaction_id": "UNBOUND" if transaction_binding == "UNBOUND" else transaction_id,
            "transaction_group_id": transaction_key,
            "timestamp": timestamp or "UNKNOWN",
            "entity": entity or "UNKNOWN",
            "record_guid": record_guid or "UNKNOWN",
            "operation": operation or "UNKNOWN",
            "record_state": record_state or "UNKNOWN",
            "status_state": status_state or "UNKNOWN",
            "activity_state": activity_state or "UNKNOWN",
            "source_cutoff": normalized_source_context["source_cutoff"],
            "coverage_assessment": normalized_source_context["coverage"],
            "retention_assessment": normalized_source_context["retention"],
            "timezone_assessment": normalized_source_context["timezone"],
            "zero_row_interpretation": normalized_source_context["zero_row_interpretation"],
        }
        register["observations"] = deduplicate(register["observations"] + [observation])

        timeline_entry = {
            "timestamp": timestamp or "UNKNOWN",
            "observation_id": observation["observation_id"],
            "transaction_binding": transaction_binding,
            "transaction_id": "UNBOUND" if transaction_binding == "UNBOUND" else transaction_id,
            "transaction_group_id": transaction_key,
            "entity": observation["entity"],
            "record_guid": observation["record_guid"],
            "operation": observation["operation"],
            "source": canonical_label,
        }
        register["timeline"] = deduplicate(register["timeline"] + [timeline_entry])

        group = register["transaction_groups"].setdefault(
            transaction_key,
            {
                "transaction_id": "UNBOUND" if transaction_binding == "UNBOUND" else transaction_id,
                "transaction_group_id": transaction_key,
                "transaction_binding": transaction_binding,
                "atomicity_assessment": (
                    "NOT_APPLICABLE_UNBOUND" if transaction_binding == "UNBOUND" else "UNVERIFIED"
                ),
                "observation_ids": [],
                "observations": [],
                "record_guids": [],
                "entities": [],
                "timestamps": [],
                "operations": [],
            },
        )
        group["observations"] = deduplicate(group["observations"] + [observation])
        group["observation_ids"] = sorted(
            set(group["observation_ids"] + [observation["observation_id"]])
        )
        for list_key, value in (
            ("record_guids", observation["record_guid"]),
            ("entities", observation["entity"]),
            ("timestamps", observation["timestamp"]),
            ("operations", observation["operation"]),
        ):
            if value not in group[list_key]:
                group[list_key].append(value)

    register["timeline"] = sorted(
        register["timeline"],
        key=lambda item: (
            str(item.get("timestamp")) == "UNKNOWN",
            str(item.get("timestamp")),
            str(item.get("observation_id")),
        ),
    )


def require_output_path(raw_output: str) -> Path:
    path = Path(raw_output).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    resolved = path.resolve()
    allowed_roots = (CATALOG_ROOT.resolve(), MNT_DATA_ROOT.resolve())
    for allowed in allowed_roots:
        try:
            resolved.relative_to(allowed)
            return resolved
        except ValueError:
            continue
    raise EvidenceParseError(
        "Evidence register output must resolve beneath the M365 catalog or /mnt/data"
    )


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "inputs",
        nargs="*",
        help="Uploaded .csv or .json evidence paths; use - for JSON or CSV on stdin",
    )
    parser.add_argument(
        "--input", action="append", dest="named_inputs", default=[], help="Evidence path"
    )
    parser.add_argument("--existing-register", help="Existing evidence register JSON")
    parser.add_argument("--incident-id", default="")
    parser.add_argument("--objective", default="")
    parser.add_argument(
        "--operator-context",
        default="",
        help="Optional supplied operator-role or investigation-context text",
    )
    parser.add_argument("--source-cutoff", default="")
    parser.add_argument("--coverage", default="")
    parser.add_argument("--retention", default="")
    parser.add_argument("--timezone", default="")
    parser.add_argument("--zero-row-interpretation", default="")
    parser.add_argument(
        "--output",
        default="/mnt/data/evidence_register.json",
        help="Evidence register output path",
    )
    parser.add_argument("--json", action="store_true", help="Write the register JSON to stdout")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_argument_parser()
    args = parser.parse_args(argv)
    try:
        source_context = {
            "source_cutoff": args.source_cutoff,
            "coverage": args.coverage,
            "retention": args.retention,
            "timezone": args.timezone,
            "zero_row_interpretation": args.zero_row_interpretation,
        }
        incoming = base_register(
            args.incident_id,
            args.objective,
            operator_context=args.operator_context,
            source_cutoff=args.source_cutoff,
            coverage=args.coverage,
            retention=args.retention,
            timezone=args.timezone,
            zero_row_interpretation=args.zero_row_interpretation,
        )
        existing: dict[str, Any] | None = None
        if args.existing_register:
            existing_path = Path(args.existing_register)
            if not existing_path.is_file():
                raise EvidenceParseError(f"Existing evidence register not found: {existing_path}")
            raw_existing = read_json_bytes(existing_path.read_bytes(), str(existing_path))
            if not isinstance(raw_existing, dict):
                raise EvidenceParseError("Existing evidence register must be a JSON object")
            sanitized_existing = sanitize_object(raw_existing)
            if not isinstance(sanitized_existing, dict):
                raise EvidenceParseError("Sanitized register must remain a JSON object")
            existing = sanitized_existing
            if args.incident_id:
                existing_incident = str(existing.get("incident_id") or "UNASSIGNED").strip()
                if existing_incident in {"", "UNASSIGNED"}:
                    existing["incident_id"] = args.incident_id
            if args.objective:
                if not str(existing.get("objective") or "").strip():
                    existing["objective"] = args.objective

        inputs = list(args.inputs) + list(args.named_inputs)
        for raw_input in inputs:
            if raw_input == "-":
                data = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
                if len(data) > MAX_INPUT_BYTES:
                    raise EvidenceParseError("Standard-input evidence exceeds 25 MB")
                parse_source("<stdin>", data, incoming, source_context=source_context)
                continue
            path = Path(raw_input)
            if not path.is_file():
                raise EvidenceParseError(f"Evidence source not found: {path}")
            data = path.read_bytes()
            parse_source(str(path), data, incoming, source_context=source_context)

        if existing is not None:
            register = merge_register(existing, incoming)
        else:
            register = incoming

        sanitized_register = sanitize_object(register)
        if not isinstance(sanitized_register, dict):
            raise EvidenceParseError("Sanitized evidence register must remain a JSON object")
        register = sanitized_register

        rendered = json.dumps(
            register,
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        ).encode("utf-8")
        if len(rendered) > MAX_REGISTER_BYTES:
            raise EvidenceParseError("Evidence register exceeds 128 MB")

        output = require_output_path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(rendered + b"\n")
        if args.json:
            sys.stdout.write(rendered.decode("utf-8") + "\n")
        else:
            print(
                f"Wrote evidence register: {output} "
                f"({len(register['observations'])} observations)"
            )
        return 0
    except (EvidenceParseError, OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
