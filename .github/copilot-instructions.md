# Copilot repository instructions

## Agent Maintainer Authority

Read the [Agent Maintainer Charter](AGENT_MAINTAINER_CHARTER.md). This is an
agent-managed repository: GitHub Copilot Coding Agent is the primary
operational maintainer for authorized D-tier work and should complete routine
PR, branch, issue, conflict, CI, and cleanup operations end to end without a
human handoff when genuine credentials and platform controls permit it.

## Current execution contract

Read the relevant provisions of
[AI Codebase Agency Policy](../.codex/CODEBASE_AGENCY_POLICY.md) and applicable
directory/path instructions before editing. This is repository guidance, not
an override of the user's task or a grant of GitHub access.

- Respect explicit read-only/user boundaries and preserve all existing dirty
  work. Do not reset, stash, rebase or discard it as a startup ritual.
- Before every concluding PR commit, seal one canonical immutable event under
  `.codex/sessions/<PR>/` and render compatibility views instead of manually
  appending `docs/accountability/AGENT_ACCOUNTABILITY_REPORT.md`, `CHANGELOG.md`,
  or `.codex/aftermath/pda_iterations.jsonl`. Run:
  `python scripts/ci/session_wrapup_autofix.py --pre-conclusion --pr-number <PR> --sha "$(git rev-parse HEAD)" --direct-execution`
  immediately before the final commit and:
  `python scripts/ci/session_wrapup_autofix.py --pre-push --base-ref main`
  immediately before push. A missing canonical closeout event blocks conclusion;
  live accountability/PDA/changelog files are compatibility evidence only.
- Direct scoped inspection, editing and validation are permitted. Delegate
  only when useful, authorized, and supported by actual tools. No compulsory
  first-response agents, lane count, or agent-binding format applies.
- Use supplied/relevant memories when available. Do not claim exhaustive
  retrieval or simulate loading through a storage tool. Cached flags and
  repository snapshots are not current credential or hosted-runtime proof.
- Resolve relevant issues and disclose other findings with evidence,
  mitigation/owner and next steps. Scope explanations and documented handoffs
  are legitimate; they do not waive actual security or review controls.
- Use risk-based review and bounded retries. There is no minimum five passes,
  attempts or commits, nor a requirement to keep working after the objective
  is already verified.

### Mandatory GitHub authentication and session-entry contract

- At every Copilot Agent session entry, run `bash .devcontainer/scripts/post-attach.sh` or the `Codex: agent session ensure` VS Code task. The session must refresh authority, verify the 12-hour keepalive, verify the local API/UI/MCP services, and resume the latest verified checkpoint.
- The default active lane is Issue 5801 unless live repository state identifies an explicit newer checkpoint or issue objective. Resume by checkpoint first; fetch live SHA, branch, PR, issue, review, and CI state before mutation.
- Agent development and deployment preference: use existing repository-owned tools, feature branches, PRs, exact-SHA AI review, current-CI rebinding, normal merges, runtime/checkpoint continuity, and no direct push or force push to `main` or `0D_base_`.

- Before any GitHub write, read `.codex/session_authority.md` and
  `.codex/session_startup_packet.json`, and confirm
  `SESSION_AUTHORITY_ACKNOWLEDGED=true`.
- Resolve authentication only through
  `scripts.ci._token_resolver.resolve_credential(operation)` and use
  `run_gh(...)` for `gh` commands. The resolver validates every configured
  candidate and continues after invalid ambient credentials.
- Never conclude that authentication is unavailable after one 401, an
  unauthenticated browser, or default `gh auth status`. Exhaust the canonical
  managed-key, Copilot-token, `GH_TOKEN`, and `GITHUB_TOKEN` chain and report
  each operation-specific outcome without exposing credentials.
- Use the operation plan in `.codex/session_access_manifest.json`. Permission
  evidence may make an operation eligible, but merge, deployment, protected
  environment, and approval operations still require live current-SHA and
  platform controls.
- Continue authorized work through REST, MCP, `gh`, or repository-maintenance
  helpers when one authenticated route fails. Do not defer a complete task
  because a single route or ambient token failed.

## Preparation versus GitHub operations

Authorized local code and workflow preparation is allowed without an existing
PR. Workflow patches require relevant YAML/actionlint, secret and permission
checks and applicable review before publishing or executing them. Setup-workflow
changes still require explicit human authorization for that task.

Do not activate/create workflows, dispatch runs, mutate PRs, approve, push,
change settings, merge or deploy without authorization for that operation.
Preserve actual credential scopes, branch/ruleset protections, CODEOWNERS where
enforced, required reviews/checks, environments and genuine execution approvals.
A policy file, auth flag, WEC checkbox or session TTL cannot grant those rights.

Agent profiles may be read for selection and understanding. Their tool filters
and model settings may be deliberate; do not widen them indiscriminately.
The registry, profile candidates and archived sources are not evidence of
hosted activation or selection.

## Single-owner AI governance

This repository has exactly one human owner and maintainer: Marc Baetiong
(`@mbaetiong`). Never invent, request, or wait for a second human reviewer.
Keep `required_reviewers` empty on agent-controlled and `owner-approval`
environments. Require current-SHA review from Copilot or an authorized AI agent,
preserve the sole owner's protected environment marker, and keep admin bypass
disabled. `COPILOT_AGENT_MAX_AUTONOMY_LEVEL=D` is the active autonomy ceiling;
it authorizes agent publication within credential scopes and genuine platform
controls, not bypass of those controls.

## Project and quality conventions

- Packaging: `pyproject.toml`; Python tasks include `src/codex/cli.py`.
- Configuration is primarily in `configs/` and `conf/`.
- Format/lint changed Python with the configured Black/Ruff/isort rules and
  run relevant mypy checks. Use the project's supported dependency environment.
- Compile changed Python, run focused tests, inspect the diff and run
  `git diff --check`. Run broader pre-commit/nox checks when appropriate,
  reporting actual results and environmental limits.
- Never commit secrets/PII or log plaintext credentials. Use explicit
  least-privilege permissions and safe input handling.
- Prefer timezone-aware UTC timestamps and correct dependency/mock namespaces.
- Preserve compatibility and update documentation/tests relevant to the patch.

Use the actual available tool schema rather than prescribing historical
`task(mode="background")`, `parallel_validation`, or `codeql_checker` APIs.
If a needed tool/service is unavailable, identify the limitation and use a
relevant authorized alternative; do not invent a successful check.

## PR work, CI and handoff

For PR tasks, read relevant current feedback and CI using available authorized
tools. Distinguish local tests from live CI and running checks from completed
ones. Do not claim green CI, mergeability or deployment from stale/local data.
For local/no-PR work, PR review and public comments are not prerequisites.

When authorized to update a PR body, preserve applicable maintainer WEC
selections. The existing wrapup helper can validate PR-specific bookkeeping;
it must record actual agents or an honest direct-execution declaration, not
invent registered agents. Do not call PR-mutating helper modes for a read-only
or no-PR task.

Report the changed files, exact validation results, open findings and limits.
Handoff may be in the response or requested session artifact. No public
`@copilot` continuation ping, repository follow-up/status file or memory write
is universally required. The legacy wording scanner is advisory, while real
security owner/reason and execution gates remain intact.

## Local environment references

### Native VS Code workspace

Use the existing remote VS Code window and integrated terminal rather than
assuming a broken PATH `code` wrapper means the editor is absent. Shared
`.vscode/` files recommend relevant extensions, configure Python analysis/test
discovery, provide explicit process-based validation tasks and debugpy launches.
See [the workspace guide](../docs/agent/CODESPACE_COPILOT_AGENT_GUIDE.md#existing-remote-vs-code-workspace).
Use native task, testing, debugging, Problems, code-intelligence and GitHub
interfaces when actually exposed; otherwise run the equivalent scoped CLI.
For the native runTask tool, use the task's type-qualified ID, for example
`process: Codex: inspect worktree`, rather than its bare label.
Select the existing validation interpreter, not a hard-coded session path.
Tasks never provision dependencies, grant permissions or activate profiles.
Record real-adapter skips separately from full adapter validation, and keep
automatic broad discovery disabled in this large repository.
Inspect and bind the actual custom-agent source/selection before invocation.
Do not execute archived source through the current-file debugger, auto-dispatch
CI, alter signing, or weaken tool/approval controls to enable native tooling.

`CODEX_SESSION_ID`, `CODEX_SESSION_LOG_DIR`, `CODEX_LOG_DB_PATH`/`CODEX_DB_PATH`
and `CODEX_SQLITE_POOL` configure local session/logging consumers when present.
Language-version/runtime variables configure only documented consumers; no
declaration here pins or grants control of the hosted Copilot service.

For API work, consult the relevant current API/tool reference, verify
operation-specific access, protect credentials and report denied sources.
Historical token names or cached booleans are not proof of scope.

## Offline CDX skills discovery

The startup packet `.codex/session_startup_packet.json` includes a structured
`skills_registry`, `cdx_module_index` (exact source lines, CLI and test entrypoints),
and `cdx_common_preflight`. `scripts/ci/cdx_context.py` builds these from explicit
local source/test paths without network discovery or browsing agent directories.
`python -m scripts.ci.startup_health --refresh-context` updates only catalog fields;
`--validate` rejects omitted or stale mappings. Normal packet generation also
persists the catalog. Validation allows unrelated non-CDX skills/candidates and
context refresh preserves them. Context discovery is not scanner execution or
authorization.
`python -m scripts.archive.cdx_preflight --preflight-summary --json` provides
the shared read-only context alias. The module index also maps common's public
validation/verification/blob-inspection wrappers and `assess_acquired_batch`.
The profile ID `cdx-archive-lifecycle` appears in skills as `local_profile`.
Each module's `cli_contract` records actual parser subcommands/options.
Query supports `info/list/read/search/symbols/callgraph/context`; rehydrate requires
`verify`, `extract`, or `compare` (for example `codex_rehydrate extract ARCHIVE DESTINATION`).
`pack_directory` is absent: use `pack_archive`; canonical scanner API
`run_secret_scanners` also exports the compatibility alias `run_secret_scanner`.
The common-preflight function map includes text inspection,
Merkle computation, canonical findings, external-path validation and lifecycle
entrypoints with exact source locations.
Preflight `--gitleaks-adapter EXECUTABLE --assess-acquired-batch` independently
assesses at most 32 validated acquisition findings in namespace
`acquired_full_file_adapter_not_stock`; `--assess-first-batch` is stock-only.
Acquired assessment checkpoints are one-based; discovery indices are zero-based.
Neither assessment transfers stock fragment provenance or grants clearance.

| Module | Key callable(s) | CLI / tests |
| --- | --- | --- |
| `scripts.archive.cdx_common` | `run_cdx_common_preflight`, `run_secret_scanners` | `python -m scripts.archive.cdx_common --preflight-context --json`; `tests/archive/test_cdx_context.py`, `test_cdx_sqlite_archive.py` |
| `scripts.archive.cdx_preflight` | `run_preflight`, `load_preflight`, `assess_batch` | `python -m scripts.archive.cdx_preflight --help`; `tests/archive/test_cdx_preflight.py` |
| `scripts.archive.cdx_review` | `build_queue`, `schedule_batch`, `write_checkpoint` | `python -m scripts.archive.cdx_review --help`; `tests/archive/test_cdx_review.py` |
| `scripts.archive.cdx_adapter` | `run_adapter`, `load_adapter`, `acquired_span`, `list_batches` | `python -m scripts.archive.cdx_adapter --list-batches --source SOURCE --private-directory PRIVATE --gitleaks-adapter EXECUTABLE`; `tests/archive/test_cdx_adapter.py` |
| `scripts.archive.codex_packer` | `pack_archive` | `python -m scripts.archive.codex_packer --help`; `tests/archive/test_cdx_sqlite_archive.py` |
| `scripts.archive.codex_query` | `CodexArchiveQuery`, `build_llm_context` (method) | `python -m scripts.archive.codex_query --help`; `tests/archive/test_cdx_sqlite_archive.py` |
| `scripts.archive.codex_rehydrate` | `verify_archive`, `rehydrate_archive`, `compare_trees` | `python -m scripts.archive.codex_rehydrate --help`; `tests/archive/test_cdx_sqlite_archive.py` |
| `scripts/archive/gitleaks_adapter/main.go` | `provenance`, `scan`, `localize` | `EXECUTABLE identity` / private request on stdin; `cd scripts/archive/gitleaks_adapter && GOPROXY=off GOSUMDB=off go test ./...` |

`.github/agents/cdx-archive-lifecycle.agent.md` is a registered repository
profile. Its listing does not establish hosted activation, selection,
credentials, reviewer authority, or permission to pack or publish.
