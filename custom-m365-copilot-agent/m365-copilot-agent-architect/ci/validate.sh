#!/usr/bin/env sh
set -eu

python3 -m compileall -q tools tests
python3 -m pytest -q
python3 tools/build_package.py
python3 tools/validate_package.py appPackage/build/m365-copilot-agent-architect.zip
