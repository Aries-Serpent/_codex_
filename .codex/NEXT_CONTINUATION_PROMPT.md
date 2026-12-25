## Next Continuation Prompt

```text
Continue Aries-Serpent/_codex_ from live 0D_base_/main state.

Objective:
Refresh the live continuation checkpoint, remove duplicate historical promotion work, and close the quickest bounded evidence gaps before expanding scope.

Verified live state:
- HEAD: 9a690c5fb27473c89e45c9185bb0c8c9d9be360f
- 0D_base_: 9a690c5fb27473c89e45c9185bb0c8c9d9be360f
- main: 9a690c5fb27473c89e45c9185bb0c8c9d9be360f
- PR 5967: closed and merged by b3a5082d7e2f66f85d04c7e2015f09c200f666e6
- Open PR count: 0
- Worktree: clean
- Latest repository checkpoint: cp_20261224_25c7fda1
- Latest runtime checkpoint: cp_20261225_07bdd357
- Runtime continuation checkpoints: cp_20261224_7bf61b1b and cp_20261224_4278e2e0
- Task ledger: AGENT-SELF-IMPROVEMENT-001 remains scoped_continuation_verified_with_open_gaps

Immediate work:
1. Continue from runtime checkpoint cp_20261225_07bdd357.
2. Verify the live startup packet and the newest checkpoint before mutation.
3. Re-run PR 5967 closeout-status only if it is needed for final evidence.
4. Do not replay promotion, merge, approval, workflow dispatch, or closeout operations already completed by PR 5967.

Highest-value next bounded objective:
- Advance AGENT-SELF-IMPROVEMENT-001 phase 4/5 evidence only with permitted local or live sources.
- Phase 4 is partial: live-signal and existing-pipeline integration remain open.
- Phase 5 is blocked: registry/profile access and hosted activation evidence were unavailable.
- Do not claim hosted agent selection, profile activation, deployment, PyPI publication, exact-SHA merge authority, or successful Python CodeQL analysis.

First checks:
1. Fetch origin and verify the live branch, HEAD, PR, review, and open-PR state.
2. Read `.codex/runtime/session_startup_packet.json`, this prompt, and the runtime continuation store.
3. Verify the latest checkpoint and worktree before mutation.
4. Run focused tests and secret/diff checks for the selected bounded objective.

Rules:
- Preserve the worktree; do not reset, stash, clean, rebase, or force-push.
- Do not push directly to 0D_base_ or main.
- Do not mutate PRs, workflows, settings, environments, releases, or deployments without live exact-SHA and owner controls.
- Record real validation, limits, and next owner decision. No duplicated session or promotion replay.

After each meaningful milestone:
1. Update `.codex/session_handoff.json`.
2. Create a runtime continuation checkpoint.
3. Re-run strict readiness and secret/diff checks.
4. Refresh this prompt only after live state has been rechecked.
```
