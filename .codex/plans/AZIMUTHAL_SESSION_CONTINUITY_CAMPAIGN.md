# Azimuthal Session Continuity Campaign

> **Campaign status:** Active continuation, PR #5868 promotion readiness
**Campaign feature:** GitHub issue #5858
> **Campaign owner:** @mbaetiong
> **Execution model:** Copilot-maintained, multi-lane, evidence-bounded, fail-closed
> **Canonical plan:** this file
> **Completed continuity feature:** Issue #5854 / merged PR #5857
> **Integrated dependency/auth PR:** merged PR #5882 into merged PR #5876
> **Active promotion PR:** PR #5868 (`0D_base_` to `main`)

## Objective

Consolidate repository planning, session recovery, campaign coordination, branch drift, and azimuthal/review evidence into one executable, auditable campaign operating state.

The campaign must reuse existing repository primitives rather than create a second control plane. It must preserve live branch and hosted-agent uncertainty, separate evidence from approval, and prevent stale plans or historical checkpoints from being mistaken for current authority.

## Live Anchors

These anchors are current for the PR #5868 continuation and must be re-fetched before every mutation:

- Repository: `Aries-Serpent/_codex_`
- Continuity issue: `#5854` (completed preservation lineage)
- Continuity PR: `#5857` (merged)
- Campaign epic: `#5858`
- Lane issues: `#5859` L1, `#5860` L2, `#5861` L3, `#5862` L4, `#5863` L5, `#5864` L6, `#5865` L7, `#5866` L8
- Active promotion PR: `#5868`
- Active promotion head/base: `0D_base_` -> `main`
- Exact 0D head at continuation start: `25f187afb0fadf95c93f0a3efb996b4f257cedbe`
- Exact main base at continuation start: `4e0b834d369dc4ff6acf92932bc1f678ec7d70f3`
- Integrated source PRs: `#5876` at merge `25f187...`; `#5882` at merge `cafa6522...`
- At start, `main` was an ancestor of 0D, 0D was 74 commits ahead, and the three-way merge tree was conflict-free.
- The continuation branch publishes fixes through sub-PRs into `0D_base_`; PR #5868 rebinds to each resulting exact 0D head.
- No historical handoff, checkpoint, PR comment, CHANGELOG entry, or older-SHA approval is live evidence by itself.

## Scope

The campaign is divided into independently reviewable lanes.

| Lane | Scope | Required output |
|---|---|---|
| L1 | Live-state and contradiction reconciliation | Live SHA/PR/issue/workflow snapshot and stale-artifact register |
| L2 | Campaign state and lane manifest schema | Versioned campaign manifest and evidence binding |
| L3 | Plan registry and documentation consolidation | One active planset and lifecycle classification for every plan |
| L4 | Azimuthal lane and rubber-duck/adversarial orchestration | Read-only lanes, reconciliation record, and falsification ledger |
| L5 | Session recovery and continuity integration | Canonical checkpoint/resume/handoff behavior and crash tests |
| L6 | Hosted profile and MCP activation verification | Proven effective profile/tools or explicit unavailable/unknown state |
| L7 | Branch and merge integration | 0D/main/feature ancestry checks and bounded PR lanes |
| L8 | Validation and continuation handoff | Independent evidence, rollback, final continuation prompt |

## Non-Goals

- Direct commit or push to `0D_base_` or `main`.
- Merging, promoting, deploying, or closing PR/issue state without exact live evidence.
- Workflow dispatch or repository-setting mutation as part of planning.
- Secret rotation or credential logging.
- Resetting, stashing, cleaning, rebasing, or deleting dirty user work.
- Treating a local test pass as hosted CI proof.
- Treating agent registry entries or profile files as proof of hosted activation.

## Existing Foundations

Reuse before extending:

- `.codex/plans/LEAN_WORKFLOW_OS_PLANSET.md`
- `.codex/plans/ACTIVE_OBJECTIVE_BACKLOG.md`
- `src/aries_serpent_core/copilot_campaign.py`
- `src/orchestration/contracts/lane_manifest.py`
- `src/codex/institutional/review.py`
- `src/codex/institutional/assurance.py`
- `src/aries_serpent_core/skills/rubber_duck_review/manifest.yaml`
- `src/aries_serpent_core/skills/adversarial_validation/manifest.yaml`
- `src/aries_serpent_core/skills/assurance.py`
- `scripts/ci/session_recovery.py`
- `scripts/cognitive/session_checkpoint_manager.py`
- `scripts/cognitive/session_resume_engine.py`
- `scripts/copilot_session_log_retriever.py`
- `scripts/ci/session_wrapup_autofix.py`
- `.codex/templates/continuation/standard.md.jinja2`
- `.codex/templates/continuation/structured.json.jinja2`

Do not add a parallel campaign database, reconciliation engine, lane manifest format, or continuation store when an existing primitive can be extended safely.

## Campaign State Schema

A campaign checkpoint must include:

- `campaign_id` and predecessor/successor checkpoint IDs
- Objective and acceptance criteria
- Repository, branch, base SHA, candidate/head SHA, PR, issue, and cutoff time
- Policy/effective-profile/tool visibility snapshot
- Lane IDs, bearings, owners, execution mode, dependencies, read/write scopes, and budgets
- Findings, evidence references, assumptions, and confidence
- Relations: `equivalent`, `contradicts`, `depends_on`, `supersedes`, `narrows`, `supports_minority`
- Falsification condition for each material conclusion
- Reconciliation stage and convergence/dissent outcome
- Assurance nodes and unresolved blockers
- Rollback and continuation semantics
- Next authorized action and explicit stop conditions

A candidate checkpoint is stale if the manifest, candidate SHA, base SHA, policy revision, or effective tool/profile visibility changes.

## Execution Sequence

### Phase 1 — Live binding

- Fetch origin refs and PR/issue/workflow state.
- Record 0D, main, PR head, branch, worktrees, and local dirty state.
- Classify stale, contradictory, active, and historical artifacts.
- Stop on live-state mismatch.

### Phase 2 — Plan consolidation

- Inventory active plans and continuation files.
- Mark each as active, superseded, complete, historical, contradictory, blocked, or unverified.
- Preserve only one active planset.

### Phase 3 — Parallel lane analysis

- Run independent read-only bearings.
- Require evidence tier and falsification condition per finding.
- Preserve minority/dissent findings.
- No lane may mutate sibling state or approve/reject on behalf of the campaign.

### Phase 4 — Rubber-duck reconciliation

- Restate objective and acceptance criteria.
- Separate observations, assumptions, inferences, and conclusions.
- Challenge simpler alternatives.
- List missing evidence and contradiction impacts.
- Recommend converge, reopen, continue, or controlled stop.
- No write or authority claims.

### Phase 5 — Adversarial evidence challenge

For every material claim use applicable checks:

- exact-SHA live state;
- negative/boundary test;
- independent reproduction;
- branch ancestry and required-control verification;
- checkpoint integrity and replay;
- secret/symlink/archive safety;
- profile/tool visibility;
- rollback and handoff replay.

Partial evidence cannot close an objective.

### Phase 6 — Bounded implementation

- Create or rebind one `copilot/session-*` branch.
- Implement one lane at a time through explicit lane manifests.
- Preserve dirty and untracked work.
- Run the narrow technical checks before broader checks.
- Open a sub-PR only after exact write scope and live evidence are proven.

### Phase 7 — Independent validation

- Run a separate implementation and reproduction verifier.
- Compare evidence, not just conclusions.
- Publish exact commands, SHAs, outputs, and unresolved limits.
- Never claim green CI or mergeability from local-only evidence.

### Phase 8 — Continuation and handoff

- Update the canonical campaign record.
- Record predecessor/successor checkpoints.
- Generate a self-contained continuation prompt.
- Name next permitted action and stop conditions.

## Lane Issue Decomposition

- Epic: https://github.com/Aries-Serpent/_codex_/issues/5858
- L1 Live State: https://github.com/Aries-Serpent/_codex_/issues/5859
- L2 Campaign Schema: https://github.com/Aries-Serpent/_codex_/issues/5860
- L3 Plan Registry: https://github.com/Aries-Serpent/_codex_/issues/5861
- L4 Azimuthal Orchestration: https://github.com/Aries-Serpent/_codex_/issues/5862
- L5 Session Recovery: https://github.com/Aries-Serpent/_codex_/issues/5863
- L6 Hosted Profile/MCP: https://github.com/Aries-Serpent/_codex_/issues/5864
- L7 Branch/PR Alignment: https://github.com/Aries-Serpent/_codex_/issues/5865
- L8 Independent Validation/Handoff: https://github.com/Aries-Serpent/_codex_/issues/5866


Create these as separate issues linked to the feature epic:

1. **L1 — Live-state and contradiction reconciliation**
   - `P0`, read-only
   - Bind PR/issue/branch/0D/main/worktree/workflow evidence.
2. **L2 — Campaign state and lane manifest schema**
   - `P0`, implementation
   - Add versioned campaign records and lane manifests around existing contracts.
3. **L3 — Active plan registry and stale-plan consolidation**
   - `P0`, implementation/documentation
   - Lifecycle-classify plans and remove active ambiguity.
4. **L4 — Azimuthal lane orchestration and reconciliation**
   - `P1`, implementation
   - Add read-only lane dispatch, rubber-duck reconciliation, and adversarial validation.
5. **L5 — Session recovery and continuity integration**
   - `P1`, implementation/tests
   - Reconcile existing checkpoint/resume/handoff primitives and crash recovery.
6. **L6 — Hosted profile and MCP activation verification**
   - `P2`, read-only first
   - Prove effective profile tools or explicitly mark unavailable/unknown.
7. **L7 — Branch drift, 0D/main alignment, and PR folding**
   - `P1`, bounded Git/PR lane
   - Align branch/PR state and fold work without destructive deletion or direct base mutation.
8. **L8 — Independent validation and continuation handoff**
   - `P1`, verification
   - Execute acceptance checks and publish final evidence/continuation state.

## Acceptance Criteria

- One canonical active campaign planset exists.
- Every lane has a manifest, evidence lock, isolation scope, owner, dependency, and stop rule.
- Historical plans are classified, not silently overwritten or promoted.
- Session, checkpoint, handoff, and live Git state share exact SHA/context binding.
- Rubber-duck and adversarial results remain distinct from approval.
- Hosted activation is proven or reported unavailable/unknown.
- Independent reproduction is separate from implementation verification.
- Branch cleanup uses live PR/ancestry/protection evidence and no dirty-work reset.
- A continuation prompt can restore the exact objective and next action after crash or browser loss.

## Stop Rules

Stop or reopen if:

- live SHA/base/PR/issue/workflow state changes;
- write scope or signing is uncertain;
- required checks or exact-SHA review are unresolved;
- lane evidence has mixed candidate/context identities;
- critical findings lack reproducible evidence;
- a reconciler or institutional review is treated as approval;
- hosted activation or effective tools are not proven;
- dirty/untracked work would be reset or overwritten;
- branch deletion could remove open PR work or unmerged unique commits.

## Initial Copilot Continuation Prompt

```text
Continue the Azimuthal Session Continuity Campaign.

Start from the verified promotion state:
1. Fetch origin and bind `main`, `0D_base_`, PR #5868, exact head/base SHAs, checks, and review threads.
2. Read this campaign plan, `.github/AGENT_MAINTAINER_CHARTER.md`, `.codex/CODEBASE_AGENCY_POLICY.md`, and PR #5868 live state.
3. Confirm local and remote 0D alignment, preserve dirty/untracked work, and classify any local-only continuation artifact before editing.
4. Create a short-lived remediation branch from `0D_base_`; publish through a sub-PR into 0D so PR #5868 automatically advances.

Current continuation objectives:
- Resolve all unresolved PR #5868 threads in the handoff, auth, reviewer, keepalive, merge-gate, sanitizer, pickle, and AI-review surfaces.
- Fix merge-commit handling in `.github/workflows/agent-auth-delegation.yml` for REQ-4/REQ-5 and base-range checks.
- Commit this plan and all active continuation records; no required file may remain local-only.
- Re-run exact-SHA AI review and all applicable CodeQL, Semgrep, Trivy, quality, determinism, preflight, docs, and workflow gates.
- Merge the sub-PR only after clean exact evidence, then rebind PR #5868 to the new 0D head.
- Merge PR #5868 into `main` only after terminal current-SHA evidence, then align and clean the workspace.

Do not force-push, bypass controls, dismiss real security alerts, reuse old-SHA approval, or delete any branch still depended on by an open PR.

The final output must include exact SHAs, validation counts, resolved/unresolved findings, live check state, cleanup evidence, rollback state, and a self-contained next-continuation prompt.
```
