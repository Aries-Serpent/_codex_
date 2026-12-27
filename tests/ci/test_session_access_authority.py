import json
import subprocess
from dataclasses import asdict
from unittest.mock import Mock
from urllib.error import URLError

from scripts.ci import session_access_probe as probe
from scripts.ci._token_resolver import CredentialResolution


def test_authority_manifest_classifies_failures_and_selects_redacted_actor() -> None:
    selected_token = "selected-token-fixture"
    invalid_token = "invalid-token-fixture"

    def request(url: str, token: str, timeout: int):
        assert timeout == probe.HTTP_TIMEOUT
        if token == invalid_token:
            return {"message": "Bad credentials"}, 401, {}
        if url.endswith("/user"):
            return {"login": "octocat"}, 200, {}
        if url.endswith("/repos/example/project"):
            return (
                {
                    "full_name": "example/project",
                    "permissions": {"admin": False, "push": True, "pull": True},
                },
                200,
                {},
            )
        if "/pulls?" in url:
            return [], 200, {}
        if "/actions/runs?" in url:
            return {"message": "Resource not accessible"}, 403, {}
        if "/check-runs?" in url:
            raise URLError("offline")
        if "/protection" in url:
            return {"message": "Not Found"}, 404, {}
        if "/environments?" in url:
            return {"message": "Resource protected by policy"}, 403, {}
        raise AssertionError(f"unexpected probe URL: {url}")

    authority = probe.build_authority_manifest(
        [
            (invalid_token, "REJECTED_SOURCE", False),
            (selected_token, "SELECTED_SOURCE", True),
        ],
        "example",
        "project",
        request=request,
    )

    assert authority.selected_actor == "octocat"
    assert authority.selected_source == "SELECTED_SOURCE"
    assert authority.repository_permissions == {
        "admin": False,
        "push": True,
        "pull": True,
    }
    matrix = authority.capability_matrix
    assert matrix["repository.read"].state == "verified"
    assert matrix["pull_requests.read"].state == "verified"
    assert matrix["actions_runs.read"].state == "operation_denied"
    assert matrix["checks.read"].state == "transport_failure"
    assert matrix["branch_protection.read"].state == "protected_resource"
    assert matrix["environments.read"].state == "protected_resource"
    assert authority.operation_plan["pull_request.close"].state == "unverified"
    assert authority.operation_plan["branch.push"].state == "unverified"
    assert authority.operation_plan["pull_request.merge"].state == "requires_current_sha_evidence"
    assert authority.operation_plan["deployment.execute"].state == "requires_protected_controls"
    assert authority.operation_plan["admin_write"].state == "unverified"
    assert authority.operation_plan["admin_write"].required_permission == "administration:write"
    assert authority.credentials[0].state == "invalid_credential"
    assert authority.freshness_ttl_seconds == 300
    assert authority.observed_at.endswith("Z")
    assert authority.fresh_until > authority.observed_at

    serialized = json.dumps(asdict(authority), sort_keys=True)
    assert invalid_token not in serialized
    assert selected_token not in serialized
    assert '"SELECTED_SOURCE"' in serialized


def test_authority_manifest_does_not_claim_capability_without_repository_access() -> None:
    calls: list[str] = []

    def request(url: str, token: str, timeout: int):
        calls.append(url)
        if url.endswith("/user"):
            return {"login": "limited"}, 200, {}
        return {"message": "not found"}, 404, {}

    authority = probe.build_authority_manifest(
        [("opaque-credential-fixture", "GITHUB_TOKEN", False)],
        "example",
        "private",
        request=request,
    )

    assert authority.selected_actor is None
    assert authority.selected_source is None
    assert authority.credentials[0].state == "protected_resource"
    assert all(item.state == "not_probed" for item in authority.capability_matrix.values())
    assert len(calls) == 1


def test_runtime_only_authority_context_never_touches_tracked_sinks(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("CODEX_RUNTIME_DIR", str(tmp_path / "runtime"))

    manifest = probe.AccessManifest(
        generated_at="2026-12-16T00:00:00Z",
        session_sha="f" * 40,
        branch="main",
        repo="Aries-Serpent/_codex_",
        rest=probe.MethodStatus(False, "fixture"),
        graphql=probe.MethodStatus(False, "fixture"),
        gh_cli=probe.MethodStatus(False, "fixture"),
        codeql_cli=probe.MethodStatus(False, "fixture"),
        playwright=probe.MethodStatus(False, "fixture"),
        scanning_api=probe.MethodStatus(False, "fixture"),
        mcp_github=probe.MethodStatus(False, "fixture"),
        authority=probe.AuthorityManifest(
            observed_at="2026-12-16T00:00:00Z",
            fresh_until="2026-12-16T00:05:00Z",
            freshness_ttl_seconds=300,
            selected_actor="owner",
            selected_source="CODEX_MASTER_KEY",
        ),
    )

    probe.write_runtime_context(manifest)

    runtime_manifest = tmp_path / "runtime" / "session_access_manifest.json"
    runtime_authority = tmp_path / "runtime" / "session_authority.json"
    assert runtime_manifest.is_file()
    assert runtime_authority.is_file()
    assert json.loads(runtime_manifest.read_text())["branch"] == "main"
    assert (
        json.loads(runtime_authority.read_text())["authority"]["selected_source"]
        == "CODEX_MASTER_KEY"
    )


def test_authority_manifest_accepts_installation_token_without_user_identity() -> None:
    def request(url: str, token: str, timeout: int):
        if url.endswith("/user"):
            return {"message": "Resource not accessible by integration"}, 403, {}
        if url.endswith("/repos/example/project"):
            return (
                {
                    "full_name": "example/project",
                    "permissions": {"push": True, "pull": True},
                },
                200,
                {},
            )
        return [], 200, {}

    authority = probe.build_authority_manifest(
        [("installation-token", "GITHUB_TOKEN", False)],
        "example",
        "project",
        request=request,
    )

    assert authority.selected_source == "GITHUB_TOKEN"
    assert authority.selected_actor is None
    assert authority.repository_permissions["push"] is True


def test_token_inventory_never_contains_token_fragments() -> None:
    info = probe.TokenInfo(source_var="GH_TOKEN", is_elevated=False)

    assert json.loads(json.dumps(asdict(info))) == {
        "source_var": "GH_TOKEN",
        "is_elevated": False,
        "rate_limits": {},
        "scopes": [],
        "error": "",
    }


def test_authority_failure_classifier_keeps_transport_separate_from_denial() -> None:
    assert probe._authority_state(0, {}) == "transport_failure"
    assert probe._authority_state(401, {}) == "invalid_credential"
    assert probe._authority_state(403, {"message": "admin required"}) == "operation_denied"
    assert (
        probe._authority_state(403, {"message": "SAML enforcement required"})
        == "protected_resource"
    )


def test_run_probe_prefers_current_checkout_context(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_REF_NAME", "stale-task-branch")
    monkeypatch.setenv("GITHUB_SHA", "stale-sha")
    monkeypatch.setattr(
        probe,
        "_local_git_value",
        lambda *args: "copilot/current" if args[0] == "branch" else "f" * 40,
    )
    monkeypatch.setattr(
        probe,
        "probe_token",
        lambda *args, **kwargs: probe.TokenInfo(source_var="GH_TOKEN", is_elevated=False),
    )
    monkeypatch.setattr(
        probe,
        "probe_rest",
        lambda *args, **kwargs: (probe.MethodStatus(False, "fixture"), "", 0, 0),
    )
    monkeypatch.setattr(
        probe,
        "probe_graphql",
        lambda *args, **kwargs: (probe.MethodStatus(False, "fixture"), 0),
    )
    monkeypatch.setattr(
        probe, "probe_gh_cli", lambda credential: probe.MethodStatus(False, "fixture")
    )
    monkeypatch.setattr(probe, "probe_codeql", lambda: probe.MethodStatus(False, "fixture"))
    monkeypatch.setattr(probe, "probe_playwright", lambda: probe.MethodStatus(False, "fixture"))
    monkeypatch.setattr(
        probe, "probe_scanning_api", lambda *args: probe.MethodStatus(False, "fixture")
    )
    monkeypatch.setattr(probe, "probe_repo_context", lambda *args: ("f" * 40, []))
    monkeypatch.setattr(probe, "_branch_drift", lambda: ("LOW", 0))
    monkeypatch.setattr(
        probe,
        "build_authority_manifest",
        lambda *args, **kwargs: probe.AuthorityManifest(
            observed_at="2026-01-01T00:00:00Z",
            fresh_until="2026-01-01T00:05:00Z",
            freshness_ttl_seconds=300,
        ),
    )

    manifest = probe.run_probe(
        owner="Aries-Serpent",
        repo="_codex_",
        credential_resolver=lambda: [],
    )

    assert manifest.branch == "copilot/current"
    assert manifest.head_sha == "f" * 40


def test_gh_probe_uses_selected_authenticated_credential(monkeypatch) -> None:
    credential = CredentialResolution(
        token="selected",
        source="CODEX_MASTER_KEY",
        operation="read",
        scopes=("repo",),
    )
    run = Mock(
        side_effect=[
            subprocess.CompletedProcess(["gh", "version"], 0, "gh version fixture", ""),
            subprocess.CompletedProcess(["gh", "auth", "status"], 0, "ok", ""),
            subprocess.CompletedProcess(["gh", "api"], 0, "5000", ""),
        ]
    )
    monkeypatch.setattr(probe.shutil, "which", lambda command: "/usr/bin/gh")
    monkeypatch.setattr(probe.subprocess, "run", run)
    monkeypatch.setattr(probe, "run_gh", run)

    status = probe.probe_gh_cli(credential)

    assert status.available is True
    credential_calls = [call for call in run.call_args_list if call.kwargs.get("credential")]
    assert len(credential_calls) == 2
    assert all(call.kwargs["credential"] is credential for call in credential_calls)
    assert all(call.kwargs["operation"] == "read" for call in credential_calls)


def test_run_probe_passes_only_selected_verified_token_to_repo_context(monkeypatch) -> None:
    seen_tokens = []
    selected = ("valid", "CODEX_BACKUP_KEY", True)
    monkeypatch.setattr(
        probe,
        "build_authority_manifest",
        lambda *args, **kwargs: probe.AuthorityManifest(
            observed_at="2026-01-01T00:00:00Z",
            fresh_until="2026-01-01T00:05:00Z",
            freshness_ttl_seconds=300,
            selected_actor="owner",
            selected_source="CODEX_BACKUP_KEY",
            credentials=[
                probe.CredentialAuthority("CODEX_MASTER_KEY", None, "invalid_credential"),
                probe.CredentialAuthority("CODEX_BACKUP_KEY", "owner", "verified"),
            ],
        ),
    )
    monkeypatch.setattr(
        probe,
        "probe_token",
        lambda *args, **kwargs: probe.TokenInfo(source_var=args[1], is_elevated=args[2]),
    )
    monkeypatch.setattr(
        probe, "probe_rest", lambda *args: (probe.MethodStatus(False, "fixture"), "", 0, 0)
    )
    monkeypatch.setattr(
        probe, "probe_graphql", lambda *args: (probe.MethodStatus(False, "fixture"), 0)
    )
    monkeypatch.setattr(probe, "probe_gh_cli", lambda *args: probe.MethodStatus(False, "fixture"))
    monkeypatch.setattr(probe, "probe_codeql", lambda: probe.MethodStatus(False, "fixture"))
    monkeypatch.setattr(probe, "probe_playwright", lambda: probe.MethodStatus(False, "fixture"))
    monkeypatch.setattr(
        probe, "probe_scanning_api", lambda *args: probe.MethodStatus(False, "fixture")
    )
    monkeypatch.setattr(probe, "_branch_drift", lambda: ("LOW", 0))

    def repo_context(tokens, *_args):
        seen_tokens.extend(tokens)
        return ("a" * 40, [])

    monkeypatch.setattr(probe, "probe_repo_context", repo_context)

    probe.run_probe(
        credential_resolver=lambda: [
            ("invalid", "CODEX_MASTER_KEY", True),
            selected,
        ]
    )

    assert seen_tokens == [selected]
