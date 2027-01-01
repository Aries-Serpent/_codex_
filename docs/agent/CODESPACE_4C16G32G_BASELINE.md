# Codespaces 4/16/32 Baseline Evidence

**Status:** Phase 0 characterization only

**Evidence date:** 2027-01-01 UTC

**Branch:** `copilot/session-codespace-baseline-measurement`

**Evidence SHA:** `8f32d456f7385701bc0b16c58ef9e4637b8d2623`

**Repository root:** `/workspaces/_codex_`

This report records live read-only observations and the repository's current target-contract failures. It makes no configuration, prebuild, workflow, secret, service, platform, or GitHub-state change.

## Live machine capacity

| Dimension | Observed live state |
| --- | --- |
| Effective CPU affinity | 4 CPUs, `cpuset=0-3`; `nproc=4` |
| Cgroup CPU limit | `cpu.max=max 100000` |
| Host memory | 16,770,457,600 bytes / 15.615 GiB reported by `free` |
| Cgroup memory limit | `memory.max=max`; cgroup was not bounded in the observed environment |
| Cgroup memory current | 4,046,356,480 bytes / 3.768 GiB |
| Cgroup memory peak | 4,092,497,920 bytes / 3.811 GiB |
| Host available memory | 13,978,034,176 bytes / 13.017 GiB |
| Workspace filesystem | 33.636 GB block capacity; 8.702 GB used; 23.199 GB available |

The cgroup memory limit is not a reliable host-size signal here. The live host reports 16 GB-scale memory and 32 GB-scale storage. Exact Codespaces machine metadata and machine-selection settings remain a live UI/API owner check.

## Live process snapshot

The session-entry service inventory showed:

- CLI API: HTTP 200 at port 8765;
- Cognitive app: HTTP 200; no Node/Vite process remained in the later process snapshot;
- MCP server: `/workspaces/_codex_/scripts/autonomous/mcp_server.py`, PID 5578;
- Keepalive: `/workspaces/_codex_/scripts/autonomous/codespace_keepalive.py`, PID 9661;
- Forced-TTY terminal: `gh codespace ssh`, PID 9663;
- Uvicorn CLI API: PID 9614, RSS 55.6 MiB.

The highest-RSS process snapshot contained VS Code/MainThread processes and measured 913248 KiB for the largest process. This is a point-in-time snapshot, not a complete peak-RSS measurement.

## Storage and cache snapshot

| Path or cache | Size |
| --- | ---: |
| `/workspaces/_codex_/.venv` | 486 MB |
| `/workspaces/_codex_/.venv_agent` | 389 MB |
| `/workspaces/_codex_/cognitive_app/node_modules` | 685 MB |
| `/workspaces/_codex_/target` | 1.3 GB |
| `/workspaces/_codex_/node_modules` | Not present/size 0 in the final check |
| `/home/vscode/.cache/ms-playwright` | 722 MB |
| `/home/vscode/.cache/pip` | 42 MB |
| `/home/vscode/.npm` | 216 MB |
| `/home/vscode/.codex` | 1.5 MB |
| `/workspaces/_codex_/.git` | 948 MB |
| `/workspaces/_codex_/tests` | 163 MB |
| `/workspaces/_codex_/src` | 47 MB |
| `/workspaces/_codex_/docs` | 29 MB |
| `/workspaces/_codex_/docs-data` | 79 MB |
| `/workspaces/_codex_/site` | 137 MB |

Docker storage could not be queried successfully in the live environment. No Docker image, volume, or layer size is claimed by this report.

## Repository baseline configuration

The current devcontainer declares:

- 4 CPU minimum;
- 8 GB memory minimum instead of 16 GB;
- 32 GB storage minimum;
- Git, GitHub CLI, Python, Node, Rust, and Docker-in-Docker features;
- 5173 and 8765 forwarding;
- 12-hour keepalive variables and post-attach activation;
- persisted `.venv_agent`, pip, npm, Playwright, and `.codex` state;
- two Python environments in the normal setup path;
- `update-content.sh` operations for NPM, Chromium, and release Cargo build.

The live baseline also starts an unconditional CLI API, keepalive daemon, and forced-TTY SSH keepalive. The UI and MCP states are convenience capabilities, not isolated measurements of the core doctor.

## Characterization test results

New read-only test module:

```text
/tests/autonomous/test_codespace_4c16g32g_baseline.py
```

Narrow validation command:

```bash
./.venv/bin/python -m pytest -q tests/autonomous/test_codespace_4c16g32g_baseline.py
```

Result: four expected failures:

1. `hostRequirements.memory` is `8gb` instead of `16gb`;
2. `CODEX_KEEPALIVE_ENABLED` remains `true` instead of `false` or absent;
3. `post-attach.sh` still activates `codespace_keepalive.py`;
4. the doctor does not expose `github-codespace-4c` or the 8 GB disk/16 GB RAM target contract.

Existing narrow Codespaces tests also passed:

```bash
./.venv/bin/python -m pytest -q \
  tests/autonomous/test_codespace_readiness.py \
  tests/autonomous/test_codespace_runtime_setup.py \
  tests/autonomous/test_codespace_keepalive.py
```

Result: 38 tests passed.

## Not measured

The following remain owner or shadow-environment measurements:

- exact Codespaces machine type in the UI/API;
- organization idle timeout, retention, prebuild, port, and machine policies;
- exact custom-image and extension storage;
- cold setup and rebuild duration;
- warm resume duration;
- prebuild existence or configuration;
- peak RSS and OOM pressure under a representative focused task;
- full stop/resume/automatic-deletion behavior;
- cold 32 GB volume fit after custom image, extensions, Docker, and caches are installed;
- 4/16/32 shadow baseline against old and new setup configurations.

## Phase 0 disposition

This branch contains only read-only characterization evidence and tests. No devcontainer, lifecycle, package, Docker, workflow, prebuild, secret, platform setting, port visibility, repository variable, or GitHub publication state was changed as part of this baseline report.
