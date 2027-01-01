#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(git -C "${SCRIPT_DIR}/../.." rev-parse --show-toplevel)"
cd "$REPO_ROOT"

export UV_CONCURRENT_BUILDS=1
export UV_CONCURRENT_DOWNLOADS=1
export CARGO_BUILD_JOBS=1
export RAYON_NUM_THREADS=1
export OMP_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1
export MKL_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1
export NODE_OPTIONS="${NODE_OPTIONS:---max-old-space-size=512}"

if [ -x "${REPO_ROOT}/.venv/bin/python" ]; then
    PYTHON_BIN="${REPO_ROOT}/.venv/bin/python"
else
    PYTHON_BIN="$(command -v python3.12 || command -v python3)"
fi

"$PYTHON_BIN" -I -c 'import sys; assert sys.version_info >= (3, 12)'
printf 'Codex lean startup complete: profile=github-codespace-4c; background-services=disabled\n'
printf 'Run `codex doctor` for the safety report and `codex ui start` for opt-in UI services.\n'
