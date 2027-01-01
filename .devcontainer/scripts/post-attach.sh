#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(git -C "${SCRIPT_DIR}/../.." rev-parse --show-toplevel)"
cd "$REPO_ROOT"

if [ -x "${REPO_ROOT}/.venv/bin/python" ]; then
    PYTHON_BIN="${REPO_ROOT}/.venv/bin/python"
else
    PYTHON_BIN="$(command -v python3.12 || command -v python3)"
fi

BRANCH="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || printf 'unknown')"
HEAD_SHA="$(git rev-parse --short=12 HEAD 2>/dev/null || printf 'unknown')"
printf 'Codex Codespace attached\n'
printf '  profile: github-codespace-4c\n'
printf '  branch:  %s\n' "$BRANCH"
printf '  head:    %s\n' "$HEAD_SHA"
printf '  python:  %s\n' "$("$PYTHON_BIN" --version 2>&1)"
printf '  safety:  run `codex doctor`\n'
printf '  services: opt-in; no background process is started by this hook\n'
