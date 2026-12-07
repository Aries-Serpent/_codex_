import hashlib
import json
import sys
from pathlib import Path
from typing import Any

source = Path(sys.argv[1])
destination = Path(sys.argv[2])
data = json.loads(source.read_text(encoding="utf-8"))
objective = str(
    data.get("objective") or data.get("controlling_objective") or "Compile objective-scoped context"
)
scope = str(data.get("scope") or data.get("objective_scope") or "all")


def is_superseded(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    status = str(value.get("status", "")).strip().lower()
    if status in {"superseded", "obsolete", "replaced"}:
        return True
    return bool(value.get("superseded", False))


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

    visit(data)
    unique: dict[str, dict[str, Any]] = {}
    for record in records:
        marker = str(
            record.get("canonical_id")
            or record.get("source_id")
            or record.get("stable_id")
            or record.get("record_id")
            or record.get("id")
            or record.get("name")
            or json.dumps(record, sort_keys=True)
        )
        unique[marker] = record
    return list(unique.values())


records = collect_records(data)


def is_scope_applicable(record: dict[str, Any]) -> bool:
    requested = scope.strip().lower()
    if not requested or requested == "all":
        return True
    record_scope = (
        record.get("objective_scope") or record.get("scope") or record.get("environment") or ""
    )
    if isinstance(record_scope, list):
        normalized = {str(value).strip().lower() for value in record_scope if str(value).strip()}
        return not normalized or requested in normalized or "*" in normalized
    if isinstance(record_scope, str):
        normalized = record_scope.strip().lower()
        return not normalized or normalized == "*" or requested in normalized
    return True


included = [
    record for record in records if not is_superseded(record) and is_scope_applicable(record)
]
excluded = [record for record in records if is_superseded(record)]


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


included_ids = [stable_id(record) for record in included]
excluded_ids = [stable_id(record) for record in excluded]
unresolved_conflicts = [
    stable_id(record)
    for record in records
    if str(record.get("status", "")).strip().lower()
    in {
        "unresolved",
        "conflict",
        "controlling_conflict",
    }
]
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
    "included_ids": included_ids,
    "excluded_superseded_ids": excluded_ids,
    "unresolved_conflicts": unresolved_conflicts,
    "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
}
destination.write_text(
    json.dumps(out, indent=2, ensure_ascii=False),
    encoding="utf-8",
)
markdown_destination = destination.with_suffix(".md")
markdown_lines = [
    "# EASM Context Packet",
    "",
    f"Objective: {objective}",
    f"Scope: {scope}",
    "",
    "## Included IDs",
]
markdown_lines.extend([f"- `{identifier}`" for identifier in included_ids] or ["- None"])
markdown_lines.extend(["", "## Excluded Superseded IDs"])
markdown_lines.extend([f"- `{identifier}`" for identifier in excluded_ids] or ["- None"])
markdown_lines.extend(["", "## Unresolved Conflicts"])
markdown_lines.extend([f"- `{identifier}`" for identifier in unresolved_conflicts] or ["- None"])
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
        }
    )
)
