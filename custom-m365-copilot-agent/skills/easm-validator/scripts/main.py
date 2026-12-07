import json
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
