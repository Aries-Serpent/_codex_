"""Exact-SHA AI review regressions for the PR approval driver."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

AGENTS_ROOT = Path(__file__).resolve().parents[2] / ".github" / "agents"
if str(AGENTS_ROOT) not in sys.path:
    sys.path.insert(0, str(AGENTS_ROOT))

from codex_reviewer.github_client import GitHubAPIClient
from codex_reviewer.main import CodexQuantumReviewer, ReviewContext, ReviewResult
from codex_reviewer.secret_patterns import SecretPatterns
from codex_reviewer.security import SecurityValidator

from scripts.ci import run_ai_review

SHA = "a" * 40
OTHER_SHA = "b" * 40


def pull_request(changed_files: int = 1) -> dict[str, Any]:
    return {
        "state": "open",
        "number": 5766,
        "changed_files": changed_files,
        "head": {"sha": SHA, "ref": "0D_base_"},
        "base": {"ref": "main"},
        "user": {"login": "author"},
        "body": "review me",
        "labels": [],
        "requested_reviewers": [],
    }


def context() -> ReviewContext:
    return ReviewContext(
        pr_number=5766,
        repo="Aries-Serpent/_codex_",
        files_changed=["src/example.py"],
        diff="+example",
        base_branch="main",
        head_branch="0D_base_",
        author="author",
        description="review me",
        head_sha=SHA,
    )


def clean_result() -> ReviewResult:
    return ReviewResult(
        status="approved",
        confidence=0.99,
        suggestions=[],
        orchestration_plan={},
        next_steps=[],
        knowledge_gaps=[],
    )


def test_load_review_context_paginates_all_changed_files(monkeypatch: Any) -> None:
    def request(_method: str, path: str, _token: str, **_kwargs: Any) -> tuple[int, Any]:
        if path == "/repos/o/r/pulls/1":
            return 200, pull_request(changed_files=101)
        if path.endswith("page=1"):
            return 200, [
                {"filename": f"file-{index}.py", "patch": f"+file-{index}"} for index in range(100)
            ]
        if path.endswith("page=2"):
            return 200, [{"filename": "file-100.py", "patch": "+file-100"}]
        raise AssertionError(f"unexpected path: {path}")

    monkeypatch.setattr(run_ai_review, "github_request", request)

    _pr, names, _diff = run_ai_review.load_review_context("o/r", 1, "read-token")

    assert len(names) == 101
    assert names[-1] == "file-100.py"


@pytest.mark.asyncio
async def test_xss_scan_requires_identifier_boundary() -> None:
    validator = SecurityValidator()
    review_context = context()
    review_context.diff = "diff --git a/src/connection.py b/src/connection.py\n--- a/src/connection.py\n+++ b/src/connection.py\n+RequestsConnectionError = ConnectionError"
    review_context.files_changed = ["src/connection.py"]

    vulnerabilities = await validator._check_xss(review_context.files_changed, review_context.diff)

    assert vulnerabilities == []


def test_secrets_baseline_is_not_high_risk_source() -> None:
    assert not SecretPatterns.is_high_risk_file(".secrets.baseline")
    assert SecretPatterns.should_exclude_file(".secrets.baseline")


def test_security_source_files_are_not_high_risk_artifacts() -> None:
    for filename in (
        ".github/agents/codex_reviewer/secret_patterns.py",
        "scripts/ci/secrets_findings_formatter.py",
        "scripts/github_secrets_sync.py",
    ):
        assert not SecretPatterns.is_high_risk_file(filename)


def test_load_review_context_rejects_incomplete_file_listing(monkeypatch: Any) -> None:
    def request(_method: str, path: str, _token: str, **_kwargs: Any) -> tuple[int, Any]:
        if path == "/repos/o/r/pulls/1":
            return 200, pull_request(changed_files=2)
        if path.endswith("page=1"):
            return 200, [{"filename": "only-one.py"}]
        raise AssertionError(path)

    monkeypatch.setattr(run_ai_review, "github_request", request)

    with pytest.raises(RuntimeError, match="incomplete"):
        run_ai_review.load_review_context("o/r", 1, "read-token")


def test_load_review_context_uses_file_patches_without_diff_media(monkeypatch: Any) -> None:
    def request(_method: str, path: str, _token: str, **kwargs: Any) -> tuple[int, Any]:
        if path == "/repos/o/r/pulls/1":
            return 200, pull_request(changed_files=1)
        if path.endswith("page=1"):
            return 200, [
                {
                    "filename": "src/example.py",
                    "patch": "@@ -1 +1 @@\n-old\n+new",
                }
            ]
        raise AssertionError(f"unexpected path: {path}; {kwargs}")

    monkeypatch.setattr(run_ai_review, "github_request", request)

    _pr, names, diff = run_ai_review.load_review_context("o/r", 1, "read-token")

    assert names == ["src/example.py"]
    assert "diff --git a/src/example.py b/src/example.py" in diff
    assert "--- a/src/example.py" in diff
    assert "+++ b/src/example.py" in diff
    assert "-old" in diff
    assert "+new" in diff


def test_load_review_context_falls_back_to_full_diff_for_patchless_file(
    monkeypatch: Any,
) -> None:
    full_diff = "diff --git a/assets/model.bin b/assets/model.bin\nBinary files differ\n"

    def request(_method: str, path: str, _token: str, **kwargs: Any) -> tuple[int, Any]:
        if path == "/repos/o/r/pulls/1" and "diff" not in kwargs.get("accept", ""):
            return 200, pull_request(changed_files=1)
        if path.endswith("page=1"):
            return 200, [{"filename": "assets/model.bin", "patch": None}]
        if path == "/repos/o/r/pulls/1" and "diff" in kwargs.get("accept", ""):
            return 200, full_diff
        raise AssertionError(f"unexpected path: {path}; {kwargs}")

    monkeypatch.setattr(run_ai_review, "github_request", request)

    _pr, names, diff = run_ai_review.load_review_context("o/r", 1, "read-token")

    assert names == ["assets/model.bin"]
    assert diff == full_diff


def test_load_review_context_accepts_patchless_rename_headers(monkeypatch: Any) -> None:
    full_diff = (
        'diff --git "a/assets/old model.bin" "b/assets/new model.bin"\n'
        "similarity index 100%\nrename from assets/old model.bin\n"
        "rename to assets/new model.bin\n"
    )

    def request(_method: str, path: str, _token: str, **kwargs: Any) -> tuple[int, Any]:
        if path == "/repos/o/r/pulls/1" and "diff" not in kwargs.get("accept", ""):
            return 200, pull_request(changed_files=1)
        if path.endswith("page=1"):
            return 200, [
                {
                    "filename": "assets/new model.bin",
                    "previous_filename": "assets/old model.bin",
                    "patch": None,
                }
            ]
        if path == "/repos/o/r/pulls/1" and "diff" in kwargs.get("accept", ""):
            return 200, full_diff
        raise AssertionError(f"unexpected path: {path}; {kwargs}")

    monkeypatch.setattr(run_ai_review, "github_request", request)

    _pr, names, diff = run_ai_review.load_review_context("o/r", 1, "read-token")

    assert names == ["assets/new model.bin"]
    assert diff == full_diff


def test_load_review_context_rejects_incomplete_full_diff(monkeypatch: Any) -> None:
    def request(_method: str, path: str, _token: str, **kwargs: Any) -> tuple[int, Any]:
        if path == "/repos/o/r/pulls/1" and "diff" not in kwargs.get("accept", ""):
            return 200, pull_request(changed_files=1)
        if path.endswith("page=1"):
            return 200, [{"filename": "assets/model.bin", "patch": None}]
        if path == "/repos/o/r/pulls/1" and "diff" in kwargs.get("accept", ""):
            return 200, "diff --git a/assets/model.bin.pyc b/assets/model.bin.pyc\n"
        raise AssertionError(f"unexpected path: {path}; {kwargs}")

    monkeypatch.setattr(run_ai_review, "github_request", request)

    with pytest.raises(RuntimeError, match="full diff is incomplete"):
        run_ai_review.load_review_context("o/r", 1, "read-token")


def test_python_quality_analysis_is_substantive() -> None:
    reviewer = CodexQuantumReviewer()
    diff = """diff --git a/example.py b/example.py
--- a/example.py
+++ b/example.py
+try:
+    work()
+except:
+    pass
"""

    result = asyncio.run(reviewer._analyze_python_quality("example.py", diff))

    assert any(issue["type"] == "bare_except" for issue in result)


def test_clean_complete_review_can_approve() -> None:
    reviewer = CodexQuantumReviewer()
    summary = {
        category: {"category": category, "gaps": []}
        for category in ("code_quality", "security", "performance", "documentation")
    }

    confidence = reviewer._calculate_confidence([], summary)
    result = reviewer._aggregate_results(list(summary.values()))

    assert confidence > 0.95
    assert result.status == "approved"


def test_low_severity_opportunity_does_not_block_approval() -> None:
    reviewer = CodexQuantumReviewer()
    analyses = [
        {"category": category, "gaps": []}
        for category in ("code_quality", "security", "performance", "documentation")
    ]
    analyses.append(
        {
            "category": "quantum_patterns",
            "patterns": [
                {
                    "type": "superposition_opportunity",
                    "description": "advisory parallelism opportunity",
                }
            ],
        }
    )

    result = reviewer._aggregate_results(analyses)

    assert result.status == "approved"
    assert len(result.suggestions) == 1
    assert result.suggestions[0]["severity"] == "low"


def test_security_scan_ignores_nonexecutable_fixture_patterns(monkeypatch: Any) -> None:
    diff = """diff --git a/scripts/example.py b/scripts/example.py
--- /dev/null
+++ b/scripts/example.py
+token = app.get_installation_token(installation_id=1)
+set_owner_protected_secret = True
+command = ["git", "config"]  # never shell=True
+lock_handle = Path("runtime").open("a+", encoding="utf-8")
+f"sys.path.insert(0, {value!r}); "
+patterns = [r"os.system\\s*\\(", r"shell=True", r"eval\\s*\\(", r"<script"]
 diff --git a/tests/example.py b/tests/example.py
--- /dev/null
+++ b/tests/example.py
+github_token = "ghp_1234567890abcdefghij123456789012"
+private_key = "-----BEGIN " + "PRIVATE KEY-----\\ncanary\\n-----END PRIVATE KEY-----"
+output = "../reports/example.txt"
"""
    validator = SecurityValidator()
    review_context = context()
    review_context.diff = diff
    review_context.files_changed = ["scripts/example.py", "tests/example.py", "package.json"]

    findings = asyncio.run(validator.scan(review_context))

    assert findings == []


def test_review_body_contains_azimuthal_mandate() -> None:
    reviewer = CodexQuantumReviewer()
    body = reviewer._format_review_body(clean_result())

    assert "Azimuthal Rubber-Duck Adversarial Review" in body
    assert "MAI Code 2 Flash" in body
    assert "Effort Level Max" in body
    assert "Context 1M" in body
    assert "strongest-falsifying hypotheses" in body


def test_github_client_posts_commit_id(monkeypatch: Any) -> None:
    client = GitHubAPIClient(token="token")
    captured: dict[str, Any] = {}

    async def make_request(_url: str, payload: dict[str, Any]) -> dict[str, Any]:
        captured.update(payload)
        return {"id": 1}

    monkeypatch.setattr(client, "_make_request", make_request)

    asyncio.run(client.post_review("o/r", 1, "body", "APPROVE", commit_id=SHA))

    assert captured["commit_id"] == SHA
    assert captured["event"] == "APPROVE"


def test_head_drift_is_rejected_before_publication(monkeypatch: Any) -> None:
    reviewer = CodexQuantumReviewer(head_verifier=lambda _context: False)

    async def unexpected(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("drifted review must not be published")

    monkeypatch.setattr(reviewer, "_github_api_post_review", unexpected)

    with pytest.raises(RuntimeError, match="head changed"):
        asyncio.run(reviewer._post_review(context(), clean_result()))


def test_azimuthal_gate_blocks_approval_before_publication(monkeypatch: Any) -> None:
    reviewer = CodexQuantumReviewer()
    review_context = context()
    review_context.azimuthal_gate = {
        "passed": False,
        "blockers": ["unresolved review threads: 1", "required checks pending"],
    }

    async def unexpected(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("blocked review must not be published")

    monkeypatch.setattr(reviewer, "_github_api_post_review", unexpected)

    with pytest.raises(RuntimeError, match="azimuthal gate blocked approval"):
        asyncio.run(reviewer._post_review(review_context, clean_result()))


@pytest.mark.parametrize(
    ("review_event", "gate", "expected_event"),
    (("COMMENT", None, "COMMENT"), ("APPROVE", {"passed": True, "blockers": []}, "APPROVE")),
)
def test_post_review_uses_explicit_review_event(
    monkeypatch: Any,
    review_event: str,
    gate: dict[str, object] | None,
    expected_event: str,
) -> None:
    reviewer = CodexQuantumReviewer()
    review_context = context()
    review_context.review_event = review_event
    review_context.azimuthal_gate = gate
    captured: dict[str, object] = {}

    async def post(_repo, _pr, _body, event, _suggestions, _sha):
        captured["event"] = event

    monkeypatch.setattr(reviewer, "_github_api_post_review", post)

    asyncio.run(reviewer._post_review(review_context, clean_result()))

    assert captured["event"] == expected_event


def test_github_blob_at_sha_uses_direct_urlopen(monkeypatch: Any) -> None:
    marker = "## [Unreleased]\nblob fallback live check\n"
    encoded = base64.b64encode(marker.encode("utf-8")).decode("ascii")

    def fake_urlopen(_request: Any, timeout: int) -> io.BytesIO:
        assert timeout == 30
        return io.BytesIO(json.dumps({"encoding": "base64", "content": encoded}).encode("utf-8"))

    monkeypatch.setattr(run_ai_review.urllib.request, "urlopen", fake_urlopen)

    assert (
        run_ai_review._github_blob_at_sha(
            "Aries-Serpent/_codex_",
            "blob123",
            "review-token",
        )
        == marker
    )


def test_github_file_at_sha_reads_large_blob(monkeypatch: Any) -> None:
    marker = "## [Unreleased]\n### Fixed (direct closeout — PR #5942)\n"
    encoded = base64.b64encode(marker.encode("utf-8")).decode("ascii")

    def fake_github_request(_method: str, path: str, _token: str):
        if "/contents/CHANGELOG.md" in path:
            return 200, {"encoding": "none", "content": "", "sha": "blob123"}
        if "/git/blobs/blob123" in path:
            return 200, {"encoding": "base64", "content": encoded}
        return 404, {}

    monkeypatch.setattr(run_ai_review, "github_request", fake_github_request)
    monkeypatch.setattr(run_ai_review, "_github_blob_at_sha", lambda *_args: marker)

    assert (
        run_ai_review._github_file_at_sha(
            "Aries-Serpent/_codex_",
            "CHANGELOG.md",
            SHA,
            "review-token",
        )
        == marker
    )


def test_canonical_closeout_event_is_preferred(monkeypatch: Any) -> None:
    event = {
        "pr_number": 5942,
        "head_sha": SHA,
        "kind": "closeout",
        "mutation_flags": {
            "append_pda": False,
            "append_accountability": False,
            "append_changelog": False,
        },
    }

    def fake_github_request(_method: str, path: str, _token: str):
        if "/pulls/5942/commits" in path:
            return 200, [{"sha": SHA}]
        if path.endswith(f"/commits/{SHA}"):
            return 200, {"parents": []}
        if "/contents/.codex/sessions/5942" in path:
            return 200, [{"path": ".codex/sessions/5942/evt-test.json"}]
        return 404, {}

    monkeypatch.setattr(run_ai_review, "github_request", fake_github_request)
    monkeypatch.setattr(
        run_ai_review,
        "_github_file_at_sha",
        lambda *_args: json.dumps(event),
    )

    assert run_ai_review._closeout_evidence_pass(
        "Aries-Serpent/_codex_",
        5942,
        SHA,
        "review-token",
    )


def test_post_review_always_publishes_comment(monkeypatch: Any) -> None:
    reviewer = CodexQuantumReviewer()
    published: dict[str, Any] = {}

    async def capture_post(_repo, _pr, _body, action, _suggestions, _commit_id):
        published["action"] = action

    monkeypatch.setattr(reviewer, "_github_api_post_review", capture_post)

    asyncio.run(reviewer._post_review(context(), clean_result()))

    assert published["action"] == "COMMENT"


def test_post_review_recheck_blocks_non_dict_gate(monkeypatch: Any) -> None:
    reviewer = CodexQuantumReviewer()
    review_context = context()
    review_context.azimuthal_gate_recheck = lambda: None

    async def unexpected(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("non-dict live recheck must not publish")

    monkeypatch.setattr(reviewer, "_github_api_post_review", unexpected)

    with pytest.raises(RuntimeError, match="live azimuthal recheck returned non-dict output"):
        asyncio.run(reviewer._post_review(review_context, clean_result()))


def test_post_review_recheck_blocks_stale_gate(monkeypatch: Any) -> None:
    reviewer = CodexQuantumReviewer()
    review_context = context()
    review_context.azimuthal_gate = {"passed": True, "blockers": []}
    review_context.azimuthal_gate_recheck = lambda: {
        "passed": False,
        "blockers": ["live required check changed to failure"],
    }

    async def unexpected(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("live-rechecked review must not be published")

    monkeypatch.setattr(reviewer, "_github_api_post_review", unexpected)

    with pytest.raises(RuntimeError, match="azimuthal gate blocked approval"):
        asyncio.run(reviewer._post_review(review_context, clean_result()))


def test_closeout_evidence_requires_pr_commit_sha(monkeypatch: Any) -> None:
    commit_sha = "043c3b6a76d545857ca30172f702388d80f8394b"  # pragma: allowlist secret

    monkeypatch.setattr(
        run_ai_review,
        "_github_file_at_sha",
        lambda _repo, path, _head_sha, _token: {
            "CHANGELOG.md": f"## [Unreleased]\nPR #5942\nSHA {commit_sha}\n",
            "docs/accountability/AGENT_ACCOUNTABILITY_REPORT.md": (
                f"## SESSION SUMMARY — 2026-12-19T05:20Z — PR #5942\nSHA {commit_sha}\n"
            ),
            ".codex/aftermath/pda_iterations.jsonl": (
                f'{{"pr_number": 5942, "git_sha": "{commit_sha}"}}\n'
            ),
        }[path],
    )
    monkeypatch.setattr(
        run_ai_review,
        "github_request",
        lambda _method, path, _token: (
            (200, [{"sha": commit_sha}]) if "/pulls/5942/commits" in path else (404, {})
        ),
    )

    assert run_ai_review._closeout_evidence_pass(
        "Aries-Serpent/_codex_",
        5942,
        commit_sha,
        "review-token",
    )


def test_closeout_evidence_accepts_parent_sha(monkeypatch: Any) -> None:
    head_sha = "106a09a55ed3000bc9dd68b612e898652b1fb1cd"  # pragma: allowlist secret
    parent_sha = "2121fc34009cbc93ab0b25b4912be48b246da64c"  # pragma: allowlist secret

    monkeypatch.setattr(
        run_ai_review,
        "_github_file_at_sha",
        lambda _repo, path, _head_sha, _token: {
            "CHANGELOG.md": f"## [Unreleased]\n### Fixed — PR #5945\nSHA {parent_sha}\n",
            "docs/accountability/AGENT_ACCOUNTABILITY_REPORT.md": (
                f"## SESSION SUMMARY — 2026-12-19T05:20Z — PR #5945\nSHA {parent_sha}\n"
            ),
            ".codex/aftermath/pda_iterations.jsonl": (
                f'{{"pr_number": 5945, "git_sha": "{parent_sha}"}}\n'
            ),
        }[path],
    )

    def fake_github_request(_method: str, path: str, _token: str):
        if path.endswith(f"/commits/{head_sha}"):
            return 200, {"sha": head_sha, "parents": [{"sha": parent_sha}]}
        if "/pulls/5945/commits" in path:
            return 200, [{"sha": head_sha}, {"sha": parent_sha}]
        return 404, {}

    monkeypatch.setattr(run_ai_review, "github_request", fake_github_request)

    assert run_ai_review._closeout_evidence_pass(
        "Aries-Serpent/_codex_",
        5945,
        head_sha,
        "review-token",
    )


def test_closeout_evidence_rejects_unrelated_historical_sha(monkeypatch: Any) -> None:
    head_sha = "106a09a55ed3000bc9dd68b612e898652b1fb1cd"  # pragma: allowlist secret
    parent_sha = "2121fc34009cbc93ab0b25b4912be48b246da64c"  # pragma: allowlist secret
    unrelated_sha = "85811d235404209784fa623bba3038a40a26b5f2"  # pragma: allowlist secret

    monkeypatch.setattr(
        run_ai_review,
        "_github_file_at_sha",
        lambda _repo, path, _head_sha, _token: {
            "CHANGELOG.md": f"## [Unreleased]\n### Fixed — PR #5945\nSHA {unrelated_sha}\n",
            "docs/accountability/AGENT_ACCOUNTABILITY_REPORT.md": (
                f"## SESSION SUMMARY — 2026-12-19T05:20Z — PR #5945\nSHA {unrelated_sha}\n"
            ),
            ".codex/aftermath/pda_iterations.jsonl": (
                f'{{"pr_number": 5945, "git_sha": "{unrelated_sha}"}}\n'
            ),
        }[path],
    )

    def fake_github_request(_method: str, path: str, _token: str):
        if path.endswith(f"/commits/{head_sha}"):
            return 200, {"sha": head_sha, "parents": [{"sha": parent_sha}]}
        return 404, {}

    monkeypatch.setattr(run_ai_review, "github_request", fake_github_request)

    assert not run_ai_review._closeout_evidence_pass(
        "Aries-Serpent/_codex_",
        5945,
        head_sha,
        "review-token",
    )


def test_closeout_evidence_rejects_unavailable_pr_commit_inventory(monkeypatch: Any) -> None:
    commit_sha = "043c3b6a76d545857ca30172f702388d80f8394b"  # pragma: allowlist secret

    monkeypatch.setattr(
        run_ai_review,
        "_github_file_at_sha",
        lambda _repo, path, _head_sha, _token: {
            "CHANGELOG.md": f"## [Unreleased]\nPR #5942\nSHA {commit_sha}\n",
            "docs/accountability/AGENT_ACCOUNTABILITY_REPORT.md": (
                f"## SESSION SUMMARY — 2026-12-19T05:20Z — PR #5942\nSHA {commit_sha}\n"
            ),
            ".codex/aftermath/pda_iterations.jsonl": (
                f'{{"pr_number": 5942, "git_sha": "{commit_sha}"}}\n'
            ),
        }[path],
    )

    def fake_github_request(_method: str, path: str, _token: str):
        if path.endswith(f"/commits/{commit_sha}"):
            return 200, {"sha": commit_sha, "parents": []}
        if "/pulls/5942/commits" in path:
            return 503, {"message": "unavailable"}
        return 404, {}

    monkeypatch.setattr(run_ai_review, "github_request", fake_github_request)

    assert not run_ai_review._closeout_evidence_pass(
        "Aries-Serpent/_codex_",
        5942,
        commit_sha,
        "review-token",
    )


def test_closeout_evidence_rejects_no_commit_sha(monkeypatch: Any) -> None:
    monkeypatch.setattr(
        run_ai_review,
        "_github_file_at_sha",
        lambda _repo, path, _head_sha, _token: {
            "CHANGELOG.md": "## [Unreleased]\nPR #5942\n",
            "docs/accountability/AGENT_ACCOUNTABILITY_REPORT.md": ("SESSION SUMMARY\nPR #5942\n"),
            ".codex/aftermath/pda_iterations.jsonl": '{"pr_number": 5942}\n',
        }[path],
    )
    monkeypatch.setattr(
        run_ai_review,
        "github_request",
        lambda _method, _path, _token: (
            200,
            [{"sha": "043c3b6a76d545857ca30172f702388d80f8394b"}],  # pragma: allowlist secret
        ),  # pragma: allowlist secret
    )

    assert not run_ai_review._closeout_evidence_pass(
        "Aries-Serpent/_codex_",
        5942,
        "043c3b6a76d545857ca30172f702388d80f8394b",  # pragma: allowlist secret
        "review-token",
    )


def test_azimuthal_gate_rejects_sha_mismatch(monkeypatch: Any) -> None:
    from scripts.ci import mission_preflight

    monkeypatch.setattr(
        mission_preflight,
        "preflight",
        lambda *_args, **_kwargs: {
            "gate": {
                "branch_freshness": {"pass": True},
                "mergeability": {"mergeable": True},
                "required_check": {"pass": True, "reason": "all required checks pass"},
            },
            "head_sha": "1111111111111111111111111111111111111111",
            "sha_match": False,
            "unresolved_threads": 0,
            "auth": {"write_eligible": True},
        },
    )
    monkeypatch.setattr(run_ai_review, "_closeout_evidence_pass", lambda *_args: True)

    gate = run_ai_review._build_azimuthal_gate(
        "Aries-Serpent/_codex_",
        5943,
        pull_request(),
        SHA,
        "review-token",
    )

    assert gate["passed"] is False
    assert any(
        "SHA mismatch" in blocker or "sha mismatch" in blocker for blocker in gate["blockers"]
    )


def test_post_review_revalidates_head_after_recheck(monkeypatch: Any) -> None:
    reviewer = CodexQuantumReviewer()
    review_context = context()
    review_context.azimuthal_gate = {"passed": True, "blockers": []}
    review_context.azimuthal_gate_recheck = lambda: {"passed": True, "blockers": []}
    review_context_head_checks = iter((True, False))
    reviewer.head_verifier = lambda _context: next(review_context_head_checks)

    async def unexpected(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("head-changed review must not be published")

    monkeypatch.setattr(reviewer, "_github_api_post_review", unexpected)

    with pytest.raises(RuntimeError, match="head changed after azimuthal recheck"):
        asyncio.run(reviewer._post_review(review_context, clean_result()))


def test_azimuthal_gate_helper_requires_closeout(monkeypatch: Any) -> None:
    from scripts.ci import mission_preflight

    monkeypatch.setattr(
        mission_preflight,
        "preflight",
        lambda *_args, **_kwargs: {
            "gate": {
                "branch_freshness": {"pass": True},
                "mergeability": {"mergeable": True},
                "required_check": {"pass": True, "reason": "all required checks pass"},
            },
            "head_sha": SHA,
            "sha_match": True,
            "unresolved_threads": 0,
            "auth": {"write_eligible": True},
        },
    )
    monkeypatch.setattr(run_ai_review, "_closeout_evidence_pass", lambda *_args: False)

    gate = run_ai_review._build_azimuthal_gate(
        "Aries-Serpent/_codex_",
        5942,
        pull_request(),
        SHA,
        "review-token",
    )

    assert gate["passed"] is False
    assert "missing exact-SHA PR closeout evidence" in gate["blockers"]


def test_publication_failure_reaches_driver(monkeypatch: Any) -> None:
    reviewer = CodexQuantumReviewer()

    class FailingClient:
        async def post_review(self, **_kwargs: Any) -> dict[str, Any]:
            raise RuntimeError("denied")

    reviewer.github_client = FailingClient()

    with pytest.raises(RuntimeError, match="denied"):
        asyncio.run(
            reviewer._github_api_post_review(
                "o/r",
                1,
                "body",
                "APPROVE",
                [],
                SHA,
            )
        )


def test_mint_review_token_revokes_after_repository_validation_error(
    monkeypatch: Any,
) -> None:
    revoked: list[str] = []

    class App:
        def __init__(self, _config: Any) -> None:
            pass

        def get_installation_token(self, **_kwargs: Any) -> Any:
            return type(
                "Token",
                (),
                {"token": "review-token", "permissions": {"pull_requests": "write"}},
            )()

    monkeypatch.setattr(run_ai_review, "resolve_app_id", lambda: ("1", "test"))
    monkeypatch.setattr(run_ai_review, "resolve_app_installation_id", lambda: ("2", "test"))
    monkeypatch.setattr(
        run_ai_review,
        "resolve_app_private_key",
        lambda: (
            "-----BEGIN " + "PRIVATE KEY-----\nfixture-canary\n-----END PRIVATE KEY-----",
            "test",
        ),
    )
    monkeypatch.setattr(run_ai_review, "GitHubApp", App)
    monkeypatch.setattr(
        run_ai_review,
        "github_request",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("lookup failed")),
    )
    monkeypatch.setattr(run_ai_review, "revoke_token", lambda token: revoked.append(token) or True)

    with pytest.raises(RuntimeError, match="lookup failed"):
        run_ai_review.mint_review_token("o/r")

    assert revoked == ["review-token"]


def test_publication_actor_rejects_unexpected_identity(monkeypatch: Any) -> None:
    monkeypatch.setattr(
        run_ai_review,
        "resolve_credential",
        lambda *_args, **_kwargs: SimpleNamespace(
            token="write-token",
            source="test-source",
            authenticated=True,
        ),
    )
    monkeypatch.setattr(
        run_ai_review,
        "github_request",
        lambda *_args, **_kwargs: (200, {"login": "someone-else"}),
    )

    with pytest.raises(RuntimeError, match="authenticated actor is someone-else"):
        run_ai_review._verify_publication_actor("Aries-Serpent/_codex_")


def test_approve_driver_uses_and_revokes_github_app_token(monkeypatch: Any, capsys: Any) -> None:
    revoked: list[str] = []
    observed: dict[str, object] = {}
    monkeypatch.setattr(run_ai_review, "get_token", lambda **_kwargs: ("read-token", "test"))
    monkeypatch.setattr(
        run_ai_review,
        "load_review_context",
        lambda *_args, **_kwargs: (pull_request(), ["src/example.py"], "+example"),
    )
    monkeypatch.setattr(run_ai_review, "mint_review_token", lambda _repo: ("app-token", 123))
    monkeypatch.setattr(run_ai_review, "revoke_token", lambda token: revoked.append(token))

    async def execute(*args: Any, **kwargs: Any) -> dict[str, Any]:
        observed["token"] = args[5]
        observed["approve"] = kwargs.get("approve")
        return {"status": "review_complete"}

    monkeypatch.setattr(run_ai_review, "execute_review", execute)
    monkeypatch.setattr("sys.argv", ["run_ai_review.py", "--pr", "5766", "--sha", SHA, "--approve"])

    assert run_ai_review.main() == 0
    assert observed == {"token": "app-token", "approve": True}
    assert revoked == ["app-token"]
    assert json.loads(capsys.readouterr().out)["review_result"]["status"] == "review_complete"


def test_approve_driver_propagates_revocation_failure(monkeypatch: Any) -> None:
    monkeypatch.setattr(run_ai_review, "get_token", lambda **_kwargs: ("read-token", "test"))
    monkeypatch.setattr(
        run_ai_review,
        "load_review_context",
        lambda *_args, **_kwargs: (pull_request(), ["src/example.py"], "+example"),
    )
    monkeypatch.setattr(run_ai_review, "mint_review_token", lambda _repo: ("app-token", 123))
    monkeypatch.setattr(
        run_ai_review,
        "revoke_token",
        lambda _token: (_ for _ in ()).throw(RuntimeError("revocation failed")),
    )

    async def execute(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {"status": "review_complete"}

    monkeypatch.setattr(run_ai_review, "execute_review", execute)
    monkeypatch.setattr("sys.argv", ["run_ai_review.py", "--pr", "5766", "--sha", SHA, "--approve"])

    with pytest.raises(RuntimeError, match="revocation failed"):
        run_ai_review.main()


def test_driver_returns_nonzero_for_failed_review_without_app_revoke(
    monkeypatch: Any, capsys: Any
) -> None:
    write_credentials: list[str] = []
    monkeypatch.setattr(run_ai_review, "get_token", lambda **_kwargs: ("read-token", "test"))
    monkeypatch.setattr(
        run_ai_review,
        "load_review_context",
        lambda *_args, **_kwargs: (pull_request(), ["src/example.py"], "+example"),
    )
    monkeypatch.setattr(
        run_ai_review,
        "_verify_publication_actor",
        lambda _repo: {"actor": "mbaetiong", "source": "test"},
    )
    monkeypatch.setattr(
        run_ai_review,
        "resolve_credential",
        lambda *_args, **_kwargs: SimpleNamespace(
            token="write-token",
            source="test",
            authenticated=True,
        ),
    )

    async def execute(*args: Any, **_kwargs: Any) -> dict[str, Any]:
        write_credentials.append(str(args[5]))
        return {"status": "review_failed", "error": "publication denied"}

    monkeypatch.setattr(run_ai_review, "execute_review", execute)
    monkeypatch.setattr("sys.argv", ["run_ai_review.py", "--pr", "5766", "--sha", SHA])

    assert run_ai_review.main() == 1
    assert write_credentials == ["write-token"]
    assert json.loads(capsys.readouterr().out)["review_result"]["status"] == "review_failed"
