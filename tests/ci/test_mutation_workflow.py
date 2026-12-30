"""Owner-dispatched Gap 22 mutation workflow contract."""

from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "mutation-testing.yml"


def _load_workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _triggers(workflow: dict) -> dict:
    if "on" in workflow:
        return workflow["on"]
    return workflow[True]


def test_workflow_loader_accepts_yaml_1_1_on_key() -> None:
    workflow = yaml.safe_load("on:\n  workflow_dispatch: {}\n")
    assert _triggers(workflow) == {"workflow_dispatch": {}}


def test_mutation_workflow_is_owner_dispatched_only() -> None:
    workflow = _load_workflow()
    triggers = _triggers(workflow)

    assert set(triggers) == {"workflow_dispatch"}
    assert "threshold" in triggers["workflow_dispatch"]["inputs"]


def test_mutation_workflow_requires_real_torch_and_mutmut() -> None:
    workflow = _load_workflow()
    steps = workflow["jobs"]["mutation-testing"]["steps"]
    setup = next(step for step in steps if step.get("name") == "Set up Python and real Torch")
    text = "\n".join(str(step) for step in steps)

    assert setup["with"]["install-torch"] is True
    assert "mutmut==3.5.0" in text
    run_mutmut = next(step for step in steps if step.get("name") == "Run mutmut")
    assert "-m mutmut run" in run_mutmut["run"]
    assert "-m mutmut results" in run_mutmut["run"]


def test_mutation_workflow_enforces_threshold_and_artifact() -> None:
    workflow = _load_workflow()
    job = workflow["jobs"]["mutation-testing"]
    text = "\n".join(str(step) for step in job["steps"])

    assert "MUTATION_THRESHOLD" in text
    assert "Mutation score" in text
    assert "math.isfinite(threshold)" in text
    assert "0.0 <= threshold <= 100.0" in text
    assert "mutation-report-${{ github.run_id }}" in text
    artifact = next(step for step in job["steps"] if step.get("name") == "Upload mutation report")
    assert artifact["with"]["retention-days"] == 90


def test_mutation_workflow_has_read_only_permissions() -> None:
    workflow = _load_workflow()

    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["jobs"]["mutation-testing"]["permissions"] == {"contents": "read"}
