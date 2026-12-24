"""Deterministic skill discovery and offline evidence-to-validation fixtures."""

import json
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import jsonschema
import pytest
import yaml

import scripts.ci.orchestrator_routing as orchestrator_routing
from aries_serpent_core.skills import assurance
from aries_serpent_core.skills.envelope import ExecutionEnvelope
from aries_serpent_core.skills.models import SkillManifest
from aries_serpent_core.skills.registry import SkillRegistry
from scripts.ci.orchestrator_routing import select_specialist

SHA = "a" * 40
ROOT = Path(assurance.__file__).parent
SKILLS = (
    "rubber_duck_review",
    "adversarial_validation",
    "rubber_duck_adversarial_review",
    "evidence_to_improvement_brief",
    "lane_contract_and_handoff",
    "agent_regression_evaluation",
    "pypi_release_assurance",
)


def validation():
    return {
        "author": "fixture-author",
        "observer": "fixture-validator",
        "base_sha": SHA,
        "run_id": "fixture-run",
        "lane_id": "packaging",
        "required_checks": ["negative", "boundary", "regression", "holdout"],
        "checks": [
            {
                "name": kind,
                "kind": kind,
                "completed": True,
                "command": ["pytest", f"test_{kind}"],
                "returncode": 0,
                "evidence_ref": f"fixture:{kind}",
                "base_sha": SHA,
                "run_id": "fixture-run",
                "lane_id": "packaging",
                "timestamp": "2026-10-31T00:00:00Z",
            }
            for kind in ("negative", "boundary", "regression", "holdout")
        ],
    }


def unified_validation(returncode=0):
    required = ["negative", "boundary", "regression", "holdout"]
    return {
        "author": "fixture-author",
        "observer": "fixture-validator",
        "base_sha": SHA,
        "run_id": "unified-run",
        "lane_id": "rubber-duck",
        "required_checks": required,
        "checks": [
            {
                "name": kind,
                "kind": kind,
                "completed": True,
                "command": ["pytest", f"test_{kind}"],
                "returncode": returncode,
                "evidence_ref": f"fixture:unified:{kind}",
                "base_sha": SHA,
                "run_id": "unified-run",
                "lane_id": "rubber-duck",
                "author": "fixture-author",
                "observer": "fixture-validator",
                "timestamp": "2026-10-31T00:00:00Z",
            }
            for kind in required
        ],
    }


def unified_review_payload(validation=None):
    lane_ids = (
        "policy",
        "security",
        "architecture",
        "adversarial",
        "verification",
        "operations",
        "portability",
        "history",
        "dissent",
    )
    lane_outputs = [
        {
            "lane": lane_id,
            "source": "fixture:source",
            "findings": [
                {
                    "id": "finding",
                    "source_quote": "fixture:source",
                    "normalized": "Fixture review observation",
                    "kind": "observation",
                    "confidence": 0.8,
                    "coverage": [
                        "objective",
                        "assumptions",
                        "dependencies",
                        "evidence",
                        "uncertainty",
                        "adversarial-tests",
                    ],
                    "clearance_conditions": ["reproduce-fixture"],
                }
            ],
        }
        for lane_id in lane_ids
    ]
    return {
        "objective": "Review the supplied fixture safely",
        "acceptance_criteria": ["Contradictions and dissent remain visible"],
        "source": "fixture:source",
        "hypotheses": [
            "The fixture observation supports the proposed conclusion",
            "A competing explanation also fits the fixture",
            "Missing evidence prevents discrimination",
            "A negative or boundary check falsifies the proposal",
        ],
        "assumptions": ["The fixture represents the complete candidate context"],
        "dependencies": ["Independent evidence must precede convergence"],
        "alternative_explanations": ["The observations may support a competing explanation"],
        "reasoning_steps": [
            {
                "id": "step-1",
                "premise": "A supplied fixture is the only candidate evidence",
                "inference": "No conclusion should infer hosted authority",
                "evidence_refs": ["E1"],
                "assumptions": ["The fixture is current"],
                "dependencies": ["Independent validation"],
                "alternatives": ["No change is needed"],
                "observation_confidence": 0.8,
                "inference_confidence": 0.7,
                "falsification_test": "A negative or boundary check fails",
            }
        ],
        "evidence": [
            {
                "id": "E1",
                "source": "fixture:source",
                "source_quote": "fixture:source",
                "normalized": "A supporting fixture observation",
                "kind": "observation",
                "confidence": 0.8,
                "relation": "supports",
                "status": "ACTIVE",
                "coverage": ["evidence"],
                "clearance_conditions": ["reproduce-fixture"],
            }
        ],
        "discriminating_tests": ["negative", "boundary", "regression", "holdout"],
        "clearance_conditions": ["reproduce-fixture"],
        "dissent": ["A separate plausible explanation remains"],
        "uncertainty": ["Independent production evidence is unavailable"],
        "falsification": "A negative or boundary check fails",
        "lane_outputs": lane_outputs,
        "relations": [],
        "validation": validation if validation is not None else unified_validation(),
    }


def brief():
    return {
        "source": "fixture:historical-ci",
        "timestamp": "2026-10-31T00:00:00Z",
        "observed_at": "2026-10-31T00:00:10Z",
        "freshness_seconds": 60,
        "base_sha": SHA,
        "problem": "Repeated package install failure",
        "module": "packages/contracts",
        "hypothesis": "Validate built artifact contents before release",
        "baseline_metric": 1,
        "expected_metric": 0,
        "confidence": 0.8,
        "risk": "low",
        "acceptance_criteria": ["Installed artifact imports offline"],
        "verification_commands": [["pytest", "tests/release/test_publishing_assurance.py"]],
        "lane_id": "packaging",
        "write_paths": ["packages/contracts"],
        "dependencies": [],
        "budget_seconds": 60,
        "stop_condition": "Stop after three non-progressing corrections",
        "falsification": "Artifact imports fail despite content verification",
    }


def contract():
    return {
        "run_id": "fixture-run",
        "base_sha": SHA,
        "lane_id": "packaging",
        "dependencies": [],
        "read_paths": ["packages"],
        "write_paths": ["packages/contracts"],
        "timeout_seconds": 60,
        "cost_budget": 0,
        "evidence_inputs": ["fixture:ci"],
        "acceptance_criteria": ["Independent import test"],
        "output_schema": {"type": "object"},
        "state": "pending",
    }


@pytest.mark.parametrize("skill", SKILLS)
def test_manifests_use_real_registry(skill):
    manifest = SkillManifest.model_validate(
        yaml.safe_load((ROOT / skill / "manifest.yaml").read_text())
    )
    registry = SkillRegistry()
    registered = registry.register(manifest, source_path=str(ROOT / skill / "manifest.yaml"))
    resolved = registry.resolve(manifest.id)
    assert resolved == registered
    module, function = manifest.entrypoint.split(":")
    assert module == "aries_serpent_core.skills.assurance"
    assert callable(getattr(assurance, function))
    for schema in (manifest.io.input_schema, manifest.io.output_schema):
        import json

        jsonschema.Draft7Validator.check_schema(json.loads((ROOT / skill / schema).read_text()))
    assert not manifest.telemetry.emit_jsonl


def test_discovery_and_execution_do_not_turn_unknown_into_pass():
    registry = SkillRegistry()
    assert registry.discover(ROOT / "adversarial_validation") >= 1
    envelope = ExecutionEnvelope(registry=registry)
    result = envelope.run("adversarial.validation", {}, caller_id="fixture-validator")
    assert result.data["status"] == "unknown"


def test_review_has_no_verdict_or_patch():
    result = assurance.rubber_duck_review({"objective": "Prove import safety"})
    assert "status" not in result
    assert result["questions"]
    assert not result["approval_authority"] and not result["patch_authored"]


def test_validation_pass_fail_unknown():
    payload = validation()
    assert assurance.adversarial_validation(payload)["status"] == "pass"
    payload["checks"][0]["returncode"] = 1
    assert assurance.adversarial_validation(payload)["status"] == "fail"
    payload["checks"][0]["completed"] = False
    assert assurance.adversarial_validation(payload)["status"] == "unknown"


def test_partial_or_self_validation_unknown():
    payload = validation()
    payload["observer"] = payload["author"]
    assert assurance.adversarial_validation(payload)["status"] == "unknown"
    payload = validation()
    payload["checks"].pop()
    assert assurance.adversarial_validation(payload)["status"] == "unknown"


@pytest.mark.parametrize(
    ("check_name", "check_kind"),
    [
        ("negative", "boundary"),
        ("holdout", "regression"),
    ],
)
def test_direct_adversarial_validation_requires_name_kind_binding(
    check_name,
    check_kind,
):
    payload = unified_validation()
    check = next(item for item in payload["checks"] if item["name"] == check_name)
    check["kind"] = check_kind
    assert assurance.adversarial_validation(payload)["status"] == "unknown"


def test_unified_review_passes_only_complete_adversarial_evidence():
    result = assurance.rubber_duck_adversarial_review(unified_review_payload())
    assert result["status"] == "pass"
    assert result["convergence"] == "converged_for_authorized_decision"
    assert result["hypothesis_spaces"]
    assert result["reasoning_steps"]
    assert result["adversarial_validation"]["status"] == "pass"
    assert not result["approval_authority"]
    assert not result["execution_authorized"]
    assert not result["patch_authored"]
    assert not result["mutation_authorized"]
    assert not result["publication_authorized"]
    assert not result["authenticated_review"]
    assert not result["production_proof"]


def test_unified_review_failed_check_is_fail():
    result = assurance.rubber_duck_adversarial_review(
        unified_review_payload(unified_validation(returncode=1))
    )
    assert result["status"] == "fail"
    assert result["convergence"] == "stop_safely"


def test_unified_review_missing_evidence_fails_closed():
    result = assurance.rubber_duck_adversarial_review(
        {"objective": "Review a claim without supplying evidence"}
    )
    assert result["status"] == "blocked"
    assert result["convergence"] == "stop_safely"
    assert "evidence" in result["evidence_gaps"]
    assert "candidate-binding" in result["evidence_gaps"]
    assert not result["approval_authority"]
    assert not result["production_proof"]


def test_unified_review_missing_required_lanes_blocks():
    payload = unified_review_payload()
    payload["lane_outputs"] = []
    result = assurance.rubber_duck_adversarial_review(payload)
    assert result["status"] == "blocked"
    assert result["blockers"]
    assert result["convergence"] == "stop_safely"


def test_unified_review_contradictory_evidence_blocks():
    payload = unified_review_payload()
    payload["evidence"][0]["relation"] = "contradicts"
    result = assurance.rubber_duck_adversarial_review(payload)
    assert result["status"] == "blocked"
    assert result["contradictory_evidence"]
    assert result["convergence"] == "stop_safely"
    assert any(
        blocker.get("pending_requirement") == "contradictory-evidence"
        for blocker in result["blockers"]
    )


def test_unified_review_cannot_replace_mandatory_holdout_checks():
    payload = unified_review_payload()
    payload["validation"]["required_checks"] = ["negative", "boundary", "regression"]
    payload["validation"]["checks"] = [
        check for check in payload["validation"]["checks"] if check["name"] != "holdout"
    ]
    result = assurance.rubber_duck_adversarial_review(payload)
    assert result["status"] == "blocked"
    assert result["convergence"] == "stop_safely"
    assert any(
        blocker.get("pending_requirement") == "mandatory-adversarial-checks"
        for blocker in result["blockers"]
    )


def test_unified_review_rejects_holdout_name_kind_mismatch():
    payload = unified_review_payload()
    holdout = next(check for check in payload["validation"]["checks"] if check["name"] == "holdout")
    holdout["kind"] = "regression"

    result = assurance.rubber_duck_adversarial_review(payload)

    assert result["status"] == "blocked"
    assert result["convergence"] == "stop_safely"
    assert any(
        blocker.get("pending_requirement") == "mandatory-adversarial-checks"
        for blocker in result["blockers"]
    )


def test_unified_review_rejects_unbound_source_quotes():
    payload = unified_review_payload()
    payload["lane_outputs"][0]["findings"][0]["source_quote"] = "invented:outside-source"
    payload["lane_outputs"][0]["findings"][0]["normalized"] = "Invented observation"
    result = assurance.rubber_duck_adversarial_review(payload)
    assert result["status"] == "blocked"
    assert any(
        blocker.get("pending_requirement") == "institutional-review-plan"
        for blocker in result["blockers"]
    )


def test_unified_review_rejects_unbound_lane_source():
    payload = unified_review_payload()
    payload["lane_outputs"][0]["source"] = "invented:unrelated-source"
    result = assurance.rubber_duck_adversarial_review(payload)
    assert result["status"] == "blocked"
    assert any(
        blocker.get("pending_requirement") == "institutional-review-plan"
        for blocker in result["blockers"]
    )


def test_unified_review_repeated_cycle_is_irreducible_uncertainty():
    payload = unified_review_payload()
    payload["repeated_cycle"] = True
    payload["new_discriminating_result"] = False
    payload["cycle_count"] = 2
    result = assurance.rubber_duck_adversarial_review(payload)
    assert result["status"] == "inconclusive"
    assert result["irreducible_uncertainty"]
    assert result["convergence"] == "irreducible_uncertainty"


def test_local_reconciler_runner_preserves_irreducible_terminal_values():
    payload = unified_review_payload()
    payload["repeated_cycle"] = True
    payload["new_discriminating_result"] = False
    payload["cycle_count"] = 2
    runner = (
        Path(__file__).resolve().parents[2]
        / ".codex"
        / "agents"
        / "rubber-duck-reconciler"
        / "run.py"
    )
    result = subprocess.run(
        [sys.executable, str(runner), "--payload", json.dumps(payload)],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    safe_output = json.loads(result.stdout)
    assert safe_output["status"] == "inconclusive"
    assert safe_output["convergence"] == "irreducible_uncertainty"


def test_unified_review_cycle_budget_exhaustion_blocks():
    payload = unified_review_payload()
    payload["cycle_count"] = 3
    payload["max_correction_cycles"] = 3
    result = assurance.rubber_duck_adversarial_review(payload)
    assert result["status"] == "blocked"
    assert result["cycle"]["cycle_exhausted"]
    assert result["convergence"] == "stop_safely"


def test_unified_review_schemas_accept_and_validate_bundle():
    manifest = SkillManifest.model_validate(
        yaml.safe_load((ROOT / "rubber_duck_adversarial_review" / "manifest.yaml").read_text())
    )
    registry = SkillRegistry()
    registered = registry.register(
        manifest,
        source_path=str(ROOT / "rubber_duck_adversarial_review" / "manifest.yaml"),
    )
    assert registry.resolve(manifest.id) == registered

    input_schema = json.loads(
        (ROOT / "rubber_duck_adversarial_review" / "schema" / "input.json").read_text()
    )
    output_schema = json.loads(
        (ROOT / "rubber_duck_adversarial_review" / "schema" / "output.json").read_text()
    )
    jsonschema.Draft7Validator.check_schema(input_schema)
    jsonschema.Draft7Validator.check_schema(output_schema)

    payload = unified_review_payload()
    jsonschema.Draft7Validator(input_schema).validate(payload)
    result = assurance.rubber_duck_adversarial_review(payload)
    jsonschema.Draft7Validator(output_schema).validate(result)

    incomplete_payload = deepcopy(payload)
    incomplete_payload["required_checks"] = ["negative", "boundary", "regression"]
    incomplete_payload["validation"]["required_checks"] = [
        "negative",
        "boundary",
        "regression",
    ]
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.Draft7Validator(input_schema).validate(incomplete_payload)


def test_local_reconciler_profile_is_read_only():
    repo = Path(__file__).resolve().parents[2]
    profile_path = repo / ".codex" / "agents" / "rubber-duck-reconciler" / "agent.yaml"
    profile = yaml.safe_load(profile_path.read_text())
    assert profile["id"] == "rubber-duck-reconciler"
    assert set(profile["tools"]) <= {"read", "search"}
    assert profile["authority"] == "none"
    assert profile["execution"]["read_only"] is True
    assert profile["execution"]["may_execute_code"] is False
    assert profile["execution"]["may_apply_patches"] is False
    assert profile["execution"]["may_authorize_changes"] is False
    assert profile["execution"]["may_approve_deployments"] is False
    assert profile["execution"]["may_claim_production_proof"] is False
    assert profile["skills"][0]["id"] == "rubber.duck.adversarial.review"


def test_orchestrator_routes_rubber_duck_requests_locally():
    assert (
        select_specialist("perform parallel hypothesis and adversarial reasoning review")
        == "rubber-duck-reconciler"
    )


def test_orchestrator_rubber_duck_top_k_cardinality():
    selected = select_specialist(
        "perform parallel hypothesis and adversarial reasoning review",
        top_k=3,
    )
    selected_ids = selected.splitlines()
    assert "rubber-duck-reconciler" in selected_ids
    assert len(selected_ids) <= 3
    assert len(selected_ids) == len(set(selected_ids))


def test_orchestrator_exact_reconciler_id_has_priority():
    assert (
        select_specialist("handle rubber-duck-reconciler review request")
        == "rubber-duck-reconciler"
    )


def test_local_github_pr_adversarial_reviewer_profile_is_read_only():
    repo = Path(__file__).resolve().parents[2]
    profile_path = repo / ".codex" / "agents" / "github-pr-adversarial-reviewer" / "agent.yaml"
    profile = yaml.safe_load(profile_path.read_text())
    assert profile["id"] == "github-pr-adversarial-reviewer"
    assert set(profile["tools"]) <= {"read", "search"}
    assert profile["authority"] == "none"
    assert profile["execution"]["read_only"] is True
    assert profile["execution"]["may_publish_review"] is False
    assert profile["execution"]["may_mutate_pr"] is False
    assert profile["execution"]["may_merge"] is False
    assert profile["execution"]["may_deploy"] is False
    assert profile["execution"]["may_mutate_tenant"] is False
    assert profile["skills"][0]["id"] == "rubber.duck.adversarial.review"


def test_orchestrator_exact_github_pr_reviewer_id_has_priority():
    assert (
        select_specialist("handle github-pr-adversarial-reviewer for PR 5917")
        == "github-pr-adversarial-reviewer"
    )


@pytest.mark.parametrize(
    "task",
    [
        "perform adversarial pull request review",
        "run a github pr adversarial review",
        "review pull request 5917",
    ],
)
def test_orchestrator_explicit_github_pr_review_routes_to_reviewer(task):
    assert select_specialist(task, top_k=1) == "github-pr-adversarial-reviewer"


def test_orchestrator_generic_review_words_do_not_route_to_github_pr_reviewer():
    assert select_specialist("review failing CI tests", top_k=1) != "github-pr-adversarial-reviewer"
    assert select_specialist("review security alert", top_k=1) != "github-pr-adversarial-reviewer"


def test_orchestrator_exact_maintainer_id_has_priority():
    assert (
        select_specialist("handle m365-copilot-agent-maintainer and reconciler review")
        == "m365-copilot-agent-maintainer"
    )


def test_orchestrator_maintenance_reconciler_id_routes_to_maintainer():
    assert (
        select_specialist("maintain rubber-duck-reconciler package")
        == "m365-copilot-agent-maintainer"
    )


def test_orchestrator_maintenance_handoff_can_select_maintainer():
    selected = select_specialist(
        "maintain m365-copilot-agent-maintainer and patch routing",
        top_k=1,
    )
    assert selected == "m365-copilot-agent-maintainer"


@pytest.mark.parametrize(
    "task",
    [
        "update m365-copilot-agent-maintainer routing",
        "edit rubber-duck-reconciler package",
        "change Power Automate package validation",
        "maintenance rubber-duck-reconciler package",
        "maintaining m365-copilot-agent-maintainer routing",
    ],
)
def test_orchestrator_maintenance_verbs_route_to_maintainer(task):
    assert select_specialist(task, top_k=1) == "m365-copilot-agent-maintainer"


def test_orchestrator_generic_fix_does_not_route_to_m365_maintainer():
    selected = select_specialist(
        "fix failing CI tests and diagnose import errors",
        top_k=1,
    )
    assert selected != "m365-copilot-agent-maintainer"


def test_orchestrator_standalone_context_is_not_generic_m365_context():
    selected = select_specialist(
        "fix standalone CI deployment",
        top_k=1,
    )
    assert selected != "m365-copilot-agent-maintainer"


def test_orchestrator_m365_substring_does_not_create_context():
    selected = select_specialist(
        "fix im365 deployment",
        top_k=1,
    )
    assert selected != "m365-copilot-agent-maintainer"


@pytest.mark.parametrize(
    "task",
    [
        "review failing CI tests",
        "review security alert",
        "review pull request",
    ],
)
def test_orchestrator_generic_review_words_do_not_route_to_reconciler(task):
    assert select_specialist(task, top_k=1) != "rubber-duck-reconciler"


@pytest.mark.parametrize(
    "task",
    [
        "perform adversarial review of failing CI tests",
        "reconcile contradictory evidence and conflicting hypotheses",
    ],
)
def test_orchestrator_explicit_reconciler_intent_routes_to_reconciler(task):
    assert select_specialist(task, top_k=1) == "rubber-duck-reconciler"


def test_orchestrator_exact_agent_id_substring_is_not_matched():
    assert not orchestrator_routing._contains_exact_agent_id(
        "codebase-qa-walkthrough-agent",
        "qa-walkthrough-agent",
    )
    assert orchestrator_routing._contains_exact_agent_id(
        "handle qa walkthrough agent review",
        "qa-walkthrough-agent",
    )
    assert not orchestrator_routing._contains_exact_agent_id(
        "prefix_rubber-duck-reconciler_suffix",
        "rubber-duck-reconciler",
    )
    assert not orchestrator_routing._contains_exact_agent_id(
        "prefix_rubber_duck_reconciler_suffix",
        "rubber-duck-reconciler",
    )
    assert not orchestrator_routing._contains_exact_agent_id(
        "prefix-rubber duck reconciler-suffix",
        "rubber-duck-reconciler",
    )


def test_orchestrator_does_not_restore_inactive_registered_reconciler(tmp_path, monkeypatch):
    registry = tmp_path / "AGENT_REGISTRY.yaml"
    registry.write_text(
        yaml.safe_dump(
            {
                "agents": [
                    {
                        "id": "rubber-duck-reconciler",
                        "status": "inactive",
                        "capability_tags": ["rubber-duck", "adversarial"],
                        "capabilities": ["parallel_hypothesis_review"],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(orchestrator_routing, "REGISTRY_PATH", registry)
    assert all(
        agent["id"] != "rubber-duck-reconciler" for agent in orchestrator_routing._load_registry()
    )
    assert (
        orchestrator_routing.select_specialist(
            "perform parallel hypothesis and adversarial reasoning review"
        )
        != "rubber-duck-reconciler"
    )


def test_offline_signal_brief_review_validation_bundle(monkeypatch):
    import socket

    monkeypatch.setattr(
        socket,
        "socket",
        lambda *args, **kwargs: pytest.fail("offline fixture must not access network"),
    )
    first = assurance.evidence_to_improvement_brief(brief())
    assert first == assurance.evidence_to_improvement_brief(brief())
    review = assurance.rubber_duck_review(
        {**first["brief"], "objective": first["brief"]["problem"]}
    )
    result = assurance.adversarial_validation(validation())
    bundle = {"proposal": first, "review": review, "validation": result, "fixture_only": True}
    import json

    assert json.loads(json.dumps(bundle, sort_keys=True))["validation"]["status"] == "pass"
    assert not first["execution_authorized"]


def test_stale_and_session_tips_not_actionable():
    payload = brief()
    payload["observed_at"] = "2026-11-01T00:00:00Z"
    assert assurance.evidence_to_improvement_brief(payload)["status"] == "unknown"
    payload = brief()
    payload["category"] = "session-productivity"
    assert assurance.evidence_to_improvement_brief(payload)["status"] == "signal-only"


def test_proposal_identity_is_stable_across_fresh_reassessment():
    payload = brief()
    first = assurance.evidence_to_improvement_brief(payload)
    payload["observed_at"] = "2026-10-31T00:00:20Z"
    second = assurance.evidence_to_improvement_brief(payload)
    assert first["proposal_id"] == second["proposal_id"]
    assert first["brief"]["observed_at"] != second["brief"]["observed_at"]


def test_handoff_scope_and_identity():
    item = contract()
    handoff = {
        "run_id": item["run_id"],
        "base_sha": SHA,
        "lane_id": "packaging",
        "state": "passed",
        "changed_paths": ["packages/contracts/src/fix.py"],
        "validation": validation(),
        "metrics": {},
        "risks": [],
        "unresolved_questions": [],
        "artifact_refs": ["fixture:result"],
    }
    assert (
        assurance.lane_contract_and_handoff({"contract": item, "handoff": handoff})["execution"]
        == "human-mediated"
    )
    for path in ("other/fix.py", "packages/contracts/../../secret", "/etc/passwd"):
        invalid = deepcopy(handoff)
        invalid["changed_paths"] = [path]
        with pytest.raises(ValueError):
            assurance.lane_contract_and_handoff({"contract": item, "handoff": invalid})
    handoff["base_sha"] = "b" * 40
    with pytest.raises(ValueError, match="identity"):
        assurance.lane_contract_and_handoff({"contract": item, "handoff": handoff})


def test_unvalidated_passed_handoff_rejected():
    item = contract()
    handoff = {
        "run_id": item["run_id"],
        "base_sha": SHA,
        "lane_id": "packaging",
        "state": "passed",
        "changed_paths": [],
        "validation": {
            "run_id": item["run_id"],
            "base_sha": SHA,
            "lane_id": item["lane_id"],
        },
        "metrics": {},
        "risks": [],
        "unresolved_questions": [],
        "artifact_refs": [],
    }
    with pytest.raises(ValueError, match="independent evidence"):
        assurance.lane_contract_and_handoff({"contract": item, "handoff": handoff})


def test_replay_tracks_holdout_regressions_and_cost():
    cases = [
        {
            "id": "ci",
            "holdout": False,
            "expected": "pass",
            "baseline": "pass",
            "actual": "fail",
            "human_interventions": 1,
            "runtime_seconds": 2,
            "cost": 0.01,
            "evidence_ref": "fixture:ci",
        },
        {
            "id": "package",
            "holdout": True,
            "expected": "fail",
            "baseline": "fail",
            "actual": "pass",
            "human_interventions": 0,
            "runtime_seconds": 1,
            "cost": 0.02,
            "evidence_ref": "fixture:package",
        },
    ]
    result = assurance.agent_regression_evaluation({"cases": cases})
    assert result["status"] == "fail"
    assert result["metrics"]["regressions"] == 2
    assert result["metrics"]["false_positives"] == 1
    assert result["metrics"]["runtime_seconds"] == 3
    assert assurance.agent_regression_evaluation({"cases": []})["status"] == "unknown"


def test_release_partial_checks_stay_unknown():
    result = assurance.pypi_release_assurance(validation())
    assert result["status"] == "unknown"
    assert not result["publication_authorized"]
    assert result["trusted_publisher"] == "unverified"
