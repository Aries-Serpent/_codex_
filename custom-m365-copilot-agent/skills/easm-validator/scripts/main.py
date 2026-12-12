#!/usr/bin/env python3
"""Perform bounded structural validation of an EASM JSON instance."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

ALLOWED_STATUSES = {
    "active",
    "current",
    "draft",
    "verified",
    "unresolved",
    "conflict",
    "controlling_conflict",
    "superseded",
    "obsolete",
    "replaced",
    "deprecated",
}
LIVE_DECLARATION_KEYS = {
    "endpoint",
    "liveendpoint",
    "server",
    "servers",
    "serverdeclaration",
    "serverdeclarations",
    "mcpserver",
    "mcpservers",
    "apiplugin",
    "apiplugins",
    "liveaction",
    "liveactions",
    "plugin",
    "plugins",
    "runtime",
    "runtimes",
}


def schema_type_matches(value: object, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    return True


def validate_schema_subset(
    instance: object,
    schema: object,
    location: str,
) -> list[str]:
    errors: list[str] = []
    if not isinstance(schema, dict):
        return errors

    expected = schema.get("type")
    if isinstance(expected, str) and not schema_type_matches(instance, expected):
        errors.append(f"schema_type:{location}:expected={expected}")
    elif isinstance(expected, list):
        if not any(schema_type_matches(instance, candidate) for candidate in expected):
            errors.append(f"schema_type:{location}:expected={'|'.join(expected)}")

    required = schema.get("required")
    if isinstance(required, list) and isinstance(instance, dict):
        for key in required:
            if isinstance(key, str) and key not in instance:
                errors.append(f"schema_required:{location}.{key}")

    properties = schema.get("properties")
    if isinstance(properties, dict) and isinstance(instance, dict):
        for key, child_schema in properties.items():
            if key in instance:
                errors.extend(
                    validate_schema_subset(
                        instance[key],
                        child_schema,
                        f"{location}.{key}",
                    )
                )

    items = schema.get("items")
    if isinstance(items, dict) and isinstance(instance, list):
        for index, value in enumerate(instance):
            errors.extend(
                validate_schema_subset(
                    value,
                    items,
                    f"{location}[{index}]",
                )
            )

    enum = schema.get("enum")
    if isinstance(enum, list) and instance not in enum:
        errors.append(f"schema_enum:{location}")
    minimum = schema.get("minimum")
    if isinstance(minimum, (int, float)) and not isinstance(instance, bool):
        if isinstance(instance, (int, float)) and instance < minimum:
            errors.append(f"schema_minimum:{location}")
    return errors


def main(argv: list[str]) -> int:
    if len(argv) not in {2, 3}:
        print(
            json.dumps(
                {
                    "status": "ERROR",
                    "errors": ["Usage: main.py INPUT.json [SCHEMA.json]"],
                }
            )
        )
        return 2

    source_path = Path(argv[1])
    data = json.loads(source_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        print(
            json.dumps(
                {
                    "status": "FAIL",
                    "errors": ["instance root must be a JSON object"],
                    "warnings": [],
                    "semantic_validation": "not_complete",
                }
            )
        )
        return 1

    required = [
        "document_type",
        "format_version",
        "canonical_id",
        "status",
        "execution_profile",
        "copilot_startup_protocol",
        "response_contract",
        "source_authority_policy",
        "sections",
        "validation_summary",
    ]
    errors = [f"missing:{key}" for key in required if key not in data]
    warnings: list[str] = []

    type_expectations = {
        "document_type": "str",
        "format_version": "str-or-int",
        "canonical_id": "str",
        "status": "str",
        "execution_profile": "dict",
        "copilot_startup_protocol": "dict",
        "response_contract": "dict",
        "source_authority_policy": "dict",
        "sections": "list",
        "validation_summary": "dict",
    }
    for key, expected in type_expectations.items():
        if key not in data:
            continue
        if key == "format_version" and isinstance(data[key], bool):
            errors.append("type:format_version:expected=str-or-int")
            continue
        valid = (
            isinstance(data[key], str)
            if expected == "str"
            else (
                isinstance(data[key], (str, int))
                if expected == "str-or-int"
                else (
                    isinstance(data[key], dict)
                    if expected == "dict"
                    else isinstance(data[key], list)
                )
            )
        )
        if not valid:
            errors.append(f"type:{key}:expected={expected}")

    if not isinstance(data.get("sections"), list) or not data["sections"]:
        errors.append("sections must be a non-empty list")
    elif not all(isinstance(section, dict) for section in data["sections"]):
        errors.append("sections must contain only JSON objects")

    status = str(data.get("status", "")).strip().lower()
    if status and status not in ALLOWED_STATUSES:
        warnings.append(f"unknown_top_level_status:{status}")
    canonical_id = str(data.get("canonical_id", "")).strip()
    if not canonical_id:
        errors.append("canonical_id must be non-empty")

    stable_ids: dict[str, list[str]] = {}
    confidence_values: list[int] = []
    confidence_format_errors: list[str] = []
    confidence_keys_seen: set[str] = set()
    live_declarations: list[str] = []

    def visit(item: object, key_hint: str = "") -> None:
        if isinstance(item, dict):
            stable_marker = None
            for key in ("stable_id", "source_id", "record_id", "id"):
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    stable_marker = value.strip()
                    break
            if stable_marker:
                status_value = str(item.get("status", "")).strip().lower()
                stable_ids.setdefault(stable_marker, []).append(status_value)

            compact_hint = re.sub(r"[^a-z]", "", key_hint.lower())
            if compact_hint in LIVE_DECLARATION_KEYS:
                if item:
                    live_declarations.append(key_hint)

            for key, value in item.items():
                compact = re.sub(r"[^a-z]", "", str(key).lower())
                if compact in {
                    "knownverified",
                    "inferredobserved",
                    "assumedunverified",
                }:
                    confidence_keys_seen.add(compact)
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        if isinstance(value, float) and not value.is_integer():
                            confidence_format_errors.append(
                                f"confidence_percentage_must_be_integer:{key}"
                            )
                        else:
                            confidence_values.append(int(value))
                    elif isinstance(value, str):
                        match = re.fullmatch(
                            r"\s*(\d+(?:\.\d+)?)\s*%?\s*",
                            value,
                        )
                        if match:
                            numeric = float(match.group(1))
                            if not numeric.is_integer():
                                confidence_format_errors.append(
                                    f"confidence_percentage_must_be_integer:{key}"
                                )
                            else:
                                confidence_values.append(int(numeric))
                        else:
                            confidence_format_errors.append(
                                f"confidence_percentage_must_be_numeric:{key}"
                            )
                    else:
                        confidence_format_errors.append(
                            f"confidence_percentage_must_be_numeric:{key}"
                        )
                if compact in LIVE_DECLARATION_KEYS:
                    if value not in (None, "", [], {}):
                        live_declarations.append(str(key))
                visit(value, str(key))
        elif isinstance(item, list):
            for value in item:
                visit(value, key_hint)
        elif isinstance(item, str) and key_hint:
            compact_hint = re.sub(r"[^a-z]", "", key_hint.lower())
            if compact_hint in LIVE_DECLARATION_KEYS and item.strip():
                live_declarations.append(key_hint)

    visit(data)

    for marker, statuses in stable_ids.items():
        cleaned = [status_value for status_value in statuses if status_value]
        if len(set(cleaned)) > 1:
            errors.append(f"contradictory_status:{marker}")
        if len(statuses) > 1:
            errors.append(f"duplicate_stable_id:{marker}")
        for status_value in cleaned:
            if status_value not in ALLOWED_STATUSES:
                warnings.append(f"unknown_status:{marker}:{status_value}")

    if confidence_keys_seen or confidence_values or confidence_format_errors:
        if len(confidence_values) != 3:
            errors.append("confidence_block_incomplete")
        if len(confidence_values) == 3 and any(
            value < 0 or value > 100 for value in confidence_values
        ):
            errors.append("confidence_percentages_out_of_range")
        if len(confidence_values) == 3 and sum(confidence_values) != 100:
            errors.append("confidence_percentages_do_not_total_100")
    if confidence_format_errors:
        errors.extend(sorted(set(confidence_format_errors)))

    if live_declarations:
        for field in sorted(set(live_declarations)):
            errors.append(f"live_declaration_prohibited:{field}")

    if len(argv) == 3:
        try:
            schema_path = Path(argv[2])
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"invalid_schema:{exc}")
        else:
            errors.extend(validate_schema_subset(data, schema, "$"))

    payload: dict[str, Any] = {
        "status": "PASS" if not errors else "FAIL",
        "errors": errors,
        "warnings": warnings,
        "checks_executed": [
            "required_fields",
            "declared_types",
            "section_shape",
            "stable_id_consistency",
            "confidence_total",
            "live_declaration_isolation",
        ],
        "checks_not_executed": [
            "full_external_schema_semantics",
            "tenant_authorization",
            "live_evidence_retrieval",
        ],
        "semantic_validation": "not_complete",
    }
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
