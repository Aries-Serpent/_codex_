import json
import re
import sys
from pathlib import Path

data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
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
if not isinstance(data.get("sections"), list) or not data.get("sections"):
    errors.append("sections must be a non-empty list")

stable_ids: dict[str, list[str]] = {}
confidence_values: list[int] = []


def visit(item: object) -> None:
    if isinstance(item, dict):
        stable_marker = None
        for key in ("stable_id", "source_id", "record_id", "id"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                stable_marker = value.strip()
                break
        if stable_marker:
            status = str(item.get("status", "")).strip().lower()
            stable_ids.setdefault(stable_marker, []).append(status)

        for key, value in item.items():
            compact = re.sub(r"[^a-z]", "", str(key).lower())
            if compact in {
                "knownverified",
                "inferredobserved",
                "assumedunverified",
            }:
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    confidence_values.append(int(value))
                elif isinstance(value, str):
                    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*%?\s*", value)
                    if match:
                        confidence_values.append(int(float(match.group(1))))
            visit(value)
    elif isinstance(item, list):
        for value in item:
            visit(value)


visit(data)

for marker, statuses in stable_ids.items():
    cleaned = [status for status in statuses if status]
    if len(set(cleaned)) > 1:
        errors.append(f"contradictory_status:{marker}")
    if len(statuses) > 1:
        errors.append(f"duplicate_stable_id:{marker}")

if confidence_values:
    if len(confidence_values) != 3:
        errors.append("confidence_block_incomplete")
    elif sum(confidence_values) != 100:
        errors.append("confidence_percentages_do_not_total_100")
print(
    json.dumps(
        {
            "status": "PASS" if not errors else "FAIL",
            "errors": errors,
            "warnings": warnings,
            "semantic_validation": "not_complete",
        },
        indent=2,
    )
)
sys.exit(1 if errors else 0)
