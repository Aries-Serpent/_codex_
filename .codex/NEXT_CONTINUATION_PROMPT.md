## Next Continuation Prompt

```text
Continue Aries-Serpent/_codex_ from PR #6007.

Objective:
Resume PR 6007 continuation after Codespace restart

Verified handoff state:
- Branch: copilot/clean-continuation-top10-20261228
- HEAD: d5d605c397dccc61517cf0f144b6eef81f494d1d
- origin/main: e83323a60c1ac2644a8f362ef39cb5fbb74b4f2e
- origin/0D_base_: e83323a60c1ac2644a8f362ef39cb5fbb74b4f2e
- Checkpoint: cp_20261230_55f62ff6
- Bundle: none
- Keepalive: inactive; approximately 5171 seconds remained in the prior window
- Live checks: 73 passing, 0 pending, 0 failed
- Unresolved review threads: 3

Completed:
- [x] Captured PR head d5d605c397dccc61517cf0f144b6eef81f494d1d
- [x] Captured branch copilot/clean-continuation-top10-20261228
- [x] Captured 73 passing checks and 3 unresolved threads
- [x] Created verified runtime checkpoint cp_20261230_b80748fe
- [x] Verified checkpoint resume and exact branch/SHA state
- [x] Preserved current untracked worktree artifacts

Pending:
- [ ] Rebind live GitHub state and refresh credentials
- [ ] Start 12-hour Keepalive with 43200-second max duration and marker TTL
- [ ] Fix the live review threads in unified-state context, coverage gates, and diff parsing
- [ ] Run formatting, focused suites, broad suites, security, workflow, and pre-commit validation
- [ ] Commit and push through canonical closeout gates
- [ ] Resolve threads, request fresh Copilot review, and publish exact-SHA APPROVED review
- [ ] Merge PR 6007 into 0D_base_
- [ ] Create or reuse the promotion PR and merge it into main
- [ ] Verify SHA ancestry, clean worktree, canonical evidence, and final Keepalive state

First checks:
1. Fetch origin and verify live branch, PR, SHA, review, and check state.
2. Read .codex/session_handoff.json and .codex/NEXT_CONTINUATION_PROMPT.md.
3. Preserve dirty/untracked work; do not reset, stash, clean, rebase, or force-push.
4. Rebind credentials and verify exact-SHA write scope before mutation.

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
