import hashlib
import json
import sys
from pathlib import Path

source = Path(sys.argv[1])
destination = Path(sys.argv[2])
data = json.loads(source.read_text(encoding="utf-8"))
out = {
    "canonical_id": data.get("canonical_id"),
    "format_version": data.get("format_version"),
    "status": data.get("status"),
    "execution_profile": data.get("execution_profile"),
    "startup_protocol": data.get("copilot_startup_protocol"),
    "response_contract": data.get("response_contract"),
    "source_authority_policy": data.get("source_authority_policy"),
    "validation_summary": data.get("validation_summary"),
    "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
}
destination.write_text(
    json.dumps(out, indent=2, ensure_ascii=False),
    encoding="utf-8",
)
print(
    json.dumps(
        {
            "ok": True,
            "output": str(destination),
            "source_sha256": out["source_sha256"],
        }
    )
)
