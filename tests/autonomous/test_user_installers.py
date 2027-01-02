"""Offline tests for user-local devcontainer runtime installers."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

from scripts.autonomous import install_copilot_cli_user, install_gh_user, launch_playwright_mcp

ROOT = Path(__file__).resolve().parents[2]
NODE_INSTALLER = ROOT / "scripts" / "autonomous" / "install_node_user.sh"
CHROMIUM_INSTALLER = ROOT / "scripts" / "autonomous" / "install_chromium_user.sh"
POST_START = ROOT / ".devcontainer" / "scripts" / "post-start.sh"
POST_CREATE = ROOT / ".devcontainer" / "scripts" / "post-create.sh"
UPDATE_CONTENT = ROOT / ".devcontainer" / "scripts" / "update-content.sh"
ON_CREATE = ROOT / ".devcontainer" / "scripts" / "on-create.sh"


def write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def isolated_path(bin_dir: Path) -> str:
    return f"{bin_dir}:/usr/bin:/bin"


def test_gh_installer_uses_literal_release_urls(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    urls: list[str] = []

    class Response:
        def __enter__(self) -> "Response":
            return self

        def __exit__(self, *args: Any) -> None:
            return None

        def read(self) -> bytes:
            return b"artifact"

    def fake_urlopen(request: Any, timeout: int) -> Response:
        assert timeout == 30
        urls.append(request.full_url)
        return Response()

    monkeypatch.setattr(install_gh_user.urllib.request, "urlopen", fake_urlopen)

    install_gh_user.download_archive("amd64", tmp_path / "amd64.tar.gz")
    install_gh_user.download_archive("arm64", tmp_path / "arm64.tar.gz")

    assert urls == [
        "https://github.com/cli/cli/releases/download/v2.83.0/gh_2.83.0_linux_amd64.tar.gz",
        "https://github.com/cli/cli/releases/download/v2.83.0/gh_2.83.0_linux_arm64.tar.gz",
    ]
    with pytest.raises(RuntimeError):
        install_gh_user.download_archive("unexpected", tmp_path / "invalid.tar.gz")


def test_copilot_installer_reuses_existing_user_binary(tmp_path: Path) -> None:
    home = tmp_path / "home"
    target = home / ".local" / "opt" / "codex-copilot" / "bin" / "copilot"
    target.parent.mkdir(parents=True)
    write_executable(target, "#!/usr/bin/env bash\nprintf 'GitHub Copilot CLI 1.0.119.\\n'\n")

    env = os.environ | {"HOME": str(home)}
    result = subprocess.run(
        [sys.executable, "scripts/autonomous/install_copilot_cli_user.py"],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "already installed" in result.stdout
    assert (home / ".local" / "bin" / "copilot").resolve() == target


def test_copilot_installer_reinstalls_when_requested_version_differs(tmp_path: Path) -> None:
    home = tmp_path / "home"
    target = home / ".local" / "opt" / "codex-copilot" / "bin" / "copilot"
    target.parent.mkdir(parents=True)
    write_executable(target, "#!/usr/bin/env bash\nprintf 'GitHub Copilot CLI 1.0.118.\\n'\n")

    env = os.environ | {"HOME": str(home), "CODEX_COPILOT_CLI_VERSION": "1.0.119"}
    result = subprocess.run(
        [sys.executable, "scripts/autonomous/install_copilot_cli_user.py"],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert "already installed" not in result.stdout


def test_copilot_installer_finds_supported_node(tmp_path: Path) -> None:
    home = tmp_path / "home"
    node_dir = home / ".local" / "opt" / "codex-node" / "bin"
    node_dir.mkdir(parents=True)
    for name, output in (("node", "v24.22.3"), ("npm", "11.11.0"), ("npx", "11.11.0")):
        write_executable(node_dir / name, f"#!/usr/bin/env bash\nprintf '{output}\\n'\n")

    monkeypatch_env = os.environ | {"HOME": str(home)}
    old_environ = os.environ.copy()
    os.environ.clear()
    os.environ.update(monkeypatch_env)
    try:
        node, npm, npx = install_copilot_cli_user.find_node()
    finally:
        os.environ.clear()
        os.environ.update(old_environ)

    assert node == node_dir / "node"
    assert npm == node_dir / "npm"
    assert npx == node_dir / "npx"


def test_portable_playwright_launcher_resolves_user_runtime(tmp_path: Path) -> None:
    home = tmp_path / "home"
    npx = home / ".local" / "bin" / "npx"
    chromium = home / ".local" / "bin" / "chromium"
    npx.parent.mkdir(parents=True)
    write_executable(npx, "#!/usr/bin/env bash\nprintf '11.11.0\\n'\n")
    write_executable(chromium, "#!/usr/bin/env bash\nprintf 'Chromium 149.0.7827.53\\n'\n")

    old_environ = os.environ.copy()
    os.environ.clear()
    os.environ.update(
        {
            "HOME": str(home),
            "CODEX_NPX_BIN": str(npx),
            "CODEX_CHROMIUM_EXECUTABLE": str(chromium),
        }
    )
    try:
        assert launch_playwright_mcp.resolve_npx() == npx
        assert launch_playwright_mcp.resolve_chromium() == chromium
    finally:
        os.environ.clear()
        os.environ.update(old_environ)


def test_mcp_config_uses_vscode_environment_substitutions_and_inherited_path() -> None:
    config = json.loads((ROOT / ".vscode" / "mcp.json").read_text(encoding="utf-8"))

    github = config["servers"]["github"]
    assert github["headers"]["Authorization"] == "Bearer ${env:CODEX_GITHUB_MCP_TOKEN}"

    path = config["servers"]["playwright"]["env"]["PATH"]
    assert "${env:HOME}" in path
    assert "${env:PATH}" in path
    assert "${HOME}" not in path

    root_config = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))
    root_github = root_config["mcpServers"]["github"]
    assert root_github["headers"]["Authorization"] == "Bearer ${env:CODEX_GITHUB_MCP_TOKEN}"

    root_path = root_config["mcpServers"]["playwright"]["env"]["PATH"]
    assert "${env:HOME}" in root_path
    assert "${env:PATH}" in root_path

    brain = config["servers"]["codex-cognitive-brain"]
    assert brain["env"]["CODEX_CLI_API_URL"] == "http://127.0.0.1:8765"
    assert brain["env"]["PYTHONPATH"] == "${workspaceFolder}/src"
    root_brain = root_config["mcpServers"]["codex-cognitive-brain"]
    assert root_brain["args"] == ["scripts/autonomous/mcp_server.py"]


def test_default_codespace_setup_uses_one_lean_python_environment() -> None:
    update_content = UPDATE_CONTENT.read_text(encoding="utf-8")
    post_create = POST_CREATE.read_text(encoding="utf-8")
    devcontainer = (ROOT / ".devcontainer" / "devcontainer.json").read_text(encoding="utf-8")

    assert "uv sync --frozen --extra codespace" in update_content
    forbidden = (
        ".venv_agent",
        "--extra dev",
        "--extra brain-api",
        "install_node_user.sh",
        "install_copilot_cli_user.py",
        "install_chromium_user.sh",
        "npm ci",
        "cargo build --release",
    )
    combined = "\n".join((update_content, post_create, devcontainer))
    assert not [token for token in forbidden if token in combined]


def test_fresh_bootstrap_creates_only_one_python_environment(tmp_path: Path) -> None:
    venv = tmp_path / ".venv"

    result = subprocess.run(
        [sys.executable, "-m", "venv", str(venv)],
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert (venv / "bin" / "python").is_file()
    assert not (tmp_path / ".venv_agent").exists()


def test_codespace_extra_is_lean_and_optional_extras_are_defined() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    extras = project["project"]["optional-dependencies"]
    codespace_dependencies = "\n".join(extras["codespace"]).lower()

    assert {"test", "github", "docs", "security", "analysis"} <= extras.keys()
    for dependency in (
        "torch",
        "transformers",
        "datasets",
        "accelerate",
        "peft",
        "ray",
        "faiss",
        "playwright",
        "mkdocs",
        "maturin",
    ):
        assert dependency not in codespace_dependencies
    assert any(dependency.startswith("pytest") for dependency in extras["codespace"])
    assert any(dependency.startswith("ruff") for dependency in extras["codespace"])
    assert any(dependency.startswith("detect-secrets") for dependency in extras["codespace"])
    assert "build==1.6.1" in extras["codespace"]
    assert "setuptools==84.1.0" in extras["codespace"]
    assert "wheel==0.48.0" in extras["codespace"]
    assert not any(dependency.startswith("playwright") for dependency in extras["ui"])
    assert any(dependency.startswith("playwright") for dependency in extras["browser"])


def test_codespace_guide_documents_bounded_offline_baseline() -> None:
    guide = (ROOT / "docs" / "agent" / "CODESPACE_COPILOT_AGENT_GUIDE.md").read_text(
        encoding="utf-8"
    )

    for expected in (
        "4C/16G/32G",
        "no background service",
        "Ports stay private",
        "Cold-start, warm-start, and custom-image-size claims",
        "Prebuilds remain disabled",
        "unpushed work",
    ):
        assert expected in guide
    for stale_claim in (
        "The CLI API server starts automatically",
        "post-start.sh owns a single keepalive",
        "CODEX_MASTER_KEY` | **Yes**",
        "Codespace public URL",
    ):
        assert stale_claim not in guide


def test_devcontainer_defaults_to_essential_features_only() -> None:
    devcontainer = (ROOT / ".devcontainer" / "devcontainer.json").read_text(encoding="utf-8")
    on_create = ON_CREATE.read_text(encoding="utf-8")

    for essential_feature in ("features/git:1", "features/github-cli:1", "features/python:1"):
        assert essential_feature in devcontainer
    forbidden = (
        "features/node:1",
        "features/rust:1",
        "docker-in-docker",
        "codex-npm-cache",
        "codex-playwright-cache",
    )
    assert not [token for token in forbidden if token in devcontainer]
    assert "chromium" not in on_create.lower()
    assert "cargo" not in on_create.lower()
    assert "rustup" not in on_create.lower()


def test_devcontainer_uses_pinned_build_and_home_runtime_state() -> None:
    devcontainer = (ROOT / ".devcontainer" / "devcontainer.json").read_text(encoding="utf-8")
    dockerfile = (ROOT / ".config" / "Dockerfile.preview").read_text(encoding="utf-8")
    on_create = ON_CREATE.read_text(encoding="utf-8")

    assert '"image":' not in devcontainer
    assert '"cacheFrom"' not in devcontainer
    assert '"version": "latest"' not in devcontainer
    assert '"target": "preview-dev"' in devcontainer
    assert "@sha256:" in dockerfile.split("AS preview-dev", 1)[0]
    assert '"$WORKSPACE/.codex/sessions"' not in on_create
    assert '"$HOME/.codex/sessions"' in on_create
    assert '"prebuild"' not in devcontainer.lower()


def test_preview_image_excludes_nonruntime_repository_data() -> None:
    dockerfile = (ROOT / ".config" / "Dockerfile.preview").read_text(encoding="utf-8")

    for forbidden_copy in (
        "COPY --chown=vscode:vscode .codex/",
        "COPY --chown=vscode:vscode tests/",
        "COPY --chown=vscode:vscode docs-data/",
        "COPY --chown=vscode:vscode site/",
        "COPY --chown=vscode:vscode models/",
        "COPY --chown=vscode:vscode datasets/",
    ):
        assert forbidden_copy not in dockerfile
    preview_dev = dockerfile.split("AS preview-dev", 1)[1]
    assert "FROM preview AS preview-dev" not in dockerfile
    assert "pip install --no-cache-dir" not in preview_dev
    assert "COPY " not in preview_dev


def test_vscode_mcp_discovery_is_restricted() -> None:
    settings = (ROOT / ".vscode" / "settings.json").read_text(encoding="utf-8")
    devcontainer = (ROOT / ".devcontainer" / "devcontainer.json").read_text(encoding="utf-8")

    assert '"chat.mcp.autostart": "newAndOutdated"' in settings
    assert '"chat.mcp.discovery.enabled": false' in devcontainer
    assert '"claude-desktop": false' in settings
    assert '"copilot": false' in settings
    assert '"windsurf": false' in settings
    assert '"cursor-global": false' in settings
    assert '"cursor-workspace": false' in settings


def test_devcontainer_mcp_discovery_and_token_scope() -> None:
    devcontainer = (ROOT / ".devcontainer" / "devcontainer.json").read_text(encoding="utf-8")
    assert '"CODEX_GITHUB_MCP_TOKEN": "${containerEnv:CODEX_GITHUB_MCP_TOKEN}"' in devcontainer
    assert '"GITHUB_TOKEN": "${containerEnv:GITHUB_TOKEN}"' not in devcontainer

    post_create = (ROOT / ".devcontainer" / "scripts" / "post-create.sh").read_text(
        encoding="utf-8"
    )
    post_start = (ROOT / ".devcontainer" / "scripts" / "post-start.sh").read_text(encoding="utf-8")
    runtime_fallback = (
        'export CODEX_GITHUB_MCP_TOKEN="${CODEX_GITHUB_MCP_TOKEN:-${GITHUB_TOKEN:-}}"'
    )
    assert runtime_fallback not in post_create
    assert runtime_fallback not in post_start
    assert "GITHUB_APP_PRIVATE_KEY" not in post_create


def test_post_create_is_secret_free_and_has_no_authority_refresh() -> None:
    script = POST_CREATE.read_text(encoding="utf-8")

    forbidden = (
        "copilot --version",
        "github_app_user_oauth.py",
        "copilot_cloud_route.py refresh-authority",
        "SESSION_AUTHORITY_ACKNOWLEDGED",
        "setup_git_signing.py",
    )
    assert not [token for token in forbidden if token in script]


def test_portable_playwright_launcher_resolves_cache_layout(tmp_path: Path) -> None:
    home = tmp_path / "home"
    browser = home / ".cache" / "ms-playwright" / "chromium-1255" / "chrome-linux64" / "chrome"
    browser.parent.mkdir(parents=True)
    write_executable(browser, "#!/usr/bin/env bash\nprintf 'Chromium 149.0.7827.53\n'\n")

    monkeypatch_env = os.environ | {
        "HOME": str(home),
        "PATH": isolated_path(tmp_path / "bin"),
        "PLAYWRIGHT_BROWSERS_PATH": str(home / ".cache" / "ms-playwright"),
        "PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH": "",
        "CODEX_CHROMIUM_EXECUTABLE": "",
    }
    old_environ = os.environ.copy()
    os.environ.clear()
    os.environ.update(monkeypatch_env)
    try:
        assert launch_playwright_mcp.resolve_chromium() == browser
    finally:
        os.environ.clear()
        os.environ.update(old_environ)


def test_post_create_uses_only_the_single_workspace_environment() -> None:
    script = POST_CREATE.read_text(encoding="utf-8")

    assert 'PYTHON_BIN="${WORKSPACE}/.venv/bin/python"' in script
    assert "command -v python3.12" not in script
    assert '"$PYTHON_BIN" -I -c' in script
    assert ".venv_agent" not in script
    assert "github_app_user_oauth.py" not in script


def test_devcontainer_matches_live_vscode_user_and_persistent_paths() -> None:
    devcontainer = (ROOT / ".devcontainer" / "devcontainer.json").read_text(encoding="utf-8")

    assert '"remoteUser": "vscode"' in devcontainer
    assert '"containerUser": "vscode"' in devcontainer
    assert '"CODEX_STATE_DIR": "/home/vscode/.codex"' in devcontainer
    assert '"CODEX_DB_PATH": "/home/vscode/.codex/codex.db"' in devcontainer
    assert '"CODEX_RUNTIME_DIR": "/home/vscode/.codex/runtime"' in devcontainer
    assert '"CODEX_SESSION_LOG_DIR": "/home/vscode/.codex/sessions"' in devcontainer
    assert "target=/home/vscode/.cache/pip" in devcontainer
    assert "target=/home/vscode/.codex" in devcontainer
    assert "target=/home/vscode/.npm" not in devcontainer
    assert "target=/home/vscode/.cache/ms-playwright" not in devcontainer


def test_post_start_does_not_refresh_auth_or_authority() -> None:
    script = POST_START.read_text(encoding="utf-8")

    forbidden = (
        "github_app_user_oauth.py",
        "copilot_cloud_route.py refresh-authority",
        "SESSION_AUTHORITY_ACKNOWLEDGED",
        "gh variable set",
        "gh codespace ports visibility",
        "setup_git_signing.py",
    )
    assert not [token for token in forbidden if token in script]


def test_cognitive_app_vite_uses_authoritative_5173_default() -> None:
    config = (ROOT / "cognitive_app" / "vite.config.ts").read_text(encoding="utf-8")

    assert "COGNITIVE_APP_PORT" in config
    assert "port:" in config
    assert "strictPort: true" in config
    assert "sparkPlugin({ port: appPort })" in config


def test_post_create_does_not_install_or_start_cognitive_app() -> None:
    script = POST_CREATE.read_text(encoding="utf-8")

    assert "npm" not in script
    assert "cognitive_app" not in script
    assert "npm run dev" not in script


def test_bootstrap_secret_is_explicitly_ignored() -> None:
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")

    assert ".codex/ui_bootstrap_mcp" in gitignore


def test_post_create_runs_doctor_with_workspace_python() -> None:
    script = POST_CREATE.read_text(encoding="utf-8")

    assert '"$PYTHON_BIN" -m codex.autonomy.cli doctor' in script
    assert "github-codespace-4c" in script
    assert "$(pip --version" not in script


def test_post_start_is_a_finite_lean_resource_profile() -> None:
    script = POST_START.read_text(encoding="utf-8")

    assert "profile=github-codespace-4c" in script
    assert "UV_CONCURRENT_BUILDS=1" in script
    assert "UV_CONCURRENT_DOWNLOADS=1" in script
    assert "CARGO_BUILD_JOBS=1" in script
    assert "RAYON_NUM_THREADS=1" in script
    assert "--max-old-space-size=512" in script
    assert "codex.autonomy.cli doctor --profile github-codespace-4c --json" in script
    forbidden = (
        "nohup",
        "npm run dev",
        "uvicorn",
        "install_node_user.sh",
        "UI_BOOTSTRAP_",
        "codespace_keepalive.py",
        "gh codespace",
    )
    assert not [token for token in forbidden if token in script]


def test_update_content_precommit_install_uses_supported_options() -> None:
    script = UPDATE_CONTENT.read_text(encoding="utf-8")

    assert 'pre-commit" install --install-hooks' in script
    assert 'pre-commit" install --install-hooks --quiet' not in script


def test_python_dependencies_are_restored_from_authoritative_lock() -> None:
    script = UPDATE_CONTENT.read_text(encoding="utf-8")

    assert "uv==0.13.9" in script
    assert "uv sync --frozen --extra codespace" in script
    assert "--extra dev" not in script
    assert "--extra brain-api" not in script
    assert 'pip install --cache-dir "$HOME/.cache/pip" \\\n    ruff' not in script
    assert '"$PYTHON_BIN" -m pip check' in script
    assert "\"$PYTHON_BIN\" -I -c 'import codex.autonomy.cli'" in script


def test_post_create_does_not_create_or_reinstall_an_agent_environment() -> None:
    script = POST_CREATE.read_text(encoding="utf-8")

    assert ".venv_agent" not in script
    assert "pip install" not in script
    assert "AGENT_VENV" not in script
    assert "codex.autonomy.cli doctor --profile github-codespace-4c --json" in script


def test_post_create_does_not_persist_auth_status() -> None:
    script = (ROOT / ".devcontainer" / "scripts" / "post-create.sh").read_text(encoding="utf-8")

    assert "codespace_auth_status.json" not in script
    assert "github_app_oauth_status.json" not in script
    assert "GITHUB_APP_PRIVATE_KEY" not in script


def test_default_update_content_does_not_install_frontend_or_browser() -> None:
    script = UPDATE_CONTENT.read_text(encoding="utf-8")

    assert "npm ci" not in script
    assert "cognitive_app" not in script
    assert "install_chromium_user.sh" not in script


def test_on_create_supports_only_essential_alpine_and_debian_packages() -> None:
    script = ON_CREATE.read_text(encoding="utf-8")

    assert "command -v apk" in script
    assert "apk add --no-cache" in script
    assert "apt-get install" in script
    assert "build-base" in script
    assert "git-lfs" in script
    assert "sqlite" in script
    assert "chromium" not in script
    assert "cargo" not in script
    assert "rustup" not in script


def test_node_installer_uses_supported_feature_runtime_without_apk(tmp_path: Path) -> None:
    home = tmp_path / "home"
    feature_bin = tmp_path / "feature-bin"
    home.mkdir()
    feature_bin.mkdir()
    write_executable(
        feature_bin / "node",
        "#!/usr/bin/env bash\nprintf 'v24.22.3\\n'\n",
    )
    write_executable(
        feature_bin / "npm",
        "#!/usr/bin/env bash\nprintf '11.11.0\\n'\n",
    )
    write_executable(
        feature_bin / "npx",
        "#!/usr/bin/env bash\nprintf '11.11.0\\n'\n",
    )
    (tmp_path / "bin").mkdir()
    env = os.environ | {
        "HOME": str(home),
        "PATH": isolated_path(tmp_path / "bin"),
        "CODEX_NODE_FEATURE_BIN": str(feature_bin / "node"),
    }

    result = subprocess.run(
        ["bash", str(NODE_INSTALLER)],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "node=v24.22.3 npm=11.11.0" in result.stdout
    assert (home / ".local" / "bin" / "node").resolve() == feature_bin / "node"


def test_node_installer_reuses_musl_vscode_runtime(tmp_path: Path) -> None:
    home = tmp_path / "home"
    vscode_bin = tmp_path / "vscode-bin"
    vscode_bin.mkdir(parents=True)
    home.mkdir()
    write_executable(vscode_bin / "node", "#!/usr/bin/env bash\nprintf 'v24.22.3\\n'\n")

    npm_cli = (
        home
        / ".local"
        / "opt"
        / "codex-node"
        / "lib"
        / "node_modules"
        / "npm"
        / "bin"
        / "npm-cli.js"
    )
    npx_cli = npm_cli.parent / "npx-cli.js"
    npm_cli.parent.mkdir(parents=True)
    npm_cli.write_text("console.log('npm')\n", encoding="utf-8")
    npx_cli.write_text("console.log('npx')\n", encoding="utf-8")
    (npm_cli.parent.parent / "package.json").write_text(
        '{\n  "version": "10.9.2"\n}\n', encoding="utf-8"
    )
    prefix_bin = home / ".local" / "opt" / "codex-node" / "bin"
    prefix_bin.mkdir(parents=True)
    (prefix_bin / "npm").symlink_to(npm_cli)
    (prefix_bin / "npx").symlink_to(npx_cli)

    env = os.environ | {
        "HOME": str(home),
        "PATH": isolated_path(tmp_path / "bin"),
        "CODEX_VSCODE_NODE_BIN": str(vscode_bin / "node"),
    }
    (tmp_path / "bin").mkdir()

    result = subprocess.run(
        ["bash", str(NODE_INSTALLER)],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert (home / ".local" / "bin" / "node").resolve() == vscode_bin / "node"
    assert (home / ".local" / "bin" / "npm").is_symlink()
    assert (home / ".local" / "bin" / "npx").is_symlink()
    assert npm_cli.read_text(encoding="utf-8") == "console.log('npm')\n"
    assert npx_cli.read_text(encoding="utf-8") == "console.log('npx')\n"


def test_node_installer_reuses_valid_user_runtime(tmp_path: Path) -> None:
    home = tmp_path / "home"
    runtime_bin = home / ".local" / "opt" / "codex-node" / "bin"
    fake_bin = tmp_path / "bin"
    runtime_bin.mkdir(parents=True)
    fake_bin.mkdir()
    for name, output in (("node", "v22.22.2"), ("npm", "10.9.2"), ("npx", "10.9.2")):
        write_executable(runtime_bin / name, f"#!/usr/bin/env bash\nprintf '{output}\\n'\n")
    download_log = tmp_path / "download.log"
    write_executable(
        fake_bin / "curl",
        '#!/usr/bin/env bash\nprintf download >> "$DOWNLOAD_LOG"\nexit 91\n',
    )
    env = os.environ | {
        "HOME": str(home),
        "PATH": isolated_path(fake_bin),
        "DOWNLOAD_LOG": str(download_log),
    }

    result = subprocess.run(
        ["bash", str(NODE_INSTALLER)],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert not download_log.exists()
    assert (home / ".local" / "bin" / "node").resolve() == runtime_bin / "node"


def test_node_fallback_rejects_checksum_mismatch_without_network(tmp_path: Path) -> None:
    home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    home.mkdir()
    fake_bin.mkdir()
    curl_log = tmp_path / "curl.log"
    write_executable(fake_bin / "uname", '#!/usr/bin/env bash\nprintf "x86_64\\n"\n')
    write_executable(
        fake_bin / "curl",
        """#!/usr/bin/env bash
printf '%s\n' "$@" > "$CURL_LOG"
output=''
while [ "$#" -gt 0 ]; do
    if [ "$1" = '-o' ]; then
        output="$2"
        shift 2
        continue
    fi
    shift
done
printf 'corrupted artifact' > "$output"
""",
    )
    env = os.environ | {
        "HOME": str(home),
        "PATH": isolated_path(fake_bin),
        "CODEX_NODE_FORCE_FALLBACK": "1",
        "CURL_LOG": str(curl_log),
    }

    result = subprocess.run(
        ["bash", str(NODE_INSTALLER)],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode != 0
    assert (
        "FAILED" in result.stdout
        or "WARNING" in result.stdout
        or "refusing incompatible glibc" in result.stderr
    )
    assert "refusing incompatible glibc Node fallback" in result.stderr
    assert not curl_log.exists()
    assert not (home / ".local" / "opt" / "codex-node" / "bin" / "node").exists()


def test_chromium_installer_uses_pinned_playwright_revision(tmp_path: Path) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    browsers = workspace / "cognitive_app" / "node_modules" / "playwright-core"
    browser = home / ".cache" / "ms-playwright" / "chromium-1254" / "chrome-linux" / "chrome"
    browsers.mkdir(parents=True)
    browser.parent.mkdir(parents=True)
    (browsers / "browsers.json").write_text(
        '{"browsers":[{"name":"chromium","revision":"1254"}]}',
        encoding="utf-8",
    )
    write_executable(browser, "#!/usr/bin/env bash\nprintf 'Chromium 158.0.8127.18\\n'\n")
    env = os.environ | {
        "HOME": str(home),
        "CODESPACE_VSCODE_FOLDER": str(workspace),
        "PLAYWRIGHT_BROWSERS_PATH": str(home / ".cache" / "ms-playwright"),
        "CODEX_CHROMIUM_EXECUTABLE": "",
        "PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH": "",
        "PATH": "/usr/bin:/bin",
    }

    result = subprocess.run(
        ["bash", str(CHROMIUM_INSTALLER)],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "Chromium 158.0.8127.18" in result.stdout
    assert (home / ".local" / "bin" / "chromium").resolve() == browser


def test_playwright_launcher_keeps_chromium_sandbox_enabled(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    npx = tmp_path / "npx"
    chromium = tmp_path / "chromium"
    npx.touch()
    chromium.touch()
    captured: list[list[str]] = []
    monkeypatch.setattr(launch_playwright_mcp, "resolve_npx", lambda: npx)
    monkeypatch.setattr(launch_playwright_mcp, "resolve_chromium", lambda: chromium)
    monkeypatch.setattr(launch_playwright_mcp.os, "chdir", lambda _path: None)
    monkeypatch.setattr(
        launch_playwright_mcp.os,
        "execvpe",
        lambda _executable, arguments, _environment: captured.append(arguments),
    )

    assert launch_playwright_mcp.main() == 0
    assert "--no-sandbox" not in captured[0]
    assert "@playwright/mcp@0.0.40" in captured[0]


def test_chromium_installer_bootstraps_missing_playwright_browser(tmp_path: Path) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    playwright = workspace / "cognitive_app" / "node_modules" / "playwright-core"
    feature_bin = tmp_path / "feature-bin"
    playwright.mkdir(parents=True)
    feature_bin.mkdir()
    home.mkdir()
    (playwright / "browsers.json").write_text(
        '{"browsers":[{"name":"chromium","revision":"1254"}]}',
        encoding="utf-8",
    )
    (playwright / "cli.js").write_text("// offline fixture\n", encoding="utf-8")
    install_log = tmp_path / "install.log"
    write_executable(
        feature_bin / "node",
        """#!/usr/bin/env bash
printf '%s\n' "$@" > "$INSTALL_LOG"
browser="$HOME/.cache/ms-playwright/chromium-1254/chrome-linux/chrome"
mkdir -p "$(dirname "$browser")"
printf '#!/usr/bin/env bash\nprintf "Chromium bootstrapped\\\\n"\\n' > "$browser"
chmod +x "$browser"
""",
    )
    env = os.environ | {
        "HOME": str(home),
        "CODESPACE_VSCODE_FOLDER": str(workspace),
        "PLAYWRIGHT_BROWSERS_PATH": str(home / ".cache" / "ms-playwright"),
        "CODEX_CHROMIUM_EXECUTABLE": "",
        "PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH": "",
        "CODEX_NODE_FEATURE_BIN": str(feature_bin / "node"),
        "INSTALL_LOG": str(install_log),
        "PATH": "/usr/bin:/bin",
    }

    result = subprocess.run(
        ["bash", str(CHROMIUM_INSTALLER)],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "install\nchromium" in install_log.read_text(encoding="utf-8")
    assert "Chromium bootstrapped" in result.stdout


def test_installers_do_not_depend_on_apk() -> None:
    assert "apk " not in NODE_INSTALLER.read_text(encoding="utf-8")
    assert "apk " not in CHROMIUM_INSTALLER.read_text(encoding="utf-8")
