#!/usr/bin/env python3
"""Run the registered AI reviewer with a short-lived, repository-scoped App token."""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import re
import shlex
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
AGENTS_ROOT = REPO_ROOT / ".github" / "agents"
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(AGENTS_ROOT) not in sys.path:
    sys.path.insert(0, str(AGENTS_ROOT))

from codex_reviewer.main import CodexQuantumReviewer

from aries_serpent_core.auth.github_app import GitHubApp, GitHubAppConfig
from scripts.ci._token_resolver import (
    get_token,
    resolve_app_id,
    resolve_app_installation_id,
    resolve_app_private_key,
    resolve_credential,
)
from scripts.ci.github_rate_limit import GitHubRateLimitError, credentials_for_token, request


def github_request(
    method: str,
    path: str,
    token: str,
    *,
    accept: str = "application/vnd.github+json",
) -> tuple[int, Any]:
    try:
        response = request(
            method,
            f"https://api.github.com{path}",
            credentials=credentials_for_token(token),
            accept=accept,
            user_agent="codex-ai-review/1.1",
        )
        return response.status, response.payload
    except GitHubRateLimitError:
        return 429, {"message": "GitHub review credential is rate-limited"}


def load_review_context(
    repo: str, pr_number: int, read_token: str
) -> tuple[dict[str, Any], list[str], str]:
    status, pull_request = github_request("GET", f"/repos/{repo}/pulls/{pr_number}", read_token)
    if status != 200 or not isinstance(pull_request, dict):
        raise RuntimeError(f"Pull request lookup failed with HTTP {status}")
    if pull_request.get("state") != "open":
        raise RuntimeError("Pull request is not open")

    files: list[Any] = []
    for page in range(1, 101):
        status, batch = github_request(
            "GET",
            f"/repos/{repo}/pulls/{pr_number}/files?per_page=100&page={page}",
            read_token,
        )
        if status != 200 or not isinstance(batch, list):
            raise RuntimeError(f"Pull request files lookup failed with HTTP {status}")
        files.extend(batch)
        if len(batch) < 100:
            break
    else:
        raise RuntimeError("Pull request changed-file pagination did not terminate")

    expected_files = pull_request.get("changed_files")
    if not isinstance(expected_files, int) or expected_files != len(files):
        raise RuntimeError("Pull request changed-file listing is incomplete")

    file_names: list[str] = []
    diff_sections: list[str] = []
    patchless_files: list[tuple[str, str]] = []
    for item in files:
        if not isinstance(item, dict):
            continue
        filename = str(item.get("filename", "")).strip()
        if not filename:
            continue
        previous_filename = str(item.get("previous_filename") or filename).strip()
        file_names.append(filename)
        patch = item.get("patch")
        if isinstance(patch, str) and patch:
            diff_sections.append(
                f"diff --git a/{filename} b/{filename}\n"
                f"--- a/{filename}\n"
                f"+++ b/{filename}\n"
                f"{patch.rstrip()}"
            )
        else:
            patchless_files.append((previous_filename, filename))

    if patchless_files:
        status, full_diff = github_request(
            "GET",
            f"/repos/{repo}/pulls/{pr_number}",
            read_token,
            accept="application/vnd.github.v3.diff",
        )
        if status != 200 or not isinstance(full_diff, str) or not full_diff.strip():
            raise RuntimeError(f"Full diff unavailable with HTTP {status}")
        headers: set[tuple[str, str]] = set()
        for line in full_diff.splitlines():
            if not line.startswith("diff --git "):
                continue
            try:
                parts = shlex.split(line.removeprefix("diff --git "))
            except ValueError:
                continue
            if len(parts) == 2:
                headers.add((parts[0], parts[1]))
        missing = [
            filename
            for previous, filename in patchless_files
            if (f"a/{previous}", f"b/{filename}") not in headers
        ]
        if missing:
            raise RuntimeError(
                "Pull request full diff is incomplete; missing: " + ", ".join(missing)
            )
        return pull_request, file_names, full_diff

    diff = "\n".join(diff_sections)
    return pull_request, file_names, diff


def mint_review_token(repo: str) -> tuple[str, int]:
    app_id, _ = resolve_app_id()
    installation_id, _ = resolve_app_installation_id()
    private_key, _ = resolve_app_private_key()
    if not app_id or not installation_id or not private_key:
        raise RuntimeError("GitHub App credentials are incomplete")

    owner, name = repo.split("/", 1)
    app = GitHubApp(
        GitHubAppConfig(
            app_id=int(app_id),
            private_key_pem=private_key,
        )
    )
    token = app.get_installation_token(
        installation_id=int(installation_id),
        permissions={
            "contents": "read",
            "issues": "read",
            "pull_requests": "write",
            "metadata": "read",
        },
        repositories=[name],
        force_refresh=True,
    )
    if isinstance(token, dict):
        token_value = token.get("token")
        token_permissions = token.get("permissions")
    else:
        token_value = token.token
        token_permissions = token.permissions
    if not token_value:
        raise RuntimeError("GitHub App did not return a repository token")

    review_token = str(token_value)
    try:
        if (
            not isinstance(token_permissions, dict)
            or token_permissions.get("pull_requests") != "write"
        ):
            raise RuntimeError("GitHub App review token lacks pull_requests=write")
        status, repository = github_request("GET", f"/repos/{repo}", review_token)
        if status != 200 or not isinstance(repository, dict) or repository.get("full_name") != repo:
            raise RuntimeError("GitHub App review token is not bound to the target repository")
        return review_token, int(installation_id)
    except Exception:
        try:
            revoke_token(review_token)
        except Exception as cleanup_error:
            raise RuntimeError(
                "GitHub App review token validation and cleanup failed"
            ) from cleanup_error
        raise


def _github_blob_at_sha(repo: str, blob_sha: str, review_token: str) -> str:
    """Read a Git blob directly, bypassing the size-limited REST wrapper."""
    encoded_blob_sha = urllib.parse.quote(blob_sha, safe="")
    url = f"https://api.github.com/repos/{repo}/git/blobs/{encoded_blob_sha}"
    request_obj = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {review_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "codex-ai-review/1.1",
        },
    )
    try:
        with urllib.request.urlopen(request_obj, timeout=30) as response:
            payload = json.load(response)
    except (
        urllib.error.HTTPError,
        urllib.error.URLError,
        TimeoutError,
        json.JSONDecodeError,
        OSError,
    ):
        return ""
    if not isinstance(payload, dict):
        return ""
    content = payload.get("content")
    if not isinstance(content, str):
        return ""
    try:
        decoded = base64.b64decode(content)
        return decoded.decode("utf-8", errors="replace")
    except (ValueError, UnicodeDecodeError):
        return ""


def _github_file_at_sha(
    repo: str,
    path: str,
    head_sha: str,
    review_token: str,
) -> str:
    """Return a text file at the exact PR head SHA, or an empty string."""
    encoded_path = urllib.parse.quote(path, safe="/")
    encoded_sha = urllib.parse.quote(head_sha, safe="")
    status, payload = github_request(
        "GET",
        f"/repos/{repo}/contents/{encoded_path}?ref={encoded_sha}",
        review_token,
    )
    if status != 200 or not isinstance(payload, dict):
        return ""
    content = payload.get("content")
    if isinstance(content, str) and content:
        try:
            decoded = base64.b64decode(content)
            return decoded.decode("utf-8", errors="replace")
        except (ValueError, UnicodeDecodeError):
            return ""

    blob_sha = payload.get("sha")
    if not isinstance(blob_sha, str) or not blob_sha:
        return ""
    return _github_blob_at_sha(repo, blob_sha, review_token)


def _canonical_closeout_evidence_pass(
    repo: str,
    pr_number: int,
    head_sha: str,
    review_token: str,
) -> bool:
    """Return True when canonical PR-scoped closeout events bound to PR ancestry."""
    if not re.fullmatch(r"[0-9a-fA-F]{40}", str(head_sha).strip()):
        return False

    normalized_head = str(head_sha).strip().lower()
    pr_commit_shas: set[str] = set()
    for page in range(1, 101):
        status, commits = github_request(
            "GET",
            f"/repos/{repo}/pulls/{pr_number}/commits?per_page=100&page={page}",
            review_token,
        )
        if status != 200 or not isinstance(commits, list):
            return False
        pr_commit_shas.update(
            str(item.get("sha", "")).strip().lower()
            for item in commits
            if isinstance(item, dict)
            and re.fullmatch(r"[0-9a-fA-F]{40}", str(item.get("sha", "")).strip())
        )
        if normalized_head in pr_commit_shas or len(commits) < 100:
            break
    else:
        return False

    allowed_shas = set(pr_commit_shas)
    allowed_shas.add(normalized_head)
    status, commit_payload = github_request(
        "GET",
        f"/repos/{repo}/commits/{normalized_head}",
        review_token,
    )
    if status == 200 and isinstance(commit_payload, dict):
        for parent in commit_payload.get("parents", []):
            if not isinstance(parent, dict):
                continue
            parent_sha = str(parent.get("sha", "")).strip().lower()
            if re.fullmatch(r"[0-9a-fA-F]{40}", parent_sha):
                allowed_shas.add(parent_sha)

    status, payload = github_request(
        "GET",
        f"/repos/{repo}/contents/.codex/sessions/{pr_number}?ref={normalized_head}",
        review_token,
    )
    if status != 200 or not isinstance(payload, list):
        return False

    for item in payload:
        if not isinstance(item, dict):
            continue
        path = str(item.get("path") or "").strip()
        if not path.endswith(".json"):
            continue
        text = _github_file_at_sha(repo, path, normalized_head, review_token)
        try:
            event = json.loads(text)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        if str(event.get("pr_number", "")) != str(pr_number):
            continue
        if str(event.get("kind") or "").strip() != "closeout":
            continue
        event_head = str(event.get("head_sha", "")).strip().lower()
        if event_head not in allowed_shas:
            continue
        mutation_flags = event.get("mutation_flags")
        mutation_flags = mutation_flags if isinstance(mutation_flags, dict) else {}
        if mutation_flags.get("append_pda") is True:
            continue
        if mutation_flags.get("append_accountability") is True:
            continue
        if mutation_flags.get("append_changelog") is True:
            continue
        return True
    return False


def _closeout_evidence_pass(
    repo: str,
    pr_number: int,
    head_sha: str,
    review_token: str,
) -> bool:
    """Require canonical closeout evidence, retaining live-file compatibility fallback."""
    if _canonical_closeout_evidence_pass(repo, pr_number, head_sha, review_token):
        return True
    changelog = _github_file_at_sha(repo, "CHANGELOG.md", head_sha, review_token)
    accountability = _github_file_at_sha(
        repo,
        "docs/accountability/AGENT_ACCOUNTABILITY_REPORT.md",
        head_sha,
        review_token,
    )
    pda = _github_file_at_sha(
        repo,
        ".codex/aftermath/pda_iterations.jsonl",
        head_sha,
        review_token,
    )
    pr_token = str(pr_number)

    normalized_head = str(head_sha).strip().lower()
    if not re.fullmatch(r"[0-9a-fA-F]{40}", normalized_head):
        return False

    pr_commit_shas: set[str] = set()
    for page in range(1, 101):
        status, pr_commits = github_request(
            "GET",
            f"/repos/{repo}/pulls/{pr_number}/commits?per_page=100&page={page}",
            review_token,
        )
        if status != 200 or not isinstance(pr_commits, list):
            return False
        pr_commit_shas.update(
            str(item.get("sha", "")).strip().lower()
            for item in pr_commits
            if isinstance(item, dict)
            and re.fullmatch(r"[0-9a-fA-F]{40}", str(item.get("sha", "")).strip())
        )
        if normalized_head in pr_commit_shas or len(pr_commits) < 100:
            break
    else:
        return False
    if normalized_head not in pr_commit_shas:
        return False

    allowed_shas = set(pr_commit_shas)
    allowed_shas.add(normalized_head)
    status, commit_payload = github_request(
        "GET",
        f"/repos/{repo}/commits/{normalized_head}",
        review_token,
    )
    if status == 200 and isinstance(commit_payload, dict):
        parents = commit_payload.get("parents")
        if isinstance(parents, list):
            for parent in parents:
                if not isinstance(parent, dict):
                    continue
                parent_sha = str(parent.get("sha", "")).strip().lower()
                if parent_sha in pr_commit_shas:
                    allowed_shas.add(parent_sha)

    sha_pattern = re.compile(r"\b[0-9a-fA-F]{40}\b")

    def sha_in_record(record: str) -> bool:
        return any(match.group(0).lower() in allowed_shas for match in sha_pattern.finditer(record))

    changelog_pass = False
    if "## [Unreleased]" in changelog:
        after = changelog[changelog.index("## [Unreleased]") + len("## [Unreleased]") :]
        next_version = re.search(r"\n##\s+", after)
        unreleased = after if next_version is None else after[: next_version.start()]
        for paragraph in re.split(r"\n(?=###\s)", unreleased):
            if re.search(
                rf"\bPR\s*#?\s*{re.escape(pr_token)}\b", paragraph, re.IGNORECASE
            ) and sha_in_record(paragraph):
                changelog_pass = True
                break

    accountability_pass = False
    accountability_lines = accountability.splitlines()
    heading_indexes = [
        index
        for index, line in enumerate(accountability_lines)
        if re.match(r"^\s*#{1,6}\s+(?:SESSION SUMMARY\b|Session\b)", line, re.IGNORECASE)
    ]
    for position, start in enumerate(heading_indexes):
        end = (
            heading_indexes[position + 1]
            if position + 1 < len(heading_indexes)
            else len(accountability_lines)
        )
        record = "\n".join(accountability_lines[start:end])
        if re.search(
            rf"\bPR\s*#?\s*{re.escape(pr_token)}\b", record, re.IGNORECASE
        ) and sha_in_record(record):
            accountability_pass = True
            break

    pda_pass = False
    for line in pda.splitlines():
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(entry, dict):
            continue
        if str(entry.get("pr_number", "")) == pr_token and sha_in_record(line):
            pda_pass = True
            break

    return bool(changelog_pass and accountability_pass and pda_pass)


def _build_azimuthal_gate(
    repo: str,
    pr_number: int,
    pull_request: dict[str, Any],
    head_sha: str,
    review_token: str,
) -> dict[str, Any]:
    """Build the exact-SHA evidence gate enforced before APPROVE publication."""
    from scripts.ci.mission_preflight import preflight

    base_ref = str((pull_request.get("base") or {}).get("ref") or "")
    report = preflight(repo, pr_number, base_ref or "main", head_sha)
    gate = report.get("gate") or {}
    required = gate.get("required_check") or {}
    blockers: list[str] = []

    if report.get("sha_match") is not True:
        blockers.append("preflight head SHA does not match exact requested SHA")
    if str(report.get("head_sha") or "").lower() != str(head_sha).lower():
        blockers.append("preflight head SHA mismatch")

    unresolved = int(report.get("unresolved_threads", 0) or 0)
    if unresolved > 0:
        blockers.append(f"unresolved review threads: {unresolved}")
    if not gate.get("branch_freshness", {}).get("pass", False):
        blockers.append("branch is not fresh against base")
    if not gate.get("mergeability", {}).get("mergeable", False):
        blockers.append("pull request mergeability is not true")
    if not required.get("pass", False):
        blockers.append(str(required.get("reason") or "required checks not terminal-green"))
    if not report.get("auth", {}).get("write_eligible", False):
        blockers.append("review authority is not write-eligible")
    if not _closeout_evidence_pass(repo, pr_number, head_sha, review_token):
        blockers.append("missing exact-SHA PR closeout evidence")

    return {
        "passed": not blockers,
        "blockers": blockers,
        "head_sha": head_sha,
        "unresolved_threads": unresolved,
        "required_checks_pass": bool(required.get("pass", False)),
        "branch_fresh": bool(gate.get("branch_freshness", {}).get("pass", False)),
        "mergeability": bool(gate.get("mergeability", {}).get("mergeable", False)),
    }


def revoke_token(token: str) -> bool:
    status, _ = github_request("DELETE", "/installation/token", token)
    if status != 204:
        raise RuntimeError(f"GitHub App token revocation failed with HTTP {status}")
    return True


def _verify_publication_actor(repo: str) -> dict[str, str]:
    """Fail closed unless the live write credential resolves as the sole maintainer."""
    credential = resolve_credential("pull_request_write", repository=repo)
    status, payload = github_request("GET", "/user", credential.token)
    if status != 200 or not isinstance(payload, dict):
        raise RuntimeError("Authenticated GitHub publication identity is unavailable")
    actor = str(payload.get("login") or "").strip()
    if actor != "mbaetiong":
        raise RuntimeError(
            f"Refusing GitHub publication: authenticated actor is {actor or 'unknown'}, expected mbaetiong"
        )
    return {"actor": actor, "source": credential.source}


async def execute_review(
    repo: str,
    pr_number: int,
    pull_request: dict[str, Any],
    file_names: list[str],
    diff: str,
    review_token: str,
    agent_review_routing: dict[str, Any] | None = None,
    *,
    approve: bool = False,
) -> dict[str, Any]:
    head_sha = str((pull_request.get("head") or {}).get("sha", ""))

    def head_is_current(context: Any) -> bool:
        status, current = github_request("GET", f"/repos/{repo}/pulls/{pr_number}", review_token)
        return (
            status == 200
            and isinstance(current, dict)
            and str((current.get("head") or {}).get("sha", "")) == head_sha
            and context.head_sha == head_sha
        )

    reviewer = CodexQuantumReviewer(
        {
            "token": review_token,
            "base_url": "https://api.github.com",
            "timeout": 30,
            "max_retries": 3,
        },
        head_verifier=head_is_current,
    )

    def azimuthal_gate_recheck() -> dict[str, Any]:
        return _build_azimuthal_gate(
            repo,
            pr_number,
            pull_request,
            head_sha,
            review_token,
        )

    azimuthal_gate = azimuthal_gate_recheck()
    routing = agent_review_routing or {
        "model": "MAI Code 2 Flash",
        "effort": "max",
        "context_window": "1M",
        "lanes": [
            "intent-and-ordinary-path",
            "adversarial-boundaries",
            "current-sha-evidence",
            "publication-safety",
        ],
        "execution": "parallel-and-sequential",
        "execution_state": "metadata-only",
        "model_invocation": "not-selected",
        "review_mode": "adversarial-current-sha-comment",
    }
    adversarial_review: dict[str, Any] = {
        "passed": False,
        "head_sha": head_sha,
        "blocking_findings": "unavailable",
        "routing": routing,
        "reason": "adversarial review collection unavailable",
    }
    try:
        from scripts.ci.github_pr_adversarial_review import (
            collect_live_pr_context,
            run_adversarial_pr_review,
        )

        context = collect_live_pr_context(repo, pr_number, sha=head_sha)
        result = run_adversarial_pr_review(
            context,
            supplied={"agent_review_routing": routing},
        )
        candidate = result.get("adversarial_review")
        if isinstance(candidate, dict):
            adversarial_review = candidate
    except (OSError, RuntimeError, ValueError) as exc:
        adversarial_review["reason"] = (
            f"adversarial review collection unavailable: {exc.__class__.__name__}"
        )

    event = {
        "action": "initial_review",
        "repository": {"full_name": repo},
        "pull_request": pull_request,
        "files_changed": file_names,
        "diff": diff,
        "azimuthal_gate": azimuthal_gate,
        "azimuthal_gate_recheck": azimuthal_gate_recheck,
        "agent_review_routing": routing,
        "adversarial_review": adversarial_review,
        "review_event": "APPROVE" if approve else "COMMENT",
    }
    return await reviewer.handle_event(event)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default="Aries-Serpent/_codex_")
    parser.add_argument("--pr", required=True, type=int)
    parser.add_argument("--sha", help="Require this exact 40-character pull-request head SHA")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--approve",
        action="store_true",
        help="Publish an APPROVE review through a gated GitHub App installation token",
    )
    parser.add_argument(
        "--agent-model",
        choices=("MAI Code 2 Flash",),
        default="MAI Code 2 Flash",
        help="Metadata-only model preference; does not select or invoke a hosted model",
    )
    parser.add_argument("--effort", choices=("max",), default="max")
    parser.add_argument("--context-window", choices=("1M",), default="1M")
    args = parser.parse_args()

    if args.sha and not re.fullmatch(r"[0-9a-fA-F]{40}", args.sha):
        parser.error("--sha must be a 40-character commit SHA")

    read_token, token_source = get_token(required_elevated=True)
    pull_request, file_names, diff = load_review_context(args.repo, args.pr, str(read_token))
    head_sha = str((pull_request.get("head") or {}).get("sha", ""))
    if args.sha and head_sha.casefold() != args.sha.casefold():
        raise RuntimeError("Pull request head SHA changed from the requested SHA")

    summary = {
        "pr": args.pr,
        "repo": args.repo,
        "head_sha": head_sha,
        "read_token_source": token_source,
        "changed_files": len(file_names),
        "diff_bytes": len(diff.encode("utf-8")),
        "dry_run": args.dry_run,
    }
    routing = {
        "model": args.agent_model,
        "effort": args.effort,
        "context_window": args.context_window,
        "lanes": [
            "intent-and-ordinary-path",
            "adversarial-boundaries",
            "current-sha-evidence",
            "publication-safety",
        ],
        "execution": "parallel-and-sequential",
        "execution_state": "metadata-only",
        "model_invocation": "not-selected",
        "review_mode": "adversarial-current-sha-comment",
    }
    summary["agent_review_routing"] = routing
    if args.dry_run:
        print(json.dumps(summary, sort_keys=True))
        return 0

    review_token: str | None = None
    try:
        if args.approve:
            review_token, installation_id = mint_review_token(args.repo)
            publication_actor = {
                "actor": "github-app-installation",
                "source": "_GITHUB_APP_*",
                "installation_id": str(installation_id),
            }
        else:
            publication_actor = _verify_publication_actor(args.repo)
            review_token = resolve_credential(
                "pull_request_write",
                repository=args.repo,
            ).token
    except (RuntimeError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, sort_keys=True))
        return 1
    summary["publication_actor"] = publication_actor

    try:
        result = asyncio.run(
            execute_review(
                args.repo,
                args.pr,
                pull_request,
                file_names,
                diff,
                str(review_token),
                routing,
                approve=args.approve,
            )
        )
    finally:
        if args.approve and review_token:
            try:
                revoke_token(review_token)
            except RuntimeError:
                pass
    print(json.dumps({**summary, "review_result": result}, sort_keys=True))
    if result.get("status") != "review_complete":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
