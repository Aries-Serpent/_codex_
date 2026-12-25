# Azimuthal Session Continuity Campaign

> **Campaign status:** Reconciled continuation; PR #5970 promotion complete
**Campaign feature:** GitHub issue #5858
> **Campaign owner:** @mbaetiong
> **Execution model:** Copilot-maintained, multi-lane, evidence-bounded, fail-closed
> **Canonical plan:** this file
> **Completed continuity feature:** Issue #5854 / merged PR #5857
> **Completed integration PR:** PR #5969 to `0D_base_`
> **Completed promotion PR:** PR #5970 (`0D_base_` to `main`)
> **Active promotion PR:** None

## Objective

Consolidate repository planning, session recovery, campaign coordination, branch drift, and azimuthal/review evidence into one executable, auditable campaign operating state.

The campaign must reuse existing repository primitives rather than create a second control plane. It must preserve live branch and hosted-agent uncertainty, separate evidence from approval, and prevent stale plans or historical checkpoints from being mistaken for current authority.

## Live Anchors

These anchors are current for the 2026-12-25 reconciliation and must be re-fetched before every mutation:

- Repository: `Aries-Serpent/_codex_`
- Continuity issue: `#5854` (preservation lineage)
- Continuity PR: `#5857` (merged)
- Campaign epic: `#5858`
- Lane issues: `#5859` L1, `#5860` L2, `#5861` L3, `#5862` L4, `#5863` L5, `#5864` L6, `#5865` L7, `#5866` L8
- Integration PR: `#5969`, squash merge `691e6ef1ef6d271a1be3be38a8932e181992838e`
- Promotion PR: `#5970`, squash merge `26fb9f20513ca32f88173092876bd76c67706709`
- Current `main` and `0D_base_` head: `26fb9f20513ca32f88173092876bd76c67706709`
- Current `0D_base_` and `main` trees: identical
- Active open PR count: zero
- Required checks on the final promotion head: 65 passed, 0 pending, 0 failed
- Exact-SHA AI review: `cognitive-brain[bot]` approved the promotion head
- Latest runtime continuity checkpoint: `cp_20261225_0e0fc783`
- Keepalive: active until the owner says exactly `Begin wrapping up VSCode Codespace and prepare for clean session closure.`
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

## Checkpoint Issue Registry

The checkpoint ledger has dedicated durable issues so no task depends on historical comments alone:

| Checkpoint | Current issue | Live scope |
|---|---|---|
| T00 / B01-B10 | https://github.com/Aries-Serpent/_codex_/issues/5980 | Missing branch-review evidence and B-entry meaning |
| T01 / G01-G06 | https://github.com/Aries-Serpent/_codex_/issues/5981 | Authority, executor, interpreter, sandbox and reject paths |
| T02 / G07-G08/G11-G12 | https://github.com/Aries-Serpent/_codex_/issues/5982 | Durable evidence, reconciliation and exactly-once outcomes |
| T03 / G09-G10/G13-G17 | https://github.com/Aries-Serpent/_codex_/issues/5983 | Brain, PDA, calibration and SQLite compatibility |
| T04 / G31-G33 | https://github.com/Aries-Serpent/_codex_/issues/5984 | Approval, D-capable promotion and E-to-D hosted authority |
| T05 / G34-G37 | https://github.com/Aries-Serpent/_codex_/issues/5985 | Publishing provenance and Trusted Publisher controls |
| T06 / G29 | https://github.com/Aries-Serpent/_codex_/issues/5986 | Skills, retained evidence and independent review |
| T07 / G27-G28 | https://github.com/Aries-Serpent/_codex_/issues/5987 | Live observer and post-attempt integration |
| T08 / G18-G24 | https://github.com/Aries-Serpent/_codex_/issues/5988 | Monitoring, healing, evolution and persistent trends |

G01-G40 remain attached to these T-family issues rather than creating standalone gap-only trackers. A checkpoint issue may be closed only after exact-SHA verification, independent negative/boundary coverage, an explicit owner/mitigation, and a copyable continuation or rollback record.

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

Session guard:
- Keep Codespace keepalive active until the owner says exactly:
  `Begin wrapping up VSCode Codespace and prepare for clean session closure.`
- Preserve dirty, staged, ignored, and untracked work.
- Read the maintainer charter, agency policy, session authority, startup packet,
  and operation manifest before any GitHub write.
- Set SESSION_AUTHORITY_ACKNOWLEDGED=true and use canonical credential resolution.

Live binding:
1. Fetch origin and bind `main`, `0D_base_`, exact head SHAs, open PRs,
   open issues, checks, reviews, unresolved threads, branch protection,
   and worktree state.
2. Current state: PR #5969 and PR #5970 are merged; PR #5970 is the
   exact-SHA promotion to main. No open PR currently exists.
3. Confirm main and 0D tree equality. Recreate 0D_base_ from main if
   and only if no open PR depends on it and no live control denies the ref.
4. Do not reset, stash, force-push, bypass controls, mutate tenant state,
   activate workflows, publish packages, or merge stale evidence.

Issue reconciliation:
- Reconcile all open issues 5798, 5799, 5800, 5801, 5802, 5804, 5808,
  5810, 5854, 5858, 5859, 5860, 5861, 5862, 5863, 5864, 5865,
  5866, 5915, and 5916.
- Replace stale PR #5766, #5855, and #5868 instructions with current
  PR #5969/#5970 evidence.
- Record exact SHAs, 65/0/0 promotion checks, 89 Phase 4 tests,
  84 continuity/orchestration tests, 248/0 profile validation,
  and M365 structural validation where applicable.
- Close only issue work whose fresh acceptance evidence is complete.
- Keep 5916 external-blocked and never infer tenant enablement or
  hosted activation from local package success.

Checkpoint issue creation:
- Search before creation for an exact marker in issue title/body.
- Idempotently create:
  checkpoint:T00-B01-B10, T01, T02, T03, T04, T05, T06, T07, T08.
- Attach G01-G40 to the appropriate T-family issue rather than creating
  standalone gaps.
- Link each issue to #5858 and relevant existing lane issue.
- Include current SHA, completed evidence, remaining criteria, owner,
  blocker, falsification condition, validation commands, bounded PR,
  rollback state, labels, and stop condition.

Implementation and validation:
- Use short-lived copilot/ branches and bounded sub-PRs.
- Parallelize independent read-only lanes; serialize implementation writes.
- Use the Rubber-Duck Reconciler and GitHub PR Adversarial Reviewer.
- Run focused tests, formatting, lint, type, YAML, security, diff,
  closeout, exact-SHA review, and merge-gate checks.
- Re-run no cached/current-SHA evidence as fresh proof.
- Seal canonical PR closeout events and compatibility views.
- Stop after three unsuccessful retries and publish the exact blocker,
  attempted commands, residual owner, and next authorized action.

Final output:
- exact SHAs and branch alignment
- issue operation table
- PR/commit table
- validation counts and limitations
- unresolved owners and blockers
- rollback and cleanup evidence
- one self-contained continuation prompt

Final preference question:
Do you prefer future sessions to use issue-led staging, direct 0D/main
alignment, or a stricter current-SHA PR-review gate?
```
