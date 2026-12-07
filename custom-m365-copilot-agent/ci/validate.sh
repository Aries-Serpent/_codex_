#!/bin/sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)

cd "$ROOT"
find "$ROOT" -type d -name __pycache__ -prune -exec rm -rf {} +
find "$ROOT" -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete
python3 -m compileall -q tools tests
python3 -m pytest -q tests/test_skill_packages.py tests/test_state_bundle.py
python3 tools/build_skill_packages.py build --source skills --output dist/skills
python3 tools/validate_skill_packages.py skills --zip-root dist/skills
for skill_zip in dist/skills/*.skill.zip; do
    python3 -m zipfile -t "$skill_zip"
done
python3 - <<'PY'
import json
from pathlib import Path
for path in sorted(Path(".").rglob("*.json")):
    json.loads(path.read_text(encoding="utf-8"))
print("JSON syntax passed")
PY

cd "$ROOT/m365-copilot-agent-architect"
python3 -m pytest -q
python3 tools/build_package.py
python3 tools/validate_package.py appPackage/build/m365-copilot-agent-architect.zip
python3 -m zipfile -t appPackage/build/m365-copilot-agent-architect.zip
python3 -m zipfile -t dist/manifest-author.skill.zip

cd "$ROOT/power-automate-d365-flow-expert"
python3 -m pytest -q
python3 tools/build_package.py
python3 tools/resolve_manifest_paths.py appPackage --check
python3 tools/validate_package.py appPackage/build/power-automate-d365-flow-expert.zip
python3 -m zipfile -t appPackage/build/power-automate-d365-flow-expert.zip
python3 -m zipfile -t dist/power-automate-d365-flow-expert.skill.zip

cd "$ROOT"
find "$ROOT" -type d -name __pycache__ -prune -exec rm -rf {} +
find "$ROOT" -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete
