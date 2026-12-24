#!/usr/bin/env bash
set -euo pipefail

LOCAL_BIN="${HOME}/.local/bin"
WORKSPACE="${CODESPACE_VSCODE_FOLDER:-$(pwd)}"
PLAYWRIGHT_ROOT="${PLAYWRIGHT_BROWSERS_PATH:-${HOME}/.cache/ms-playwright}"
BROWSERS_JSON="$WORKSPACE/cognitive_app/node_modules/playwright-core/browsers.json"
if [ -n "${LD_LIBRARY_PATH:-}" ]; then
    export LD_LIBRARY_PATH="${HOME}/.local/portable-root/usr/lib/pulseaudio:${HOME}/.local/portable-root/usr/lib:${HOME}/.local/portable-root/lib:${LD_LIBRARY_PATH}"
else
    export LD_LIBRARY_PATH="${HOME}/.local/portable-root/usr/lib/pulseaudio:${HOME}/.local/portable-root/usr/lib:${HOME}/.local/portable-root/lib"
fi
export NODE_ICU_DATA="${NODE_ICU_DATA:-${HOME}/.local/portable-root/usr/share/icu/76.1}"

resolve_explicit_chromium() {
    local candidate="${CODEX_CHROMIUM_EXECUTABLE:-}"
    [ -n "$candidate" ] && [ -x "$candidate" ] || return 1
    candidate="$(realpath -e -- "$candidate" 2>/dev/null || true)"
    [ -n "$candidate" ] && [ -x "$candidate" ] || return 1
    [ "$candidate" != "$LOCAL_BIN/chromium" ] || return 1
    "$candidate" --version >/dev/null 2>&1 || return 1
    CHROMIUM_BIN="$candidate"
    return 0
}

resolve_pinned_chromium() {
    local candidate revision
    [ -f "$BROWSERS_JSON" ] || return 1
    revision="$(python3 - "$BROWSERS_JSON" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as stream:
    metadata = json.load(stream)
print(next(item["revision"] for item in metadata["browsers"] if item["name"] == "chromium"))
PY
)"
    [[ "$revision" =~ ^[0-9]+$ ]] || return 1
    for candidate in \
        "$PLAYWRIGHT_ROOT/chromium-$revision/chrome-linux/chrome" \
        "$PLAYWRIGHT_ROOT/chromium-$revision/chrome-linux64/chrome"; do
        [ -x "$candidate" ] || continue
        candidate="$(realpath -e -- "$candidate" 2>/dev/null || true)"
        [ -n "$candidate" ] && [ -x "$candidate" ] || continue
        [ "$candidate" != "$LOCAL_BIN/chromium" ] || continue
        "$candidate" --version >/dev/null 2>&1 || continue
        CHROMIUM_BIN="$candidate"
        return 0
    done
    return 1
}

resolve_system_chromium() {
    local candidate
    local candidates=(
        "${HOME}/.local/portable-root/usr/bin/chromium"
        "${HOME}/.local/portable-root/usr/lib/chromium/chrome"
        "$(command -v chromium 2>/dev/null || true)"
        "$(command -v chromium-browser 2>/dev/null || true)"
        "$(command -v google-chrome 2>/dev/null || true)"
        "/usr/bin/chromium"
        "/usr/bin/chromium-browser"
        "/usr/bin/google-chrome"
    )
    for candidate in "${candidates[@]}"; do
        [ -n "$candidate" ] && [ "$candidate" != "$LOCAL_BIN/chromium" ] && \
            [ -x "$candidate" ] || continue
        candidate="$(realpath -e -- "$candidate" 2>/dev/null || true)"
        [ -n "$candidate" ] && [ -x "$candidate" ] || continue
        [ "$candidate" != "$LOCAL_BIN/chromium" ] || continue
        "$candidate" --version >/dev/null 2>&1 || continue
        CHROMIUM_BIN="$candidate"
        return 0
    done
    return 1
}

resolve_chromium() {
    resolve_explicit_chromium || resolve_pinned_chromium || resolve_system_chromium
}

install_playwright_chromium() {
    local node_bin playwright_cli
    playwright_cli="$WORKSPACE/cognitive_app/node_modules/playwright-core/cli.js"
    node_bin="${CODEX_NODE_FEATURE_BIN:-$(command -v node 2>/dev/null || true)}"
    [ -x "$node_bin" ] && [ -f "$playwright_cli" ] || return 1
    PLAYWRIGHT_BROWSERS_PATH="$PLAYWRIGHT_ROOT" \
        "$node_bin" "$playwright_cli" install chromium
}

if ! resolve_explicit_chromium && [ -f "$BROWSERS_JSON" ] && ! resolve_pinned_chromium; then
    install_playwright_chromium || true
fi

if ! resolve_chromium; then
    echo "Chromium unavailable; Playwright package or Node runtime is missing." >&2
    exit 1
fi

CHROMIUM_BIN="$(realpath -e -- "$CHROMIUM_BIN" 2>/dev/null || true)"
[ -n "$CHROMIUM_BIN" ] && [ -x "$CHROMIUM_BIN" ] || {
    echo "Chromium executable could not be resolved." >&2
    exit 1
}
[ "$CHROMIUM_BIN" != "$LOCAL_BIN/chromium" ] || {
    echo "Refusing self-referential Chromium link." >&2
    exit 1
}
mkdir -p "$LOCAL_BIN"
ln -sfn "$CHROMIUM_BIN" "$LOCAL_BIN/chromium"
"$LOCAL_BIN/chromium" --version
