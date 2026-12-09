#!/bin/sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)

cd "$ROOT"
export PYTHONDONTWRITEBYTECODE=1
TMP_PARENT="$ROOT/.ci-tmp"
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
python3 -m compileall -q tools tests \
  m365-copilot-agent-architect/tools m365-copilot-agent-architect/tests \
  power-automate-d365-flow-expert/tools power-automate-d365-flow-expert/tests \
  skills m365-copilot-agent-architect/appPackage/agents/skills \
  power-automate-d365-flow-expert/appPackage/agents/skills
python3 - <<'PY'
from pathlib import Path

from tools.build_skill_packages import build_skill_package, discover_skill_sources

source_root = Path("skills").resolve()
output_root = Path("dist/skills").resolve()
for source in discover_skill_sources(source_root):
    from tools.build_skill_packages import validate_skill_source

    name = str(validate_skill_source(source)["name"])
    output = output_root / f"{name}.skill.zip"
    if not output.is_file():
        build_skill_package(source, output)
PY
python3 -m pytest -q tests/test_skill_packages.py tests/test_state_bundle.py
python3 tools/validate_skill_packages.py skills --zip-root dist/skills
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
python3 - <<'PY'
from pathlib import Path

from tools.build_package import build_package, build_standalone_skill

project = Path.cwd()
checked_app = project / "appPackage" / "build" / "m365-copilot-agent-architect.zip"
checked_skill = project / "dist" / "manifest-author.skill.zip"
if not checked_app.is_file():
    build_package(project / "appPackage", checked_app)
if not checked_skill.is_file():
    build_standalone_skill(
        project / "appPackage" / "agents" / "skills" / "manifest-author",
        checked_skill,
    )
PY
python3 -m pytest -q
python3 - <<'PY'
import sys
import tempfile
from pathlib import Path

project = Path.cwd()
sys.path.insert(0, str(project / "tools"))
sys.path.insert(0, str(project.parent / "tools"))
from build_package import build_package, build_standalone_skill

with tempfile.TemporaryDirectory() as temp:
    temp_root = Path(temp)
    app = build_package(project / "appPackage", temp_root / "app.zip")
    checked_app = project / "appPackage" / "build" / "m365-copilot-agent-architect.zip"
    if checked_app.read_bytes() != Path(app["output"]).read_bytes():
        raise SystemExit("Architect app ZIP drift: rebuild differs from checked-in artifact")
    skill = build_standalone_skill(
        project / "appPackage" / "agents" / "skills" / "manifest-author",
        temp_root / "manifest-author.skill.zip",
    )
    checked_skill = project / "dist" / "manifest-author.skill.zip"
    if checked_skill.read_bytes() != Path(skill["output"]).read_bytes():
        raise SystemExit("Architect skill ZIP drift: rebuild differs from checked-in artifact")
PY
python3 tools/build_package.py
python3 tools/validate_package.py appPackage/build/m365-copilot-agent-architect.zip
python3 -m zipfile -t appPackage/build/m365-copilot-agent-architect.zip
python3 -m zipfile -t dist/manifest-author.skill.zip

cd "$ROOT/power-automate-d365-flow-expert"
python3 - <<'PY'
from pathlib import Path

from tools.build_package import build_app_package, build_standalone_skill

project = Path.cwd()
checked_app = project / "appPackage" / "build" / "power-automate-d365-flow-expert.zip"
checked_skill = project / "dist" / "power-automate-d365-flow-expert.skill.zip"
if not checked_app.is_file():
    build_app_package(project / "appPackage", checked_app)
if not checked_skill.is_file():
    build_standalone_skill(
        project / "appPackage" / "agents" / "skills" / "zip-solution-inspector",
        checked_skill,
    )
PY
python3 -m pytest -q
python3 - <<'PY'
import sys
import tempfile
from pathlib import Path

project = Path.cwd()
sys.path.insert(0, str(project / "tools"))
sys.path.insert(0, str(project.parent / "tools"))
from build_package import build_app_package, build_standalone_skill

with tempfile.TemporaryDirectory() as temp:
    temp_root = Path(temp)
    app = build_app_package(project / "appPackage", temp_root / "app.zip")
    checked_app = project / "appPackage" / "build" / "power-automate-d365-flow-expert.zip"
    if checked_app.read_bytes() != Path(app["output"]).read_bytes():
        raise SystemExit("Power Automate app ZIP drift: rebuild differs from checked-in artifact")
    skill = build_standalone_skill(
        project / "appPackage" / "agents" / "skills" / "zip-solution-inspector",
        temp_root / "power-automate-d365-flow-expert.skill.zip",
    )
    checked_skill = project / "dist" / "power-automate-d365-flow-expert.skill.zip"
    if checked_skill.read_bytes() != Path(skill["output"]).read_bytes():
        raise SystemExit("Power Automate skill ZIP drift: rebuild differs from checked-in artifact")
PY
python3 tools/build_package.py
python3 tools/resolve_manifest_paths.py appPackage --check
python3 tools/validate_package.py appPackage/build/power-automate-d365-flow-expert.zip
python3 -m zipfile -t appPackage/build/power-automate-d365-flow-expert.zip
python3 -m zipfile -t dist/power-automate-d365-flow-expert.skill.zip
