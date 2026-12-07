#!/usr/bin/env sh
set -eu

python3 -m compileall -q tools tests
python3 -m pytest -q
python3 -m pytest -q ../tests/test_state_bundle.py
python3 tools/build_package.py
python3 ../tools/build_skill_packages.py build --source ../skills --output ../dist/skills
python3 ../tools/validate_skill_packages.py ../skills --zip-root ../dist/skills
python3 tools/resolve_manifest_paths.py appPackage --check
python3 tools/validate_package.py appPackage/build/power-automate-d365-flow-expert.zip
python3 -m zipfile -t appPackage/build/power-automate-d365-flow-expert.zip
python3 -m zipfile -t dist/power-automate-d365-flow-expert.skill.zip
