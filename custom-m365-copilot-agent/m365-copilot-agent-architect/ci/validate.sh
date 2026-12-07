#!/usr/bin/env sh
set -eu

python3 -m compileall -q tools tests
python3 -m pytest -q
python3 -m pytest -q ../tests/test_state_bundle.py
python3 tools/build_package.py
python3 ../tools/build_skill_packages.py build --source ../skills --output ../dist/skills
python3 ../tools/validate_skill_packages.py ../skills --zip-root ../dist/skills
python3 tools/validate_package.py appPackage/build/m365-copilot-agent-architect.zip
python3 -m zipfile -t appPackage/build/m365-copilot-agent-architect.zip
python3 -m zipfile -t dist/manifest-author.skill.zip
