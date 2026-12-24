from pathlib import Path
import subprocess
from unittest.mock import Mock

import pytest

from scripts.ci import validate_token_utility_adoption as adoption
from scripts.ci import autonomous_rag_context as rag
from scripts.ci._token_resolver import CredentialResolution


def _fixture_tree(tmp_path: Path, content: str) -> Path:
    target = tmp_path / "scripts" / "ci" / "autonomous_rag_context.py"
    target.parent.mkdir(parents=True)
    target.write_text(content, encoding="utf-8")
    return tmp_path


def test_session_critical_gate_rejects_import_only_or_direct_gh(monkeypatch, tmp_path):
    root = _fixture_tree(
        tmp_path,
        """
from scripts.ci._token_resolver import resolve_credential
import subprocess
subprocess.run(
    ["gh", "api", "/user"],
    check=False,
)
# run_gh(["api", "/user"]) is only a comment and does not satisfy the gate
""",
    )
    monkeypatch.setattr(
        adoption, "SESSION_CRITICAL_SCRIPTS", ("scripts/ci/autonomous_rag_context.py",)
    )

    with pytest.raises(SystemExit) as exc:
        _run_main(monkeypatch, root)
    assert exc.value.code == 1


def test_session_critical_gate_rejects_imported_subprocess_alias(monkeypatch, tmp_path):
    root = _fixture_tree(
        tmp_path,
        """
from scripts.ci._token_resolver import resolve_credential, run_gh
from subprocess import run as subprocess_run
credential = resolve_credential("read")
run_gh(["api", "/user"], operation="read", credential=credential)
subprocess_run(
    ["gh", "api", "/user"],
    check=False,
)
""",
    )
    monkeypatch.setattr(
        adoption, "SESSION_CRITICAL_SCRIPTS", ("scripts/ci/autonomous_rag_context.py",)
    )

    with pytest.raises(SystemExit) as exc:
        _run_main(monkeypatch, root)
    assert exc.value.code == 1


def test_session_critical_gate_rejects_missing_required_script(monkeypatch, tmp_path):
    monkeypatch.setattr(
        adoption,
        "SESSION_CRITICAL_SCRIPTS",
        ("scripts/ci/does_not_exist.py",),
    )

    with pytest.raises(SystemExit) as exc:
        _run_main(monkeypatch, tmp_path)
    assert exc.value.code == 1


def test_session_critical_gate_accepts_resolver_and_safe_wrapper(monkeypatch, tmp_path):
    root = _fixture_tree(
        tmp_path,
        """
from scripts.ci._token_resolver import resolve_credential, run_gh
credential = resolve_credential("read")
run_gh(["api", "/user"], operation="read", credential=credential)
""",
    )
    monkeypatch.setattr(
        adoption, "SESSION_CRITICAL_SCRIPTS", ("scripts/ci/autonomous_rag_context.py",)
    )

    with pytest.raises(SystemExit) as exc:
        _run_main(monkeypatch, root)
    assert exc.value.code == 0


def _run_main(monkeypatch, root: Path):
    import sys

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "validate_token_utility_adoption.py",
            "--session-critical",
            "--dir",
            str(root),
        ],
    )
    return adoption.main()


def test_rag_uses_validated_credential_for_rest_and_gh(monkeypatch):
    credential = CredentialResolution(
        token="selected",
        source="CODEX_BACKUP_KEY",
        operation="read",
        scopes=("repo",),
    )
    monkeypatch.setattr(rag, "_read_credential", lambda: credential)
    run_gh = Mock(return_value=subprocess.CompletedProcess(["gh", "api"], 0, '{"ok": true}', ""))
    monkeypatch.setattr(rag, "run_gh", run_gh)
    fetcher = rag.TrickleDownFetcher(rag.AccessStrategy(methods=["gh_cli", "rest"]))

    assert fetcher._best_token() == "selected"
    assert fetcher._gh_cli(["api", "/user"]) == {"ok": True}
    run_gh.assert_called_once_with(
        ["api", "/user"],
        operation="read",
        credential=credential,
        timeout=20,
    )


def test_rag_honors_manifest_selected_token_source(monkeypatch):
    selected = CredentialResolution(
        token="selected",
        source="CODEX_BACKUP_KEY",
        operation="read",
        scopes=("repo",),
    )
    seen = []

    def resolve(operation, *, preferred_source=None):
        seen.append((operation, preferred_source))
        return selected

    monkeypatch.setattr(rag, "resolve_credential", resolve)
    fetcher = rag.TrickleDownFetcher(
        rag.AccessStrategy(methods=["rest"], best_token_var="CODEX_BACKUP_KEY")
    )

    assert fetcher._best_token() == "selected"
    assert seen == [("read", "CODEX_BACKUP_KEY")]
