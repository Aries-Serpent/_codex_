#!/usr/bin/env sh
set -eu

PROJECT_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$PROJECT_ROOT"
export PYTHONDONTWRITEBYTECODE=1
TMP_PARENT="$PROJECT_ROOT/.ci-tmp"
mkdir -p "$TMP_PARENT"
TMP_ROOT=$(mktemp -d "$TMP_PARENT/run.XXXXXX")
cleanup() {
    rm -rf -- "$TMP_ROOT"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
export TMPDIR="$TMP_ROOT"
export PYTHONPYCACHEPREFIX="$TMP_ROOT/pycache"

python3 - <<'PY'
from pathlib import Path
import sys

project = Path.cwd()
sys.path.insert(0, str(project / "tools"))
from build_package import build_app_package, build_standalone_skill

app_output = project / "appPackage/build/power-automate-d365-flow-expert.zip"
skill_output = project / "dist/power-automate-d365-flow-expert.skill.zip"
if not app_output.is_file():
    build_app_package(project / "appPackage", app_output)
if not skill_output.is_file():
    build_standalone_skill(
        project / "appPackage/agents/skills/zip-solution-inspector",
        skill_output,
    )
PY

python3 -m compileall -q tools tests
python3 -m pytest -q
python3 -m pytest -q ../tests/test_state_bundle.py
python3 - <<'PY'
import sys
import tempfile
from pathlib import Path

project = Path.cwd()
sys.path.insert(0, str(project / "tools"))
from build_package import build_app_package, build_standalone_skill

with tempfile.TemporaryDirectory() as temp:
    temp_root = Path(temp)
    rebuilt_app = build_app_package(
        project / "appPackage",
        temp_root / "power-automate-d365-flow-expert.zip",
    )
    rebuilt_skill = build_standalone_skill(
        project / "appPackage/agents/skills/zip-solution-inspector",
        temp_root / "power-automate-d365-flow-expert.skill.zip",
    )
    checked_app = (
        project / "appPackage/build/power-automate-d365-flow-expert.zip"
    )
    checked_skill = project / "dist/power-automate-d365-flow-expert.skill.zip"
    if checked_app.read_bytes() != Path(rebuilt_app["output"]).read_bytes():
        raise SystemExit("Power Automate app ZIP drift: rebuild differs from checked-in artifact")
    if checked_skill.read_bytes() != Path(rebuilt_skill["output"]).read_bytes():
        raise SystemExit("Power Automate skill ZIP drift: rebuild differs from checked-in artifact")
PY
python3 ../tools/build_skill_packages.py build --source ../skills --output ../dist/skills
python3 ../tools/validate_skill_packages.py ../skills --zip-root ../dist/skills
python3 tools/resolve_manifest_paths.py appPackage --check
python3 tools/validate_package.py appPackage/build/power-automate-d365-flow-expert.zip
python3 -m zipfile -t appPackage/build/power-automate-d365-flow-expert.zip
python3 -m zipfile -t dist/power-automate-d365-flow-expert.skill.zip
