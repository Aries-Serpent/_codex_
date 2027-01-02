# GitHub Codespace 4C/16G/32G Baseline

**Policy date:** 2027-01-01

This repository's default Codespace is a bounded autonomous coding environment for CLI bootstrap, safety doctor, AST/SQLite retrieval, focused changes, changed-file verification, patch isolation, deterministic G0-G5 gates, rollback, and optional hosted Copilot generation.

It is not a default ML training, LoRA/QLoRA, 14B-model, broad RAG indexing, browser, UI, Rust-release, Docker-in-Docker, or repository-wide pytest environment.

## Machine Contract

The devcontainer requires 4 CPUs, 16 GB RAM, and 32 GB storage. `hostRequirements` is a minimum; larger machines still use the repository ceilings below.

| Resource | Default policy |
| --- | --- |
| Agent/control-plane workers | 1 |
| Dependency graph workers | 1 |
| Lightweight lint/compile | 2-4 |
| Changed-file pytest | 1-2 |
| ML, embedding, Node, Rust | 1 |
| Full pytest | Explicit `--full-suite`, maximum 2 |
| RSS warning | 10 GiB total/process |
| RSS hard stop | 12 GiB |
| Available memory stop | 3 GiB |
| Free disk reserve | 8 GiB for heavy setup |
| Free disk hard stop | 6 GiB |
| Normal machine used-space ceiling | 24 GiB |
| Node heap | 512 MiB default, 1 GiB hard maximum |

Package, Cargo, NumExpr, OpenBLAS, MKL, and OMP concurrency is serialized. The live doctor fails closed when resource measurements are unavailable.

The last measured development container in this task had 4 CPUs, 15.62 GiB visible RAM, 31.3 GiB total disk, and 3.12-compatible Python. These are evidence for that container, not a guarantee for a newly created Codespace.

## Lifecycle

| Hook | Bounded behavior |
| --- | --- |
| `onCreateCommand` | Essential OS tools, Git, Git LFS, home runtime directories |
| `updateContentCommand` | One `.venv`; frozen `codespace` extra; clean import and `pip check` |
| `postCreateCommand` | Secret-free shell profile and one-shot safety doctor |
| `postStartCommand` | Read-only safety doctor; no background service or platform mutation |
| `postAttachCommand` | Finite branch/HEAD/Python/profile banner |

Default lifecycle hooks do not:

- start a keepalive, SSH loop, Uvicorn, Vite, MCP, Playwright, or other daemon;
- install Node, Rust, Chromium, Docker-in-Docker, ML, model, or UI dependencies;
- modify Codespace idle timeout or retention;
- mutate repository variables, webhooks, signing, port visibility, or Codespace settings;
- refresh or persist private keys, PATs, GitHub App credentials, or OAuth state.

The keepalive CLI remains only as an explicitly requested, 15-minute diagnostic compatibility mode.

## Bootstrap And Doctor

Use the existing `.venv`; do not create a second development environment.

```bash
bash .devcontainer/scripts/update-content.sh
.venv/bin/python -I -m codex.autonomy.cli doctor \
  --profile github-codespace-4c --json
```

The doctor checks configuration, SAFE_MODE governance, Python 3.12, SQLite FTS5, Git/worktrees, local compile/test tools, measured CPU/RAM/disk, worker/RSS/context policy, package import boundaries, and detached-worktree cleanup. It does not require a cloud credential, GPU, GGUF, local model, Uvicorn, Vite, MCP, or Playwright process.

## Package Build Verification

The default Codespace keeps one `.venv` and pins `build==1.6.1`, `setuptools==84.1.0`, and `wheel==0.48.0` in the `codespace` extra. Build and validate both distributions outside the checkout:

```bash
BUILD_TMP=$(mktemp -d)
.venv/bin/python -I -m build --no-isolation --outdir "$BUILD_TMP" .
.venv/bin/python -I -m scripts.release.publishing_assurance validate-dist \
  --distribution codex-ml --dist-dir "$BUILD_TMP"
```

For final package evidence, install both artifacts in separate temporary virtual environments and import `codex.autonomy.cli` with `-I`; run `pip check` in each environment and verify that the output contains no Torch, Transformers, Ray, Playwright, Maturin, UI, browser, or model dependencies. Record the evidence status as `PASS`, `NOT_RUN`, or `BLOCKED` with the exact SHA and commands. The package lane does not add ML or UI dependencies to the default lifecycle.

A larger machine can pass, but the 4-worker, 12 GiB RSS, 24 GiB used-space, and 8K default/16K maximum context policies do not relax.

## Focused Verification

Changed files determine the default route.

```bash
python scripts/ci/test_impact.py \
  --changed-file src/codex/autonomy/doctor.py --json

.venv/bin/python -I -m codex.autonomy.cli verify --json
```

Unknown paths route to a small smoke set. G1 compiles and lints changed Python; G2 runs only the focused route; G3 uses a compact smoke profile; G4 checks secrets, paths, and lockfiles; G5 validates a candidate worktree, integration, and rollback. No gate calls a model endpoint.

A broad suite is never the default. It requires the explicit supervised option:

```bash
.venv/bin/python -I -m codex.autonomy.cli verify --full-suite --json
```

This mode is capped at two pytest workers and is not part of Codespace readiness.

```bash
.venv/bin/python -I -m codex.autonomy.cli daemon --once --json
```

`--once` runs one cycle and returns. The unbounded daemon mode is for an explicit operator session, not lifecycle startup.

## Optional Lanes

Optional setup is measured and fail-closed. It refuses a new heavy setup below 8 GiB free disk and enforces lane quotas before and after installation.

```bash
.venv/bin/python -I -m codex.autonomy.cli setup ui
.venv/bin/python -I -m codex.autonomy.cli setup rust
.venv/bin/python -I -m codex.autonomy.cli setup embedding
.venv/bin/python -I -m codex.autonomy.cli setup training
.venv/bin/python -I -m codex.autonomy.cli setup browser
```

`setup ui` installs the existing locked `ui` extra and the `cognitive_app` dependencies. It does not install Playwright Chromium. The `browser` lane owns Playwright and its browser cache.

The UI service lifecycle is explicit and loopback-only:

```bash
.venv/bin/python -I -m codex.autonomy.cli ui start --json
.venv/bin/python -I -m codex.autonomy.cli ui status --json
.venv/bin/python -I -m codex.autonomy.cli ui stop --json
```

API port `8765` and UI port `5173` bind to `127.0.0.1`. Ports stay private by default. No lifecycle command changes port visibility to organization or public.

Rust `target/`, `node_modules`, and Playwright browser output remain zero-size in the default lane. Existing generated output can be re-created by the explicit lane.

## Cache And Storage Policy

```bash
.venv/bin/python -I -m codex.autonomy.cli caches report --json
.venv/bin/python -I -m codex.autonomy.cli caches report --heavy --json
.venv/bin/python -I -m codex.autonomy.cli caches clean --json
.venv/bin/python -I -m codex.autonomy.cli caches clean --apply --json
```

Cleanup is dry by default. `--apply` is an explicit operation and selects only known reproducible, non-tracked over-quota output. It does not select active `.venv`, databases, model files, archives, lockfiles, source, or unknown untracked data.

| Output | Default | Heavy |
| --- | ---: | ---: |
| pip/UV cache, each | 1.5 GB | 3 GB |
| Python environments total | 1.5 GB | 2.5 GB |
| pre-commit | 512 MB | 512 MB |
| npm registry | 512 MB | 512 MB |
| cognitive_app/node_modules | 0 | 1.25 GB |
| Playwright browsers | 0 | 1 GB |
| Cargo registry | 0 | 750 MB |
| Rust target | 0 | 1.5 GB |
| pytest/mypy/Ruff output | 500 MB | 1 GB |
| local Codex runtime | 250 MB | 500 MB |
| models | 0 | 0 |
| embeddings | 0 | 750 MB |

A cache miss is a performance event, never a source-of-truth failure.

## Model And Provider Policy

The default provider context is 8K. 16K is explicit. 32K and 64K are not Codespace readiness/default contexts.

A local model is not required for doctor, verify, heal, rollback, or checkpoint. The legacy 14B Q4_K_M provider remains limited to the strict offline-workstation profile and is not supported by the 4C/16G/32G default. No model download occurs during this baseline implementation.

Provider output is always an untrusted unified diff. A provider failure cannot bypass governance or G0-G5. The supported fallback is a caller-supplied patch file applied through `git apply --check` in a managed worktree.

## Security And Ports

The core doctor and verification loop require no Codespace secret. The automatic Codespace credential is for explicitly authorized repository reads only. PATs, GitHub App credentials, signing keys, admin/webhook tokens, and MCP tokens are optional operational capabilities, not bootstrap requirements.

Sensitive values must remain in Codespaces secrets, never `containerEnv`, source files, logs, checkpoints, or patch bundles. Lifecycle hooks never print token values or token lengths and do not persist private keys merely because a hook ran.

- Port `8765`: optional CLI API, loopback/private.
- Port `5173`: optional Cognitive App, loopback/private.
- No automatic public or organization visibility.
- No fork-PR secret use.

## Session Stop And Resume

Runtime checkpoints are the default and live under `CODEX_RUNTIME_DIR`. Repository-local checkpoints require an explicit compatibility mode. Generated handoff/continuation/startup files are not governance authority.

```bash
python scripts/autonomous/codespace_session_guard.py checkpoint --runtime-only
python scripts/autonomous/codespace_session_guard.py resume
python scripts/autonomous/codespace_session_guard.py stop \
  --runtime-dir "$HOME/.codex/runtime"
```

The stop report includes branch, exact HEAD, changed and untracked files, checkpoint, managed worktrees, active/stale leases, sensitive-path blockers, and cleanup outcomes. It does not create a patch bundle when Git inventory is unknown or a protected path is present.

**Codespace deletion can delete unpushed work, and it may not be recoverable.**

## Prebuild Policy

Prebuilds remain disabled. A prebuild is justified only after a measured cold/warm run proves at least five minutes of savings, incremental image growth stays below 3 GB, configuration uses one region and one retained version, triggers are configuration-change or weekly rather than every push, and no user secret is required during prebuild.

Cold-start, warm-start, and custom-image-size claims for this baseline are `UNKNOWN`; no disposable Codespace timing/build-size run was available for this implementation.

## Evidence Notes

After explicit optional-output cleanup, the measured development machine reported approximately 24.8 GiB free, 6.5 GiB used, no default UI/Rust/Playwright/model output, and all 17 safety-doctor checks passing. Run the doctor, cache report, and focused route commands on each Codespace rather than treating this snapshot as live capacity proof.
