#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(git -C "${SCRIPT_DIR}/../.." rev-parse --show-toplevel)"
WORKSPACE="${CODESPACE_VSCODE_FOLDER:-${REPO_ROOT}}"
PYTHON_BIN="${WORKSPACE}/.venv/bin/python"
cd "$WORKSPACE"

PROFILE_SNIPPET="$HOME/.codex_env"
cat > "$PROFILE_SNIPPET" <<ENVEOF
# Secret-free lean Codespace environment. Optional services and credentials are on demand.
export CODEX_ENV="codespace-copilot-agent"
export CODEX_KEEPALIVE_ENABLED="false"
export CODEX_FORCE_CPU="1"
export CODEX_STATE_DIR="\${CODEX_STATE_DIR:-${HOME}/.codex}"
export CODEX_DB_PATH="\${CODEX_DB_PATH:-${HOME}/.codex/codex.db}"
export CODEX_RUNTIME_DIR="\${CODEX_RUNTIME_DIR:-${HOME}/.codex/runtime}"
export CODEX_SESSION_LOG_DIR="\${CODEX_SESSION_LOG_DIR:-${HOME}/.codex/sessions}"
export UV_CONCURRENT_BUILDS="1"
export UV_CONCURRENT_DOWNLOADS="1"
export UV_THREADPOOL_SIZE="1"
export CARGO_BUILD_JOBS="1"
export RAYON_NUM_THREADS="1"
export OMP_NUM_THREADS="1"
export OPENBLAS_NUM_THREADS="1"
export MKL_NUM_THREADS="1"
export NUMEXPR_NUM_THREADS="1"
export NODE_OPTIONS="\${NODE_OPTIONS:---max-old-space-size=512}"
export PYTHONUNBUFFERED="1"
export PIP_NO_INPUT="1"
export GIT_LFS_SKIP_SMUDGE="1"
ENVEOF
chmod 0600 "$PROFILE_SNIPPET"

for shell_profile in "$HOME/.bashrc" "$HOME/.profile" "$HOME/.bash_profile"; do
    if [ -f "$shell_profile" ] && ! grep -q "source ${PROFILE_SNIPPET}" "$shell_profile"; then
        printf 'source %s\n' "$PROFILE_SNIPPET" >> "$shell_profile"
    elif [ ! -e "$shell_profile" ]; then
        printf 'source %s\n' "$PROFILE_SNIPPET" > "$shell_profile"
    fi
done

[ -x "$PYTHON_BIN" ] || { printf 'Missing one-time Python environment: %s\n' "$PYTHON_BIN" >&2; exit 1; }
"$PYTHON_BIN" -I -c 'import codex.autonomy.cli'
"$PYTHON_BIN" -m codex.autonomy.cli doctor --profile github-codespace-4c --json
printf 'Lean post-create doctor complete; no auth, service, model, UI, or platform mutation was attempted.\n'
