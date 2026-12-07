#!/bin/sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)

cd "$ROOT"
python3 -m compileall -q tools tests
python3 -m pytest -q tests/test_skill_packages.py tests/test_state_bundle.py
python3 tools/build_skill_packages.py build --source skills --output dist/skills
python3 tools/validate_skill_packages.py skills --zip-root dist/skills

cd "$ROOT/m365-copilot-agent-architect"
python3 tools/build_package.py
python3 tools/validate_package.py appPackage/build/m365-copilot-agent-architect.zip

cd "$ROOT/power-automate-d365-flow-expert"
python3 tools/build_package.py
python3 tools/resolve_manifest_paths.py appPackage --check
python3 tools/validate_package.py appPackage/build/power-automate-d365-flow-expert.zip
