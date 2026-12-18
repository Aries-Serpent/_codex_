#!/usr/bin/env bash
# .devcontainer/scripts/post-create.sh
# ─────────────────────────────────────────────────────────────────────────────
# Phase 5+6 equivalent of copilot-setup-steps.yml
# Runs ONCE after update-content on first create, and after every rebuild.
#
# Mirrors:
#   - Phase 6: Set Codex Environment Variables
#   - Phase 6: Export Auth Tokens to Agent Environment
#   - Phase 6: Load Custom Agent Configuration
#   - Phase 7: Validate Environment Setup
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

WORKSPACE="${CODESPACE_VSCODE_FOLDER:-/workspaces/_codex_}"
cd "$WORKSPACE"

if [ -x "${WORKSPACE}/.venv/bin/python" ]; then
    PYTHON_BIN="${WORKSPACE}/.venv/bin/python"
else
    PYTHON_BIN="$(command -v python3.12 || command -v python3)"
fi
export PYTHON_BIN

echo "══════════════════════════════════════════════════════════"
echo "  Codex Codespace — post-create (Phase 5+6+7)"
echo "══════════════════════════════════════════════════════════"

# ── Write persistent env vars to ~/.bashrc and ~/.profile ────────────────────
# This mirrors "Set Codex Environment Variables" from copilot-setup-steps.yml.
# In Codespaces, GITHUB_ENV does not exist — we write to shell profiles instead.

PROFILE_SNIPPET="$HOME/.codex_env"
cat > "$PROFILE_SNIPPET" << ENVEOF
# Codex Copilot Agent environment — written by post-create.sh
export CODEX_ENV="codespace-copilot-agent"
export CODEX_FORCE_CPU="1"
export RAG_EMBEDDING_PROVIDER="tfidf"
export CODEX_LOG_LEVEL="INFO"
export CODEX_STATE_DIR="\${CODEX_STATE_DIR:-${HOME}/.codex}"
export CODEX_DB_PATH="\${CODEX_DB_PATH:-${HOME}/.codex/codex.db}"
export CODEX_RUNTIME_DIR="\${CODEX_RUNTIME_DIR:-${HOME}/.codex/runtime}"
export CODEX_SESSION_LOG_DIR="\${CODEX_SESSION_LOG_DIR:-${HOME}/.codex/sessions}"
export CODEX_KEEPALIVE_ENABLED="true"
export CODEX_KEEPALIVE_INTERVAL_SECONDS="60"
export CODEX_KEEPALIVE_ACTIVE_WINDOW_SECONDS="43200"
export CODEX_KEEPALIVE_MAX_DURATION_SECONDS="43200"
export CODEX_START_COGNITIVE_APP="true"
export PLAYWRIGHT_BROWSERS_PATH="${HOME}/.cache/ms-playwright"
export PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH="${PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH:-${HOME}/.local/bin/chromium}"
if [ -n "\${LD_LIBRARY_PATH:-}" ]; then
    export LD_LIBRARY_PATH="${HOME}/.local/portable-root/usr/lib/pulseaudio:${HOME}/.local/portable-root/usr/lib:${HOME}/.local/portable-root/lib:\${LD_LIBRARY_PATH}"
else
    export LD_LIBRARY_PATH="${HOME}/.local/portable-root/usr/lib/pulseaudio:${HOME}/.local/portable-root/usr/lib:${HOME}/.local/portable-root/lib"
fi
export CODEX_GITHUB_MCP_TOKEN="\${CODEX_GITHUB_MCP_TOKEN:-\${GITHUB_TOKEN:-}}"
export NODE_ICU_DATA="${NODE_ICU_DATA:-${HOME}/.local/portable-root/usr/share/icu/76.1}"
export CODEX_CLI_API_URL="http://localhost:8765"
export COPILOT_CLI_BASE_URL="http://localhost:8765"
export GITHUB_COPILOT_AGENT="true"
export PYTHONPATH="${WORKSPACE}/src:\${PYTHONPATH:-}"
export PYTHONUNBUFFERED="1"
export PIP_NO_INPUT="1"
export DEBIAN_FRONTEND="noninteractive"
export GIT_LFS_SKIP_SMUDGE="1"
ENVEOF

cat >> "$PROFILE_SNIPPET" << ENVEOF
# GitHub App secret normalization (underscore Codespaces names → standard tool names)
export GITHUB_APP_ID="\${GITHUB_APP_ID:-\${_GITHUB_APP_ID:-}}"
export GITHUB_APP_INSTALLATION_ID="\${GITHUB_APP_INSTALLATION_ID:-\${_GITHUB_APP_INSTALLATION_ID:-}}"
export GITHUB_APP_CLIENT_SECRET="\${GITHUB_APP_CLIENT_SECRET:-\${_GITHUB_APP_CLIENT_SECRET:-}}"
export GITHUB_APP_PRIVATE_KEY_PATH="\${GITHUB_APP_PRIVATE_KEY_PATH:-\${HOME}/.config/codex/github-app.pem}"
if [ -n "\${_GITHUB_APP_PRIVATE_KEY:-}" ] && [[ "\${_GITHUB_APP_PRIVATE_KEY}" == -----BEGIN*PRIVATE\ KEY-----* ]]; then
    mkdir -p "\${HOME}/.config/codex"
    umask 077
    printf '%s' "\${_GITHUB_APP_PRIVATE_KEY}" > "\${GITHUB_APP_PRIVATE_KEY_PATH}"
    chmod 0600 "\${GITHUB_APP_PRIVATE_KEY_PATH}"
fi
if [ -s "\${GITHUB_APP_PRIVATE_KEY_PATH}" ]; then
    export GITHUB_APP_PRIVATE_KEY="\$(cat "\${GITHUB_APP_PRIVATE_KEY_PATH}")"
    export GITHUB_APP_PRIVATE_KEY_PEM="\${GITHUB_APP_PRIVATE_KEY}"
fi
ENVEOF

# Source from both bash profiles so env is available in all terminals
for RC in "$HOME/.bashrc" "$HOME/.profile" "$HOME/.bash_profile"; do
    if ! grep -q "codex_env" "$RC" 2>/dev/null; then
        echo "source ${PROFILE_SNIPPET}" >> "$RC"
    fi
done
echo "✅ Environment variables written to $PROFILE_SNIPPET"
# Reconcile continuity state and session index after create/rebuild.
mkdir -p "${CODEX_RUNTIME_DIR:-${HOME}/.codex/runtime}" "${CODEX_SESSION_LOG_DIR:-${HOME}/.codex/sessions}"
if [ -x "${WORKSPACE}/.venv/bin/python" ]; then
    "${WORKSPACE}/.venv/bin/python" "${WORKSPACE}/scripts/autonomous/codespace_session_guard.py" \
        reindex \
        > "${CODEX_RUNTIME_DIR:-${HOME}/.codex/runtime}/codespace_session_reindex.json" \
        || echo "  ⚠️  Codespace session reindex degraded"
fi
# ── Auth token report ─────────────────────────────────────────────────────────
# Mirrors "Export Auth Tokens" step.
# Codespaces secrets are already in the environment — just report what's set.
echo ""
echo "── Auth token status ──────────────────────────────────────────────────"
_report_token() {
    local name="$1"
    local val="${!name:-}"
    if [ -n "$val" ]; then
        echo "  ✅ ${name} is set (${#val} chars)"
    else
        echo "  ❌ ${name} is NOT set"
        echo "     → Add it at: Settings → Codespaces → Secrets"
    fi
}
_report_token "CODEX_MASTER_KEY"
_report_token "CODEX_BACKUP_KEY"
_report_token "CODEX_ADMIN_KEY"
_report_token "_GITHUB_APP_ID"
_report_token "_GITHUB_APP_PRIVATE_KEY"
_report_token "WEBHOOK_SECRET"

# Git signing: generate if needed, register via PAT scope, and sync private key to Codespaces.
if [ -x "${WORKSPACE}/.venv/bin/python" ]; then
    "${WORKSPACE}/.venv/bin/python" scripts/ci/setup_git_signing.py --register --sync-codespace-secret --json || true
fi

# Write a non-secret summary to persisted runtime state.
AUTH_STATUS_FILE="${CODEX_RUNTIME_DIR:-${HOME}/.codex/runtime}/codespace_auth_status.json"
python3 - << PYEOF
import json, os, time
secrets = [
    "CODEX_MASTER_KEY", "CODEX_BACKUP_KEY", "CODEX_ADMIN_KEY",
    "_GITHUB_APP_ID", "_GITHUB_APP_PRIVATE_KEY", "_GITHUB_APP_INSTALLATION_ID",
    "WEBHOOK_SECRET", "WEBHOOK_RECEIVER_URL",
]
status = {s: bool(os.environ.get(s)) for s in secrets}
data = {
    "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "environment": "codespace",
    "token_status": status,
    "all_required_set": all(status.get(k) for k in ["CODEX_MASTER_KEY", "CODEX_BACKUP_KEY"]),
}
os.makedirs(os.path.dirname("${AUTH_STATUS_FILE}"), exist_ok=True)
with open("${AUTH_STATUS_FILE}", "w") as f:
    json.dump(data, f, indent=2)
print(f"  Auth status written → ${AUTH_STATUS_FILE}")
PYEOF

# ── Load agent context from .codex/agent_context.json ────────────────────────
# Mirrors "Inject Repo Variable Context" step.
if [ -f "${WORKSPACE}/.codex/agent_context.json" ]; then
    echo ""
    echo "── Repo variable context ──────────────────────────────────────────────"
    python3 - << 'PYEOF'
import json, os
ctx_path = os.path.join(os.environ.get("WORKSPACE", "/workspaces/_codex_"),
                        ".codex/agent_context.json")
try:
    with open(ctx_path) as f:
        ctx = json.load(f)
    print(f"  agent_context.json loaded — {len(ctx)} keys")
    for k, v in list(ctx.items())[:5]:
        print(f"    {k}: {str(v)[:60]}")
    if len(ctx) > 5:
        print(f"    … and {len(ctx)-5} more")
except Exception as e:
    print(f"  ⚠️  Could not load agent_context.json: {e}")
PYEOF
fi

# ── Load custom agent config ──────────────────────────────────────────────────
if [ -f "${WORKSPACE}/.codex/agent_environment_config.yaml" ]; then
    echo ""
    echo "── Custom agent config (.codex/agent_environment_config.yaml) ─────────"
    head -20 "${WORKSPACE}/.codex/agent_environment_config.yaml" || true
fi

# ── Validate environment ──────────────────────────────────────────────────────
echo ""
echo "── Environment validation ─────────────────────────────────────────────"
echo "  Python : $(python --version)"
echo "  Pip    : $("$PYTHON_BIN" -m pip --version | cut -d' ' -f1-2)"
echo "  Node   : $(node --version 2>/dev/null || echo 'not installed')"
echo "  Rust   : $(rustc --version 2>/dev/null || echo 'not installed')"
echo "  gh CLI : $(gh --version 2>/dev/null | head -1 || echo 'not installed')"
echo "  Copilot: $(copilot --version 2>/dev/null | head -1 || echo 'not installed')"
if [ -n "${PYTHON_BIN:-}" ] && [ -x "${PYTHON_BIN}" ]; then
    "$PYTHON_BIN" scripts/ci/github_app_user_oauth.py --status --json \
        > "${CODEX_RUNTIME_DIR:-${HOME}/.codex/runtime}/github_app_oauth_status.json" 2>/dev/null || true
    if "$PYTHON_BIN" scripts/autonomous/copilot_cloud_route.py refresh-authority \
        > "${CODEX_RUNTIME_DIR:-${HOME}/.codex/runtime}/codespace_authority_refresh.json" 2>&1; then
        export SESSION_AUTHORITY_ACKNOWLEDGED=true
    else
        unset SESSION_AUTHORITY_ACKNOWLEDGED
        if [ -f "$HOME/.codex_env" ]; then
            sed -i '/^export SESSION_AUTHORITY_ACKNOWLEDGED=true$/d' "$HOME/.codex_env"
        fi
        echo "  ⚠️  Codespace authority refresh degraded"
    fi
fi
echo "  ruff   : $(ruff --version 2>/dev/null || echo 'not installed')"
python3 -c "from codex.auth.github_app import GitHubApp; print('  auth.github_app: ✅ importable')" 2>/dev/null || \
    echo "  auth.github_app: ⚠️  not importable (run update-content)"
python3 -c "from codex.agents.brain_client import BrainClient; print('  brain_client: ✅ importable')" 2>/dev/null || \
    echo "  brain_client: ⚠️  not importable"

# ── L6 agent venv (.venv_agent) ─────────────────────────────────────────────
# Mirror the GitHub Actions L6b cache locally so the agent env is always ready.
# The volume `codex-agent-venv` persists across rebuilds — only re-installs
# when requirements/agent.txt or pyproject.toml have changed.
echo ""
echo "── Copilot agent venv (.venv_agent) ───────────────────────────────────"
AGENT_VENV="${WORKSPACE}/.venv_agent"
AGENT_REQ="${WORKSPACE}/requirements/agent.txt"
AGENT_STAMP="${WORKSPACE}/.venv_agent/.build-stamp"
CURRENT_HASH=$(sha256sum "${AGENT_REQ}" "${WORKSPACE}/pyproject.toml" 2>/dev/null | sha256sum | cut -d' ' -f1)

needs_build=false
if [ ! -d "${AGENT_VENV}" ] || [ ! -x "${AGENT_VENV}/bin/python" ]; then
    needs_build=true
    echo "  Agent venv missing or broken — building"
elif [ ! -f "${AGENT_STAMP}" ] || [ "$(cat ${AGENT_STAMP})" != "${CURRENT_HASH}" ]; then
    needs_build=true
    echo "  Agent requirements changed — rebuilding"
else
    echo "  Agent venv up-to-date ✅ (hash: ${CURRENT_HASH:0:12}…)"
fi

if [ "$needs_build" = "true" ]; then
    [ -d "${AGENT_VENV}" ] && { chmod -R u+w "${AGENT_VENV}" 2>/dev/null || true; rm -rf "${AGENT_VENV}"; }
    python -m venv "${AGENT_VENV}"
    "${AGENT_VENV}/bin/pip" install --cache-dir ~/.cache/pip -U pip setuptools wheel --quiet
    "${AGENT_VENV}/bin/pip" install --cache-dir ~/.cache/pip -r "${AGENT_REQ}" --quiet
    "${AGENT_VENV}/bin/pip" install --cache-dir ~/.cache/pip -e "${WORKSPACE}/packages/contracts" --quiet
    "${AGENT_VENV}/bin/pip" install --cache-dir ~/.cache/pip -e ".[dev]" --quiet
    echo "${CURRENT_HASH}" > "${AGENT_STAMP}"
    echo "  Agent venv built ✅"
fi
echo "AGENT_VENV_PATH=${AGENT_VENV}" >> "${PROFILE_SNIPPET}"
echo "  AGENT_VENV_PATH=${AGENT_VENV}"

# ── cognitive_app npm dependencies ──────────────────────────────────────────
# node_modules volume persists; only re-installs when package.json changes.
echo ""
echo "── cognitive_app npm dependencies ─────────────────────────────────────"
if [ -f "${WORKSPACE}/cognitive_app/package.json" ]; then
    export PATH="${HOME}/.local/bin:${HOME}/.local/opt/codex-node/bin:${PATH}"
    if ! command -v npm >/dev/null 2>&1; then
        bash "${WORKSPACE}/scripts/autonomous/install_node_user.sh" >/dev/null 2>&1 || \
            echo "  ⚠️  Node/npm runtime unavailable; Cognitive App install is deferred"
    fi
    cd "${WORKSPACE}/cognitive_app"
    # Fast path: skip install if node_modules already up-to-date
    if command -v npm >/dev/null 2>&1; then
        if [ ! -d node_modules ] || [ package.json -nt node_modules/.install-stamp 2>/dev/null ]; then
            echo "  Running npm install (cache: ~/.npm)…"
            npm install --prefer-offline --cache ~/.npm --loglevel=warn
            touch node_modules/.install-stamp
            echo "  npm install complete ✅"
        else
            echo "  node_modules up-to-date ✅"
        fi
    else
        echo "  ⚠️  npm unavailable; Cognitive App dependency install deferred"
    fi
    cd "${WORKSPACE}"
else
    echo "  cognitive_app/package.json not found — skipping"
fi

echo ""
echo "✅ post-create complete"
echo ""
echo "Next step: post-start.sh will launch the CLI API server on :8765"
