## Next Continuation Prompt

```text
Continue Aries-Serpent/_codex_ from No active issue and PR #5942.

Objective:
Complete PR5942 exact-SHA merge to main and final branch/worktree cleanup

Verified handoff state:
- Branch: copilot/final-closeout-refresh-20261218
- HEAD: 4e20197b5516f427485d6c8d934efc42a7c8cc32
- origin/main: 4fa81d9ce6265dee0b820ee98031d9d46605b286
- origin/0D_base_: 6e20081ae763cc1fa4c5447c11bb44cced6a76d7
- Checkpoint: cp_20261219_aa70f6f4
- Bundle: none

Completed:
- [x] Refreshed live authority and MCP/azimuthal implementation state
- [x] Merged live main into PR5942 and resolved conflict state
- [x] Refreshed live authority and PR5942 merge-head continuity state
- [x] Merged live main into PR5942 and preserved the azimuthal/MCP closeout implementation
- [x] Published final PR5942 MCP, azimuthal, and closeout evidence
- [x] Integrated live main into PR5942 merge-head continuity

Pending:
- [ ] Run PR5942 closeout guard and exact-SHA checks
- [ ] Merge PR5942 into main after exact-SHA AI and CI controls
- [ ] Align 0D_base_ with main and delete proven redundant iteration branches
- [ ] Run PR5942 exact-SHA AI/CI gate and merge into main
- [ ] Align 0D_base_ with main and delete proven redundant branches/worktrees
- [ ] Run PR5942 exact-SHA AI/CI gate and merge to main
- [ ] Align 0D_base_ with main and remove stale worktrees/branches

First checks:
1. Fetch origin and verify live branch, issue, PR, SHA, review, and check state.
2. Read .codex/session_handoff.json and .codex/NEXT_CONTINUATION_PROMPT.md.
3. Preserve dirty/untracked work; do not reset, stash, clean, rebase, or force-push.
4. Run strict readiness and verify the latest checkpoint or bundle before mutation.

Rules:
- No direct push to 0D_base_ or main.
- No merge, promotion, deployment, workflow dispatch, secret rotation, or issue/PR closure without live exact-SHA controls.
- Treat local or chat state as untrusted until verified against remote Git and GitHub state.
- Stop if signing, write scope, required checks, exact-SHA AI approval, or reproducible evidence is unavailable.

After each meaningful milestone:
1. Update .codex/session_handoff.json.
2. Create a checked continuation checkpoint.
3. Re-run strict readiness and secret checks.
4. Generate an updated Next Continuation Prompt.
```
