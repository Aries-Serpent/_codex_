"""
scripts/ci/orchestrator_routing.py
Phase 4 — Dynamic orchestrator→specialist routing via FAISS capability search.

Uses Phase 3 FAISS corpus to match task descriptions to agent capability_tags
in AGENT_REGISTRY.yaml.  Returns the best-matching specialist agent ID.

Usage (import):
  from scripts.ci.orchestrator_routing import select_specialist
  agent_id = select_specialist("fix failing CI tests and diagnose import errors")

Usage (CLI):
  python scripts/ci/orchestrator_routing.py "fix failing CI tests"
  python scripts/ci/orchestrator_routing.py --top-k 3 "generate documentation"
"""

from __future__ import annotations

import logging
import pathlib
import re
from typing import Any

import yaml

logger = logging.getLogger(__name__)

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
REGISTRY_PATH = REPO_ROOT / ".github" / "agents" / "AGENT_REGISTRY.yaml"

# Safe default when no match found
_DEFAULT_AGENT = "cognitive-brain-cli-agent"

_LOCAL_RECONCILER_PROFILE = {
    "id": "rubber-duck-reconciler",
    "name": "Rubber-Duck Reconciler",
    "status": "active",
    "maturity": "experimental",
    "description": "Read-only azimuthal rubber-duck and adversarial reasoning reconciliation.",
    "capability_tags": [
        "rubber-duck",
        "adversarial",
        "reasoning",
        "evidence",
        "azimuthal",
        "assumptions",
        "uncertainty",
        "reconciliation",
    ],
    "capabilities": [
        "parallel_hypothesis_review",
        "sequential_reasoning_externalization",
        "adversarial_evidence_validation",
        "dissent_preservation",
        "uncertainty_reporting",
    ],
}

_LOCAL_PR_REVIEWER_PROFILE = {
    "id": "github-pr-adversarial-reviewer",
    "name": "GitHub PR Adversarial Reviewer",
    "status": "active",
    "maturity": "experimental",
    "description": "Read-only exact-SHA GitHub PR adversarial review and continuation handoff.",
    "capability_tags": [
        "github",
        "pull-request",
        "pr-review",
        "rubber-duck",
        "adversarial",
        "reasoning",
        "evidence",
        "uncertainty",
        "reconciliation",
    ],
    "capabilities": [
        "current_sha_pr_inventory",
        "parallel_hypothesis_review",
        "sequential_reasoning_externalization",
        "adversarial_evidence_validation",
        "stale_thread_deduplication",
        "review_markdown_formatting",
        "copyable_continuation_generation",
        "irreducible_uncertainty_reporting",
    ],
}


def _load_registry() -> list[dict[str, Any]]:
    """Load active agents from AGENT_REGISTRY.yaml."""
    agents: list[dict[str, Any]] = []
    registered_ids: set[str] = set()
    if REGISTRY_PATH.exists():
        data = yaml.safe_load(REGISTRY_PATH.read_text(encoding="utf-8")) or {}
        registered = data.get("agents", []) or []
        agents = [a for a in registered if a.get("status") == "active"]
        registered_ids = {
            str(agent.get("id"))
            for agent in registered
            if isinstance(agent, dict) and agent.get("id")
        }
    if "rubber-duck-reconciler" not in registered_ids and not any(
        a.get("id") == "rubber-duck-reconciler" for a in agents
    ):
        agents.append(_LOCAL_RECONCILER_PROFILE)
    if "github-pr-adversarial-reviewer" not in registered_ids and not any(
        a.get("id") == "github-pr-adversarial-reviewer" for a in agents
    ):
        agents.append(_LOCAL_PR_REVIEWER_PROFILE)
    return agents


def _agent_id_from_source(source: str) -> str:
    """Normalize an indexed agent source path to a registry-style agent ID."""
    filename = source.replace("\\", "/").rstrip("/").split("/")[-1]
    for suffix in (".agent.md", ".md", ".agent.yaml", ".agent.yml", ".yaml", ".yml"):
        if filename.lower().endswith(suffix):
            filename = filename[: -len(suffix)]
            break
    if filename in {"", "AGENT_REGISTRY", "AGENT_REGISTRY.yaml", "AGENT_REGISTRY.yml"}:
        return ""
    return filename


def _contains_exact_agent_id(task_description: str, agent_id: str) -> bool:
    """Match an agent ID only as a complete hyphenated or spaced token."""
    lower = task_description.lower()
    hyphenated = agent_id.lower()
    spaced = hyphenated.replace("-", " ")
    hyphen_pattern = re.compile(rf"(?<![a-z0-9_-]){re.escape(hyphenated)}(?![a-z0-9_-])")
    spaced_pattern = re.compile(rf"(?<![a-z0-9_-]){re.escape(spaced)}(?![a-z0-9_-])")
    return bool(hyphen_pattern.search(lower) or spaced_pattern.search(lower))


def select_specialist(task_description: str, top_k: int = 1) -> str:
    """
    Dynamically route a task description to the best-matching specialist agent.

    Strategy (in priority order):
    1. FAISS semantic search over corpus (Phase 3 index required)
    2. Capability-tag keyword match against AGENT_REGISTRY.yaml
    3. Safe default: cognitive-brain-cli-agent

    Returns the agent ID string (e.g. "ci-testing-agent").
    """
    normalized_task = " ".join(task_description.lower().replace("-", " ").split())
    agents = _load_registry()
    limit = max(1, int(top_k))

    maintenance_intent = bool(
        re.search(
            r"\b(?:maintain|maintainer|maintenanc(?:e|ing)|"
            r"implement|implementation|patch|fix|modify|change|update|edit|publish)\b",
            normalized_task,
        )
    )
    m365_context = bool(
        re.search(
            r"(?<![a-z0-9_])(?:m365|m 365|power automate|dynamics|d365|"
            r"declarative agent|mermaid|custom m365 copilot agent|"
            r"standalone m365|standalone declarative agent|"
            r"custom-m365-copilot-agent|custom m365 copilot agent)(?![a-z0-9_])",
            normalized_task,
        )
    )
    reconciler_exact = _contains_exact_agent_id(
        task_description,
        "rubber-duck-reconciler",
    )
    pr_reviewer_exact = _contains_exact_agent_id(
        task_description,
        "github-pr-adversarial-reviewer",
    )
    maintainer_exact = _contains_exact_agent_id(
        task_description,
        "m365-copilot-agent-maintainer",
    )
    pr_review_explicit_intent = bool(
        re.search(
            r"\b(?:github\s+pr|pull[\s-]*request|adversarial[\s-]+pr)"
            r"(?:[\s-]+(?:review|reconcile|reconciliation|adversarial|evidence))?\b",
            normalized_task,
        )
    )
    reconciler_explicit_intent = bool(
        re.search(
            r"\b(?:rubber[\s-]*duck|adversarial|reconcile|reconciliation|"
            r"contradictory[\s-]+evidence|disagreeing[\s-]+evidence)\b",
            normalized_task,
        )
    )
    reconciler_review_context = bool(
        re.search(
            r"\b(?:review|reason(?:ing)?|analy(?:se|ze|sis)|evaluate|compare|investigate)\b",
            normalized_task,
        )
    )
    reconciler_context_terms = {
        term
        for term in (
            "evidence",
            "hypothesis",
            "hypotheses",
            "assumption",
            "assumptions",
            "dissent",
            "uncertainty",
            "alternative",
            "alternatives",
            "contradictory",
            "contradiction",
            "conflict",
            "conflicting",
        )
        if re.search(rf"\b{re.escape(term)}(?:s)?\b", normalized_task)
    }
    reconciler_combined_context = reconciler_review_context and len(reconciler_context_terms) >= 2
    generic_review_request = bool(
        re.search(r"\breview\b", normalized_task)
        and not pr_review_explicit_intent
        and not reconciler_explicit_intent
        and not reconciler_combined_context
    )

    if maintainer_exact:
        maintainer_active = any(
            agent.get("id") == "m365-copilot-agent-maintainer" for agent in agents
        )
        if maintainer_active:
            maintainer = "m365-copilot-agent-maintainer"
            if limit == 1:
                return maintainer
            others = [agent["id"] for agent in agents if agent["id"] != maintainer]
            return "\n".join([maintainer, *others[: limit - 1]])

    if pr_reviewer_exact:
        reviewer_active = any(
            agent.get("id") == "github-pr-adversarial-reviewer" for agent in agents
        )
        if reviewer_active:
            reviewer = "github-pr-adversarial-reviewer"
            if limit == 1:
                return reviewer
            others = [agent["id"] for agent in agents if agent["id"] != reviewer]
            return "\n".join([reviewer, *others[: limit - 1]])

    if reconciler_exact:
        maintainer_active = any(
            agent.get("id") == "m365-copilot-agent-maintainer" for agent in agents
        )
        if maintenance_intent and maintainer_active:
            maintainer = "m365-copilot-agent-maintainer"
            if limit == 1:
                return maintainer
            others = [agent["id"] for agent in agents if agent["id"] != maintainer]
            return "\n".join([maintainer, *others[: limit - 1]])
        reconciler_active = any(agent.get("id") == "rubber-duck-reconciler" for agent in agents)
        if reconciler_active:
            reconciler = "rubber-duck-reconciler"
            if limit == 1:
                return reconciler
            others = [agent["id"] for agent in agents if agent["id"] != reconciler]
            return "\n".join([reconciler, *others[: limit - 1]])

    exact_id = next(
        (
            agent["id"]
            for agent in agents
            if agent["id"]
            not in {
                "rubber-duck-reconciler",
                "github-pr-adversarial-reviewer",
            }
            and _contains_exact_agent_id(task_description, agent["id"])
        ),
        None,
    )
    if exact_id:
        if limit == 1:
            return exact_id
        others = [agent["id"] for agent in agents if agent["id"] != exact_id]
        return "\n".join([exact_id, *others[: limit - 1]])

    if maintenance_intent and m365_context:
        maintainer_active = any(
            agent.get("id") == "m365-copilot-agent-maintainer" for agent in agents
        )
        if maintainer_active:
            maintainer = "m365-copilot-agent-maintainer"
            if limit == 1:
                return maintainer
            others = [agent["id"] for agent in agents if agent["id"] != maintainer]
            return "\n".join([maintainer, *others[: limit - 1]])

    if pr_review_explicit_intent and not maintenance_intent:
        reviewer_active = any(
            agent.get("id") == "github-pr-adversarial-reviewer" for agent in agents
        )
        if reviewer_active:
            reviewer = "github-pr-adversarial-reviewer"
            if limit == 1:
                return reviewer
            others = [agent["id"] for agent in agents if agent["id"] != reviewer]
            return "\n".join([reviewer, *others[: limit - 1]])

    if (reconciler_explicit_intent or reconciler_combined_context) and not maintenance_intent:
        reconciler_active = any(agent.get("id") == "rubber-duck-reconciler" for agent in agents)
        if reconciler_active:
            reconciler = "rubber-duck-reconciler"
            if limit == 1:
                return reconciler
            others = [agent["id"] for agent in agents if agent["id"] != reconciler]
            return "\n".join([reconciler, *others[: limit - 1]])

    # Strategy 1: FAISS semantic search (requires Phase 3 index)
    try:
        from scripts.ci.query_corpus import query as corpus_query

        limit = max(1, int(top_k))
        results = corpus_query(
            f"agent capable of: {task_description}",
            top_k=limit * 3,  # over-fetch, then filter to agent sources
        )
        agent_ids: list[str] = []
        active_ids = {str(agent.get("id", "")) for agent in _load_registry()}
        for result in results:
            source = str(result.get("source", ""))
            if ".github/agents/" not in source and "AGENT_REGISTRY" not in source:
                continue
            agent_id = _agent_id_from_source(source)
            if generic_review_request and agent_id in {
                "rubber-duck-reconciler",
                "github-pr-adversarial-reviewer",
            }:
                continue
            if agent_id in active_ids and agent_id not in agent_ids:
                agent_ids.append(agent_id)
            if len(agent_ids) >= limit:
                break
        if agent_ids:
            if limit == 1:
                return agent_ids[0]
            return "\n".join(agent_ids)
    except Exception:  # noqa: BLE001
        logger.debug("Suppressed exception in handler", exc_info=True)
    # Strategy 2: Keyword match against capability_tags in registry
    agents = _load_registry()
    query_words = set(task_description.lower().split())
    scored: list[tuple[int, str]] = []

    for agent in agents:
        if generic_review_request and agent["id"] in {
            "rubber-duck-reconciler",
            "github-pr-adversarial-reviewer",
        }:
            continue
        tags = [t.lower() for t in agent.get("capability_tags", [])]
        capabilities = [c.lower() for c in agent.get("capabilities", [])]
        all_terms = tags + capabilities + [agent.get("id", "").lower()]
        score = sum(1 for word in query_words if any(word in term for term in all_terms))
        if score > 0:
            scored.append((score, agent["id"]))

    if scored:
        scored.sort(key=lambda item: (-item[0], item[1]))
        limit = max(1, int(top_k))
        if limit == 1:
            return scored[0][1]
        return "\n".join(s[1] for s in scored[:limit])

    # Strategy 3: Safe default
    return _DEFAULT_AGENT


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(
        description="Route a task description to the best-matching specialist agent"
    )
    ap.add_argument("task", nargs="+", help="Task description")
    ap.add_argument("--top-k", type=int, default=1, help="Return top-k agent IDs (default: 1)")
    args = ap.parse_args()

    task_text = " ".join(args.task)
    result = select_specialist(task_text, top_k=args.top_k)
    print(f"Task: {task_text!r}")
    print(f"Best match(es):\n{result}")
