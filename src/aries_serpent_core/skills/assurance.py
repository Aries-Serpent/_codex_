"""Read-only evidence skills: supplied observations are not execution authority.

These deterministic handlers assess fixture or caller-supplied evidence. They
do not execute commands, author patches, invoke agents, approve, or publish.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import math
import re
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, TypeGuard

import jsonschema

from .retained_evidence import read_retained_execution

_SCHEMA_ROOT = Path(__file__).parent / "assurance_schema"
MANDATORY_RUBBER_DUCK_CHECKS = ("negative", "boundary", "regression", "holdout")


def _nonempty_text(value: Any) -> TypeGuard[str]:
    return isinstance(value, str) and bool(value.strip())


def _finite_number(value: Any) -> bool:
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _valid_timestamp(value: Any) -> bool:
    if not _nonempty_text(value):
        return False
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).utcoffset() is not None
    except (ValueError, TypeError, OverflowError):
        return False


def _valid_command(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(_nonempty_text(arg) for arg in value)


def _required_check_is_bound(checks: list[Any], name: str) -> bool:
    """Require one distinct check whose name and kind both identify the requirement."""
    matches = [
        check
        for check in checks
        if isinstance(check, dict) and check.get("name") == name and check.get("kind") == name
    ]
    return len(matches) == 1


def _valid_observation_times(observation: dict[str, Any]) -> bool:
    keys = ("timestamp", "observed_at", "started_at", "completed_at")
    if not all(_valid_timestamp(observation[key]) for key in keys if key in observation):
        return False
    times = {
        key: datetime.fromisoformat(observation[key].replace("Z", "+00:00"))
        for key in keys
        if key in observation
    }
    for start, end in (("timestamp", "observed_at"), ("started_at", "completed_at")):
        if start in times and end in times and times[end] < times[start]:
            return False
    if "freshness_seconds" in observation:
        freshness = observation["freshness_seconds"]
        if not _finite_number(freshness) or freshness < 0:
            return False
        if "timestamp" not in times or "observed_at" not in times:
            return False
        if (times["observed_at"] - times["timestamp"]).total_seconds() > freshness:
            return False
    return True


def _retained(payload: dict[str, Any]) -> dict[str, Any] | None:
    if "retained_evidence" not in payload:
        return None
    evidence = payload["retained_evidence"]
    if not isinstance(evidence, dict) or not isinstance(evidence.get("repo_path"), (str, Path)):
        return {"status": "unknown", "reason": "retained artifact identity required"}
    result = read_retained_execution(evidence["repo_path"], evidence.get("outcome"))
    if result["status"] == "pass" and any(
        key in payload and payload[key] != result[key]
        for key in ("base_sha", "patch_hash", "attempt_id", "event_id")
    ):
        return {**result, "status": "unknown", "reason": "payload/retained identity mismatch"}
    return result


def _retained_observations(
    retained: dict[str, Any], observations: list[dict[str, Any]], *, replay: bool = False
) -> bool:
    gates = {log["name"]: log for log in retained["gate_logs"]}
    baseline = {log["name"]: log for log in retained["baseline_gate_logs"]}
    used = set()
    commands = set()
    for item in observations:
        name = item.get("gate_name")
        if not isinstance(name, str) or name in used or name not in gates:
            return False
        gate = gates[name]
        if item.get("evidence_ref") != gate["output_path"] or item.get("command") != list(
            gate["command"]
        ):
            return False
        if replay:
            before = baseline.get(name)
            if (
                before is None
                or item.get("baseline") != ("pass" if before["returncode"] == 0 else "fail")
                or item.get("actual") != ("pass" if gate["returncode"] == 0 else "fail")
                or tuple(gate["command"]) in commands
            ):
                return False
            commands.add(tuple(gate["command"]))
        elif item.get("returncode") != gate["returncode"]:
            return False
        used.add(name)
    return True


def rubber_duck_review(payload: dict[str, Any]) -> dict[str, Any]:
    """Return questions and risks, never a success verdict."""
    criteria = payload.get("acceptance_criteria", [])
    questions = [
        "What independent evidence would falsify the objective?",
        "Which dependencies must finish before implementation or integration?",
        "Which data/control-flow boundaries could invalidate the assumptions?",
        "Is there a simpler alternative with fewer authority or dependency risks?",
    ]
    for key in ("objective", "acceptance_criteria", "evidence", "dependencies", "falsification"):
        if not payload.get(key):
            questions.append(f"What is the missing {key} evidence?")
    return {
        "objective": payload.get("objective", ""),
        "acceptance_criteria": criteria,
        "questions": questions,
        "assumptions": payload.get("assumptions", []),
        "risks": ["Author reasoning is not independent validation", "Scheduling is not execution"],
        "approval_authority": False,
        "patch_authored": False,
        "authenticated_review": False,
        "production_proof": False,
    }


def adversarial_validation(payload: dict[str, Any]) -> dict[str, Any]:
    """Assess supplied or retained observations without authenticating an observer."""
    required = payload.get("required_checks", [])
    checks = payload.get("checks", [])
    status = "unknown"
    reason = "Missing complete independent negative, boundary and regression evidence"
    observer = payload.get("observer")
    author = payload.get("author")
    retained = _retained(payload)
    if retained is not None and retained["status"] != "pass":
        return {
            "status": "unknown",
            "reason": "retained execution is absent, invalid, denied or cancelled",
            "retained_evidence": retained,
            "approval_authority": False,
            "authenticated_review": False,
            "production_proof": False,
        }
    if (
        _nonempty_text(observer)
        and _nonempty_text(author)
        and (retained is not None or observer.strip() != author.strip())
        and isinstance(required, list)
        and required
        and all(_nonempty_text(name) for name in required)
        and set(MANDATORY_RUBBER_DUCK_CHECKS).issubset(set(required))
        and len(set(required)) == len(required)
        and isinstance(checks, list)
    ):
        names = [check.get("name") for check in checks if isinstance(check, dict)]
        complete = (
            len(names) == len(checks)
            and all(_nonempty_text(name) for name in names)
            and len(set(names)) == len(names)
            and set(names) == set(required)
            and all(_required_check_is_bound(checks, name) for name in required)
            and all(
                check.get("completed") is True
                and type(check.get("returncode")) is int
                and _nonempty_text(check.get("kind"))
                and _valid_command(check.get("command"))
                and _nonempty_text(check.get("evidence_ref"))
                and _valid_timestamp(check.get("timestamp"))
                and check.get("base_sha") == payload.get("base_sha")
                and isinstance(check.get("base_sha"), str)
                and re.fullmatch(r"[0-9a-f]{40}", check["base_sha"])
                and all(
                    _nonempty_text(payload[key]) and check.get(key) == payload[key]
                    for key in ("run_id", "lane_id")
                    if key in payload
                )
                and all(
                    _nonempty_text(check[key]) and check[key] == payload[key]
                    for key in ("author", "observer")
                    if key in check
                )
                and _valid_observation_times(check)
                for check in checks
            )
            and set(MANDATORY_RUBBER_DUCK_CHECKS)
            <= {check.get("kind") for check in checks if _nonempty_text(check.get("kind"))}
            and _valid_observation_times(payload)
        )
        if complete:
            status = "fail" if any(check["returncode"] != 0 for check in checks) else "pass"
            reason = "All required supplied observations accounted for; no commands executed by this skill"
            if retained is not None:
                reason = "All required retained local process observations accounted for; observer labels are unauthenticated"
                if not _retained_observations(retained, checks):
                    status = "unknown"
                    reason = "observations do not identify distinct retained gates"
    return {
        "status": status,
        "reason": reason,
        "checks": checks,
        "approval_authority": False,
        "authenticated_review": False,
        "production_proof": False,
        "retained_execution_verified": retained is not None and status == "pass",
        "evidence_scope": "local-retained-execution" if retained else "supplied-observations-only",
        **({"retained_evidence": retained} if retained is not None else {}),
    }


def _normalize_confidence(value: Any) -> float | str:
    if type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 1:
        return float(value)
    return "unknown"


def _text_items(value: Any) -> list[Any]:
    if isinstance(value, list):
        return [item for item in value if (_nonempty_text(item) or isinstance(item, dict))]
    if _nonempty_text(value):
        return [value]
    if isinstance(value, dict):
        return [value]
    return []


def _hypothesis_spaces(payload: dict[str, Any]) -> list[dict[str, Any]]:
    supplied = payload.get("hypotheses")
    if supplied is None:
        supplied = payload.get("hypothesis_spaces")
    if supplied is None:
        supplied = payload.get("hypothesis")
    items = _text_items(supplied)
    if not items:
        return []

    result: list[dict[str, Any]] = []
    for index, item in enumerate(items, 1):
        if isinstance(item, str):
            result.append(
                {
                    "id": f"H{index}",
                    "statement": item,
                    "reasoning_chain": [],
                    "evidence_refs": [],
                    "contradictions": [],
                    "status": "untested",
                    "confidence": "unknown",
                }
            )
            continue
        statement = (
            item.get("statement")
            or item.get("hypothesis")
            or item.get("name")
            or item.get("description")
        )
        if not _nonempty_text(statement):
            continue
        evidence_refs = [
            ref
            for ref in _text_items(
                item.get("evidence_refs") or item.get("evidence") or item.get("evidence_used")
            )
            if isinstance(ref, str)
        ]
        contradictions = [
            ref for ref in _text_items(item.get("contradictions")) if isinstance(ref, str)
        ]
        result.append(
            {
                "id": _nonempty_text(item.get("id")) and item["id"] or f"H{index}",
                "statement": statement,
                "reasoning_chain": _text_items(
                    item.get("reasoning_chain") or item.get("reasoning_steps") or []
                ),
                "evidence_refs": evidence_refs,
                "contradictions": contradictions,
                "status": (item["status"] if _nonempty_text(item.get("status")) else "untested"),
                "confidence": _normalize_confidence(item.get("confidence")),
            }
        )
    return result


def _reasoning_steps(
    payload: dict[str, Any],
) -> list[dict[str, Any]]:
    supplied = payload.get("reasoning_steps")
    if supplied is None:
        supplied = payload.get("reasoning_chain")
    items = _text_items(supplied)
    if not items:
        return []

    result: list[dict[str, Any]] = []
    for index, item in enumerate(items, 1):
        if isinstance(item, str):
            result.append(
                {
                    "id": f"step-{index}",
                    "premise": "",
                    "inference": item,
                    "evidence_refs": [],
                    "assumptions": _text_items(payload.get("assumptions")),
                    "dependencies": _text_items(payload.get("dependencies")),
                    "alternatives": _text_items(payload.get("alternative_explanations")),
                    "contradictory_observation": "",
                    "observation_confidence": "unknown",
                    "inference_confidence": "unknown",
                    "falsification_test": _nonempty_text(payload.get("falsification"))
                    and payload["falsification"]
                    or "",
                }
            )
            continue
        inference = (
            item.get("inference")
            or item.get("thought")
            or item.get("description")
            or item.get("normalized")
        )
        evidence_refs = [
            ref
            for ref in _text_items(
                item.get("evidence_refs") or item.get("evidence") or item.get("evidence_used")
            )
            if isinstance(ref, str)
        ]
        result.append(
            {
                "id": _nonempty_text(item.get("id")) and item["id"] or f"step-{index}",
                "premise": item.get("premise", ""),
                "inference": inference or "",
                "evidence_refs": evidence_refs,
                "assumptions": _text_items(item.get("assumptions")),
                "dependencies": _text_items(item.get("dependencies")),
                "alternatives": _text_items(
                    item.get("alternatives") or item.get("alternatives_considered")
                ),
                "contradictory_observation": item.get("contradictory_observation", ""),
                "observation_confidence": _normalize_confidence(item.get("observation_confidence")),
                "inference_confidence": _normalize_confidence(
                    item.get("inference_confidence")
                    if "inference_confidence" in item
                    else item.get("confidence")
                ),
                "falsification_test": item.get("falsification_test", ""),
            }
        )
    return result


def _normalized_evidence(payload: dict[str, Any]) -> list[dict[str, Any]]:
    supplied = payload.get("evidence")
    if supplied is None:
        supplied = payload.get("sources")
    items = _text_items(supplied)
    result: list[dict[str, Any]] = []
    for index, item in enumerate(items, 1):
        if isinstance(item, str):
            result.append(
                {
                    "id": f"E{index}",
                    "source": item,
                    "source_quote": item,
                    "normalized": item,
                    "kind": "observation",
                    "confidence": "unknown",
                    "relation": "unknown",
                    "status": "unknown",
                    "coverage": [],
                    "clearance_conditions": [],
                }
            )
            continue
        source_quote = (
            item.get("source_quote")
            or item.get("quote")
            or item.get("text")
            or item.get("normalized")
            or item.get("source")
            or ""
        )
        relation = item.get("relation")
        if not _nonempty_text(relation):
            relation = item.get("type") or "unknown"
        relation = relation.lower() if isinstance(relation, str) else "unknown"
        if relation in ("support", "supports", "supporting", "consistent"):
            relation = "supports"
        elif relation in ("contradict", "contradicts", "contradictory", "inconsistent"):
            relation = "contradicts"
        elif relation in ("neutral", "nondiscriminating", "non-discriminating"):
            relation = "neutral"
        result.append(
            {
                "id": _nonempty_text(item.get("id")) and item["id"] or f"E{index}",
                "source": item.get("source", source_quote),
                "source_quote": source_quote,
                "normalized": item.get("normalized", source_quote),
                "kind": (
                    item["kind"]
                    if item.get("kind") in ("observation", "inference")
                    else ("inference" if item.get("inference") is True else "observation")
                ),
                "confidence": _normalize_confidence(item.get("confidence")),
                "relation": relation,
                "status": item.get("status", "unknown"),
                "coverage": _text_items(item.get("coverage")),
                "clearance_conditions": _text_items(item.get("clearance_conditions")),
            }
        )
    return result


def rubber_duck_adversarial_review(payload: dict[str, Any]) -> dict[str, Any]:
    """Run a bounded, read-only rubber-duck/adversarial reconciliation.

    This handler consumes supplied observations only. It does not execute
    commands, read repository files, apply patches, approve changes or publish.
    """
    objective = payload.get("objective", "")
    acceptance_criteria = _text_items(payload.get("acceptance_criteria"))
    non_goals = _text_items(payload.get("non_goals"))
    assumptions = _text_items(payload.get("assumptions"))
    dependencies = _text_items(payload.get("dependencies"))
    rollback = payload.get("rollback", "")
    falsification = payload.get("falsification", "")
    alternative_explanations = _text_items(
        payload.get("alternative_explanations") or payload.get("alternatives")
    )
    discriminating_tests = _text_items(
        payload.get("discriminating_tests") or payload.get("discriminating_evidence")
    )
    clearance_conditions = _text_items(payload.get("clearance_conditions"))
    dissent = _text_items(payload.get("dissent"))
    minority_findings = _text_items(payload.get("minority_findings") or payload.get("minority"))
    uncertainty = _text_items(payload.get("uncertainty"))
    if not uncertainty:
        uncertainty = _text_items(payload.get("unknowns"))

    evidence = _normalized_evidence(payload)
    hypothesis_spaces = _hypothesis_spaces(payload)
    reasoning_steps = _reasoning_steps(payload)

    supporting_evidence = [
        item for item in evidence if item.get("relation") in ("supports", "consistent")
    ]
    contradictory_evidence = [
        item for item in evidence if item.get("relation") in ("contradicts", "inconsistent")
    ]

    review = rubber_duck_review(
        {
            "objective": objective,
            "acceptance_criteria": acceptance_criteria,
            "evidence": evidence,
            "dependencies": dependencies,
            "assumptions": assumptions,
            "falsification": falsification,
        }
    )

    try:
        from codex.institutional import review as institutional_review
        from codex.institutional.core import Rejected
    except ImportError:
        institutional_review = None
        Rejected = ValueError

    candidate_manifest = None
    candidate_binding = None
    candidate_error = None
    if isinstance(payload.get("candidate_manifest"), dict):
        candidate_manifest = payload["candidate_manifest"]
    elif isinstance(payload.get("candidate"), dict) and isinstance(
        payload["candidate"].get("manifest"), dict
    ):
        candidate_manifest = payload["candidate"]["manifest"]

    if institutional_review is not None and candidate_manifest is None:
        candidate_context = payload.get("candidate_context")
        if candidate_context is None:
            candidate_context = payload.get("context")
        if not isinstance(candidate_context, dict):
            candidate_context = {
                "objective": objective,
                "scope": "rubber-duck-adversarial-review",
            }

        candidate_files = payload.get("candidate_files")
        if candidate_files is None and isinstance(payload.get("candidate"), dict):
            candidate_files = payload["candidate"].get("files")
        if candidate_files is None:
            source = payload.get("source")
            if isinstance(source, str) and source.strip():
                candidate_files = [
                    {
                        "path": "rubber-duck/source.txt",
                        "content": source,
                        "kind": "file",
                        "mode": 0o644,
                    }
                ]
        if isinstance(candidate_files, list) and candidate_files:
            supplied_files: list[dict[str, Any]] = []
            for item in candidate_files:
                if not isinstance(item, dict):
                    continue
                content = item.get("content")
                if isinstance(content, bytes):
                    raw_content = content
                elif isinstance(content, str):
                    if item.get("encoding") == "base64":
                        try:
                            raw_content = base64.b64decode(content, validate=True)
                        except (binascii.Error, ValueError):
                            candidate_error = "candidate file has invalid base64 content"
                            raw_content = b""
                    else:
                        raw_content = content.encode("utf-8")
                else:
                    continue
                mode = item.get("mode", 0o644)
                supplied_files.append(
                    {
                        "path": item.get("path"),
                        "content": raw_content,
                        "kind": "file",
                        "mode": mode,
                    }
                )
            if supplied_files:
                try:
                    candidate_manifest = institutional_review.candidate_manifest(
                        supplied_files,
                        candidate_context,
                    )
                except (Rejected, ValueError, TypeError, KeyError) as exc:
                    candidate_error = f"invalid candidate manifest: {exc}"

    if candidate_manifest is not None and institutional_review is not None:
        try:
            manifest_data = institutional_review._manifest(candidate_manifest)
            candidate_binding = (
                candidate_manifest["payload"]["data"]["context_digest"]
                if (candidate_manifest.get("payload", {}).get("data", {}).get("context_digest"))
                else manifest_data.get("context_digest")
            )
            if not candidate_binding:
                from codex.institutional.core import digest

                candidate_binding = digest(manifest_data)
        except (Rejected, ValueError, TypeError, KeyError) as exc:
            candidate_error = f"invalid candidate manifest: {exc}"
            candidate_manifest = None

    plan_error = None
    source_binding_error = None
    institutional_reconciliation = None
    recommendation_plan = None
    lane_outputs: list[dict[str, Any]] = []
    relations = payload.get("relations")
    if not isinstance(relations, list):
        relations = []

    if institutional_review is not None and candidate_manifest is not None:
        mandatory = _text_items(payload.get("mandatory"))
        if not mandatory:
            mandatory = [
                "objective",
                "assumptions",
                "dependencies",
                "evidence",
                "uncertainty",
                "adversarial-tests",
            ]
        critical = _text_items(payload.get("critical"))
        if not critical:
            critical = ["evidence", "uncertainty", "adversarial-tests"]
        critical = [item for item in critical if item in mandatory]

        supplied_lanes = payload.get("bearing_lanes")
        if supplied_lanes is None:
            supplied_lanes = payload.get("lanes")
        lanes: list[dict[str, Any]] = []
        if isinstance(supplied_lanes, list):
            for index, item in enumerate(supplied_lanes, 1):
                if not isinstance(item, dict):
                    continue
                bearing = item.get("bearing") or item.get("name") or f"bearing-{index}"
                lane_id = item.get("id") or str(bearing).lower().replace(" ", "-")
                lanes.append(
                    {
                        "id": lane_id,
                        "bearing": bearing,
                        "actor": item.get("actor") or f"same-platform:{lane_id}",
                        "run": item.get("run") or f"fixture-run:{lane_id}",
                        "dissent": item.get("dissent") is True,
                        "required": item.get("required") is not False,
                        "coverage": _text_items(item.get("coverage")) or mandatory,
                        "tools": _text_items(item.get("tools")) or ["read", "search"],
                    }
                )
        if not lanes:
            bearings = [
                ("policy", "Policy"),
                ("security", "Security"),
                ("architecture", "Architecture"),
                ("adversarial", "Adversarial"),
                ("verification", "Verification"),
                ("operations", "Operations"),
                ("portability", "Portability"),
                ("history", "History"),
            ]
            lanes = [
                {
                    "id": lane_id,
                    "bearing": bearing,
                    "actor": f"same-platform:{lane_id}",
                    "run": f"fixture-run:{lane_id}",
                    "dissent": False,
                    "required": True,
                    "coverage": mandatory,
                    "tools": ["read", "search"],
                }
                for lane_id, bearing in bearings
            ]
        if not any(lane["dissent"] and lane["required"] for lane in lanes):
            lanes.append(
                {
                    "id": "dissent",
                    "bearing": "cross-cutting",
                    "actor": "same-platform:dissent",
                    "run": "fixture-run:dissent",
                    "dissent": True,
                    "required": True,
                    "coverage": mandatory,
                    "tools": ["read", "search"],
                }
            )

        mode = payload.get("mode", "supplement")
        if mode not in ("replace", "supplement"):
            mode = "supplement"
        try:
            recommendation_plan = institutional_review.review_plan(
                candidate_manifest,
                lanes,
                mandatory,
                critical,
                mode=mode,
            )
            supplied_outputs = payload.get("lane_outputs")
            if supplied_outputs is None:
                supplied_outputs = payload.get("bearing_outputs")
            if not isinstance(supplied_outputs, list):
                supplied_outputs = []
            source_text = payload.get("source", "")
            if not _nonempty_text(source_text):
                source_text = objective
            bound_evidence_texts: list[str] = [source_text]
            evidence_items = payload.get("evidence")
            if isinstance(evidence_items, list):
                for evidence_item in evidence_items:
                    if not isinstance(evidence_item, dict):
                        continue
                    for evidence_key in (
                        "source",
                        "source_quote",
                        "quote",
                        "normalized",
                        "text",
                    ):
                        evidence_text = evidence_item.get(evidence_key)
                        if _nonempty_text(evidence_text):
                            bound_evidence_texts.append(str(evidence_text))
            lane_map = {lane["id"]: lane for lane in lanes}
            for index, item in enumerate(supplied_outputs, 1):
                if not isinstance(item, dict):
                    continue
                lane_id = item.get("lane") or item.get("lane_id")
                if lane_id not in lane_map:
                    continue
                lane = lane_map[lane_id]
                lane_source = item.get("source")
                if _nonempty_text(lane_source):
                    lane_source_text = str(lane_source)
                    if lane_source_text not in bound_evidence_texts:
                        source_binding_error = (
                            "lane output source is absent from the candidate/evidence binding"
                        )
                        continue
                output_source = source_text or objective
                normalized_findings: list[dict[str, Any]] = []
                findings = item.get("findings")
                if not isinstance(findings, list):
                    findings = []
                for finding_index, finding in enumerate(findings, 1):
                    if isinstance(finding, str):
                        normalized = {
                            "id": f"f{finding_index}",
                            "source_quote": finding,
                            "normalized": finding,
                            "kind": "observation",
                            "confidence": "unknown",
                            "coverage": lane["coverage"],
                            "clearance_conditions": ["supply-bound-evidence"],
                        }
                    elif isinstance(finding, dict):
                        quote = (
                            finding.get("source_quote")
                            or finding.get("quote")
                            or finding.get("normalized")
                            or finding.get("text")
                            or ""
                        )
                        normalized = {
                            "id": finding.get("id") or f"f{finding_index}",
                            "source_quote": quote,
                            "normalized": finding.get("normalized") or finding.get("text") or quote,
                            "kind": (
                                finding.get("kind")
                                if finding.get("kind") in ("observation", "inference")
                                else "observation"
                            ),
                            "confidence": _normalize_confidence(finding.get("confidence")),
                            "coverage": _text_items(finding.get("coverage")) or lane["coverage"],
                            "clearance_conditions": _text_items(finding.get("clearance_conditions"))
                            or ["supply-bound-evidence"],
                        }
                    else:
                        continue
                    if not _nonempty_text(normalized["source_quote"]):
                        continue
                    quote_text = str(normalized["source_quote"])
                    if not any(quote_text in bound_text for bound_text in bound_evidence_texts):
                        source_binding_error = (
                            "lane finding source_quote is absent from the supplied bound source"
                        )
                        continue
                    normalized_findings.append(normalized)
                lane_outputs.append(
                    institutional_review.lane_output(
                        recommendation_plan,
                        lane_id,
                        output_source,
                        normalized_findings,
                    )
                )

            recommendation = institutional_review.reconcile(
                recommendation_plan,
                lane_outputs,
                relations,
                stage=payload.get("stage", "initial"),
            )
            institutional_reconciliation = recommendation["payload"]["data"]
        except (Rejected, ValueError, TypeError, KeyError) as exc:
            plan_error = f"invalid institutional review plan or reconciliation: {exc}"
    required_checks = payload.get("required_checks")
    checks = payload.get("checks")
    validation_payload = payload.get("validation")
    if not isinstance(validation_payload, dict):
        validation_payload = {
            key: payload[key]
            for key in (
                "author",
                "observer",
                "base_sha",
                "run_id",
                "lane_id",
                "retained_evidence",
            )
            if key in payload
        }
    if not isinstance(required_checks, list):
        required_checks = validation_payload.get("required_checks")
    if not isinstance(required_checks, list):
        required_checks = ["negative", "boundary", "regression", "holdout"]
    required_checks = list(MANDATORY_RUBBER_DUCK_CHECKS)
    if not isinstance(checks, list):
        checks = validation_payload.get("checks")
    if not isinstance(checks, list):
        checks = []
    missing_mandatory_checks = [
        name for name in MANDATORY_RUBBER_DUCK_CHECKS if not _required_check_is_bound(checks, name)
    ]
    validation_payload = {
        **validation_payload,
        "required_checks": required_checks,
        "checks": checks,
    }
    adversarial_assessment = adversarial_validation(validation_payload)

    if source_binding_error and plan_error is None:
        plan_error = source_binding_error

    evidence_gaps: list[str] = []
    if not evidence:
        evidence_gaps.append("evidence")
    if not assumptions:
        evidence_gaps.append("assumptions")
    if not dependencies:
        evidence_gaps.append("dependencies")
    if not alternative_explanations:
        evidence_gaps.append("alternative-explanations")
    if not reasoning_steps:
        evidence_gaps.append("reasoning-steps")
    if not discriminating_tests:
        evidence_gaps.append("discriminating-tests")
    if not hypothesis_spaces:
        evidence_gaps.append("hypothesis-spaces")
    if not dissent:
        evidence_gaps.append("dissent")
    if candidate_manifest is None:
        evidence_gaps.append("candidate-binding")
    if adversarial_assessment["status"] == "unknown":
        evidence_gaps.append("independent-adversarial-validation")

    blocker_items: list[Any] = []
    if institutional_reconciliation is not None:
        blocker_items.extend(institutional_reconciliation.get("blockers", []))
    if candidate_error:
        blocker_items.append(
            {
                "blocked_from_state": "initial",
                "pending_requirement": "candidate-binding",
                "cause": candidate_error,
                "clearance_conditions": ["supply-valid-bound-candidate"],
                "scope": "candidate",
            }
        )
    if plan_error:
        blocker_items.append(
            {
                "blocked_from_state": "initial",
                "pending_requirement": "institutional-review-plan",
                "cause": plan_error,
                "clearance_conditions": ["supply-valid-review-plan"],
                "scope": "review",
            }
        )
    if adversarial_assessment["status"] == "fail":
        blocker_items.append(
            {
                "blocked_from_state": "initial",
                "pending_requirement": "adversarial-evidence",
                "cause": "adversarial-check-failed",
                "clearance_conditions": ["supply-passing-bound-checks"],
                "scope": "evidence",
            }
        )
    if missing_mandatory_checks:
        blocker_items.append(
            {
                "blocked_from_state": "initial",
                "pending_requirement": "mandatory-adversarial-checks",
                "cause": "mandatory-adversarial-checks-missing",
                "clearance_conditions": [
                    f"supply-{name}-check" for name in missing_mandatory_checks
                ],
                "scope": "evidence",
            }
        )

    contradiction_relations = [
        relation
        for relation in relations
        if isinstance(relation, dict) and relation.get("type") in ("contradicts", "inconsistent")
    ]
    has_contradiction = bool(contradictory_evidence or contradiction_relations)
    if has_contradiction:
        contradiction_clearance = []
        for item in contradictory_evidence:
            contradiction_clearance.extend(_text_items(item.get("clearance_conditions")))
        if not contradiction_clearance:
            contradiction_clearance = [
                "resolve-contradictory-evidence",
                "supply-discriminating-observation",
            ]
        blocker_items.append(
            {
                "blocked_from_state": "initial",
                "pending_requirement": "contradictory-evidence",
                "cause": "contradictory-evidence-present",
                "clearance_conditions": list(dict.fromkeys(contradiction_clearance)),
                "scope": "evidence",
            }
        )

    max_cycles = payload.get("max_correction_cycles")
    if not _finite_number(max_cycles) or max_cycles < 1:
        max_cycles = 3
    cycle_count = payload.get("cycle_count")
    if not _finite_number(cycle_count) or cycle_count < 0:
        cycle_count = 0
    repeated_cycle = payload.get("repeated_cycle") is True
    new_discriminating_result = payload.get("new_discriminating_result") is True
    irreducible = repeated_cycle and not new_discriminating_result

    budget_seconds = payload.get("budget_seconds")
    if budget_seconds is not None and not _finite_number(budget_seconds):
        budget_seconds = 0
    cycle_exhausted = cycle_count >= max_cycles
    budget_exhausted = budget_seconds is not None and budget_seconds <= 0

    if cycle_exhausted or budget_exhausted:
        blocker_items.append(
            {
                "blocked_from_state": "initial",
                "pending_requirement": "refinement-budget",
                "cause": "cycle-or-budget-exhausted",
                "clearance_conditions": ["explicit-budget-renewal", "new-discriminating-result"],
                "scope": "review-cycle",
            }
        )

    unique_blockers: list[Any] = []
    blocker_keys: set[str] = set()
    for blocker in blocker_items:
        if not isinstance(blocker, dict):
            continue
        key = json.dumps(blocker, sort_keys=True, default=str)
        if key not in blocker_keys:
            blocker_keys.add(key)
            unique_blockers.append(blocker)

    if irreducible:
        status = "inconclusive"
    elif adversarial_assessment["status"] == "fail":
        status = "fail"
    elif has_contradiction or unique_blockers:
        status = "blocked"
    elif adversarial_assessment["status"] == "unknown" or evidence_gaps:
        status = "unknown"
    elif adversarial_assessment["status"] == "pass":
        status = "pass"
    else:
        status = "unknown"

    if irreducible:
        convergence = "irreducible_uncertainty"
    elif has_contradiction or unique_blockers or adversarial_assessment["status"] == "fail":
        convergence = "stop_safely"
    elif status == "pass":
        convergence = "converged_for_authorized_decision"
    else:
        convergence = "continue"

    authority = {
        "approval_authority": False,
        "execution_authorized": False,
        "patch_authored": False,
        "mutation_authorized": False,
        "publication_authorized": False,
        "authenticated_review": False,
        "production_proof": False,
    }

    cycle = {
        "cycle_count": int(cycle_count),
        "max_correction_cycles": int(max_cycles),
        "budget_seconds": budget_seconds,
        "repeated_cycle": repeated_cycle,
        "new_discriminating_result": new_discriminating_result,
        "cycle_exhausted": cycle_exhausted,
        "budget_exhausted": budget_exhausted,
    }

    return {
        "status": status,
        "convergence": convergence,
        "convergence_state": convergence,
        "next_status": convergence,
        "convergence_meaning": "readiness_for_authorized_decision_not_approval",
        "objective": objective,
        "acceptance_criteria": acceptance_criteria,
        "non_goals": non_goals,
        "rollback": rollback,
        "hypotheses": hypothesis_spaces,
        "hypothesis_spaces": hypothesis_spaces,
        "reasoning_steps": reasoning_steps,
        "assumptions": assumptions,
        "dependencies": dependencies,
        "alternative_explanations": alternative_explanations,
        "evidence": evidence,
        "supporting_evidence": supporting_evidence,
        "contradictory_evidence": contradictory_evidence,
        "discriminating_tests": discriminating_tests,
        "clearance_conditions": clearance_conditions,
        "dissent": dissent,
        "minority_findings": minority_findings,
        "uncertainty": uncertainty,
        "irreducible_uncertainty": irreducible,
        "falsification": falsification,
        "candidate_binding": candidate_binding,
        "bearing_lanes": lanes if "lanes" in locals() else [],
        "relations": relations,
        "evidence_gaps": evidence_gaps,
        "blockers": unique_blockers,
        "cycle": cycle,
        "rubber_duck_review": review,
        "adversarial_validation": adversarial_assessment,
        "institutional_reconciliation": institutional_reconciliation,
        "authorization": authority,
        **authority,
    }


def evidence_to_improvement_brief(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize a measured signal into an approval-aware bounded proposal."""
    required = (
        "source",
        "timestamp",
        "observed_at",
        "freshness_seconds",
        "base_sha",
        "problem",
        "module",
        "hypothesis",
        "baseline_metric",
        "expected_metric",
        "confidence",
        "risk",
        "acceptance_criteria",
        "verification_commands",
        "lane_id",
        "write_paths",
        "dependencies",
        "budget_seconds",
        "stop_condition",
        "falsification",
    )
    missing = [key for key in required if key not in payload or payload[key] is None]
    if missing:
        return {"status": "unknown", "missing": missing, "execution_authorized": False}
    for key in (
        "freshness_seconds",
        "baseline_metric",
        "expected_metric",
        "confidence",
        "budget_seconds",
    ):
        if not _finite_number(payload[key]):
            raise ValueError(f"{key} must be a finite measurement")
    try:
        measured = datetime.fromisoformat(payload["timestamp"].replace("Z", "+00:00"))
        observed = datetime.fromisoformat(payload["observed_at"].replace("Z", "+00:00"))
        valid_time = (
            measured.tzinfo is not None
            and observed.tzinfo is not None
            and 0 <= (observed - measured).total_seconds() <= payload["freshness_seconds"]
        )
    except (ValueError, TypeError, AttributeError):
        valid_time = False
    if not valid_time:
        return {
            "status": "unknown",
            "reason": "stale or invalid timestamp evidence",
            "execution_authorized": False,
        }
    if not isinstance(payload["base_sha"], str) or not re.fullmatch(
        r"[0-9a-f]{40}", payload["base_sha"]
    ):
        raise ValueError("base_sha must be an immutable commit SHA")
    if payload["budget_seconds"] <= 0 or payload["baseline_metric"] == payload["expected_metric"]:
        raise ValueError("proposal needs a positive budget and a measurable change")
    brief = {key: payload[key] for key in required}
    brief["observed_at"] = payload["observed_at"]
    canonical = json.dumps(
        {key: value for key, value in brief.items() if key != "observed_at"},
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return {
        "status": (
            "signal-only" if payload.get("category") == "session-productivity" else "proposal"
        ),
        "proposal_id": hashlib.sha256(canonical.encode()).hexdigest(),
        "brief": brief,
        "execution_authorized": False,
        "authenticated_review": False,
        "production_proof": False,
        "max_correction_cycles": 3,
        "approvals_required": [
            "Authorized implementation",
            "Independent validation",
            "Human integration approval",
        ],
    }


def lane_contract_and_handoff(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate a human-mediated lane contract and optional evidence handoff."""
    contract = payload["contract"]
    schema = json.loads((_SCHEMA_ROOT / "lane-contract.json").read_text())
    jsonschema.Draft7Validator(schema).validate(contract)
    if not all(_nonempty_text(contract[key]) for key in ("run_id", "lane_id")):
        raise ValueError("contract identity must be nonempty")
    if not all(_finite_number(contract[key]) for key in ("timeout_seconds", "cost_budget")):
        raise ValueError("contract budgets must be finite")
    if contract["lane_id"] in contract["dependencies"]:
        raise ValueError("lane cannot depend on itself")
    for path in contract["read_paths"] + contract["write_paths"]:
        parsed = PurePosixPath(path)
        if parsed.is_absolute() or ".." in parsed.parts or "\\" in path:
            raise ValueError("contract paths must be bounded repository-relative paths")
    handoff = payload.get("handoff")
    if handoff is not None:
        handoff_schema = json.loads((_SCHEMA_ROOT / "handoff.json").read_text())
        jsonschema.Draft7Validator(handoff_schema).validate(handoff)
        if any(handoff[key] != contract[key] for key in ("run_id", "base_sha", "lane_id")):
            raise ValueError("handoff identity must match the immutable contract")
        for path in handoff["changed_paths"]:
            if (
                PurePosixPath(path).is_absolute()
                or ".." in PurePosixPath(path).parts
                or "\\" in path
            ):
                raise ValueError("handoff paths must be bounded repository-relative paths")
            if not any(
                path == boundary or path.startswith(boundary.rstrip("/") + "/")
                for boundary in contract["write_paths"]
            ):
                raise ValueError("handoff changed a path outside the write boundary")
        if handoff["state"] == "passed":
            validation = handoff["validation"]
            if any(
                validation.get(key) != handoff[key] for key in ("run_id", "base_sha", "lane_id")
            ):
                raise ValueError("validation identity must match the immutable handoff")
            if (
                "required_checks" in contract
                and validation.get("required_checks") != contract["required_checks"]
            ):
                raise ValueError("validation must account for contract required checks")
            assessed = adversarial_validation(validation)
            if (
                not handoff["artifact_refs"]
                or not all(_nonempty_text(ref) for ref in handoff["artifact_refs"])
                or assessed["status"] != "pass"
            ):
                raise ValueError("passed handoff requires complete independent evidence")
            retained = assessed.get("retained_evidence")
            if retained is not None and set(handoff["changed_paths"]) != set(retained["files"]):
                raise ValueError("handoff scope must match the retained patch")
    return {
        "status": "contract-valid",
        "contract": contract,
        "handoff": handoff,
        "execution": "human-mediated",
        "authenticated_review": False,
        "production_proof": False,
    }


def agent_regression_evaluation(payload: dict[str, Any]) -> dict[str, Any]:
    """Compare deterministic replay observations, including a distinct holdout."""
    cases = payload.get("cases", [])
    if (
        not isinstance(cases, list)
        or not cases
        or not all(isinstance(case, dict) for case in cases)
        or not any(case.get("holdout") is True for case in cases)
        or not any(case.get("holdout") is False for case in cases)
    ):
        return {"status": "unknown", "reason": "baseline and holdout replay evidence required"}
    if not all(_nonempty_text(case.get("id")) for case in cases):
        return {"status": "unknown", "reason": "replay case identity required"}
    if len({case["id"] for case in cases}) != len(cases):
        raise ValueError("replay case IDs must be unique")
    retained = _retained(payload)
    if retained is not None and (
        retained["status"] != "pass" or not _retained_observations(retained, cases, replay=True)
    ):
        return {
            "status": "unknown",
            "reason": "disjoint retained baseline and holdout replay evidence required",
            "retained_evidence": retained,
            "execution_authorized": False,
            "authenticated_review": False,
            "production_proof": False,
        }
    metrics: dict[str, Any] = {
        "correct": 0,
        "regressions": 0,
        "false_positives": 0,
        "human_interventions": 0,
        "runtime_seconds": 0.0,
        "cost": 0.0,
    }
    for case in cases:
        if any(
            key not in case
            for key in (
                "expected",
                "baseline",
                "actual",
                "human_interventions",
                "runtime_seconds",
                "cost",
                "evidence_ref",
            )
        ):
            return {"status": "unknown", "reason": "incomplete replay observations"}
        if (
            not _nonempty_text(case["evidence_ref"])
            or type(case.get("holdout")) is not bool
            or not all(_nonempty_text(case[key]) for key in ("expected", "baseline", "actual"))
        ):
            return {"status": "unknown", "reason": "invalid replay observations"}
        metrics["correct"] += case["actual"] == case["expected"]
        metrics["regressions"] += (
            case["baseline"] == case["expected"] and case["actual"] != case["expected"]
        )
        metrics["false_positives"] += case["expected"] == "fail" and case["actual"] == "pass"
        for key in ("human_interventions", "runtime_seconds", "cost"):
            if case[key] is None and key in ("runtime_seconds", "cost"):
                metrics[key] = None
                continue
            if not _finite_number(case[key]) or case[key] < 0:
                raise ValueError("replay metrics must be finite and nonnegative")
            if key == "human_interventions" and type(case[key]) is not int:
                raise ValueError("human interventions must be an integer count")
            if metrics[key] is not None:
                metrics[key] += case[key]
                if not _finite_number(metrics[key]):
                    raise ValueError("replay metric totals must be finite")
    return {
        "status": (
            "fail"
            if metrics["correct"] != len(cases)
            else (
                "unknown"
                if any(metrics[key] is None for key in ("runtime_seconds", "cost"))
                else "pass"
            )
        ),
        "metrics": metrics,
        "case_count": len(cases),
        "cases": cases,
        "execution_authorized": False,
        "authenticated_review": False,
        "production_proof": False,
        "evidence_scope": "local-retained-execution" if retained else "supplied-observations-only",
        **({"retained_evidence": retained} if retained is not None else {}),
    }


def pypi_release_assurance(payload: dict[str, Any]) -> dict[str, Any]:
    """Assess supplied artifact evidence; external publisher state stays unverified."""
    required = [
        "wheel",
        "sdist",
        "metadata",
        "tag",
        "isolated-install",
        "installed-imports",
        "provenance",
        "artifact-checksums",
    ]
    result = adversarial_validation({**payload, "required_checks": required})
    return {
        **result,
        "trusted_publisher": "unverified",
        "publication_authorized": False,
        "production_approval_required": True,
        "recovery": "Published versions are immutable; approve a corrected new version and yank/incident handling",
    }
