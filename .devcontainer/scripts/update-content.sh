#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(git -C "${SCRIPT_DIR}/../.." rev-parse --show-toplevel)"
WORKSPACE="${CODESPACE_VSCODE_FOLDER:-${REPO_ROOT}}"
VENV="${WORKSPACE}/.venv"
cd "$WORKSPACE"

export UV_CONCURRENT_BUILDS=1
export UV_CONCURRENT_DOWNLOADS=1
export UV_THREADPOOL_SIZE=1
export CARGO_BUILD_JOBS=1
export RAYON_NUM_THREADS=1
export OMP_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1
export MKL_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1

if [ ! -x "${VENV}/bin/python" ]; then
    python3.12 -m venv "$VENV"
fi
PYTHON_BIN="${VENV}/bin/python"

printf 'Installing the locked lean Codespace profile into %s\n' "$VENV"
"$PYTHON_BIN" -m pip install --cache-dir "$HOME/.cache/pip" uv==0.13.9 --quiet
UV_PROJECT_ENVIRONMENT="$VENV" \
    "$PYTHON_BIN" -m uv sync --frozen --extra codespace --python "$PYTHON_BIN" --quiet

"$PYTHON_BIN" -I -c 'import codex.autonomy.cli'
"$PYTHON_BIN" -m pip check

if [ -f .pre-commit-config.yaml ] && [ -x "${VENV}/bin/pre-commit" ]; then
    "${VENV}/bin/pre-commit" install --install-hooks
fi

printf 'Lean Codespace package setup complete; optional UI/Rust/ML/browser lanes were not installed.\n'
