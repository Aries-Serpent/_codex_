## Next Continuation Prompt

```text
Continue Aries-Serpent/_codex_ from active promotion PR #5936.

Objective:
Complete PR 5936 live-head review, exact-SHA checks, and promotion from 0D_base_ to main.

Verified handoff state:
- Branch: 0D_base_
- HEAD: fa8b8542d149a63b5e037157c37616d02d94d896
- origin/main: 9f1a06ab4864f9bdad4467f8f1144a5e3bd1a71e
- origin/0D_base_: fa8b8542d149a63b5e037157c37616d02d94d896
- Active PR: 5936
- Promotion PR: 5936
- Checkpoint: none (temporary worktree paths are not durable)
- Bundle: none

Completed:
- [x] PR 5933 merged by squash at 43eee7ff8157ed2f23d7514556a1d2e5d99815f0
- [x] Original dirty main worktree reconciled without reset, stash, clean, rebase, or discard
- [x] External dirty-work patch, archive, and status snapshots preserved and SHA-256 verified
- [x] Local main fast-forwarded to live origin/main
- [x] No stale replay-only source implementation delta remains
- [x] Canonical MCP credential, remoteEnv, discovery, and runtime configuration retained
- [x] Keepalive remains active at PID 6236
- [x] Created signed reconciliation closeout commit 5bd0b21ec0b2dc9b7f6a6c65ccaf4c1e9c36d2d8
- [x] Restored local Node/npx and native Chromium
- [x] Restored keepalive and verified GitHub MCP
- [x] Fixed PR 5935 heredoc credential and MCP structural review findings
- [x] Corrected nested snapshot patch hashes

Pending:
- [ ] Resolve PR 5936 live review threads and exact-SHA gate
- [ ] Merge PR 5936 from 0D_base_ into main after exact-SHA AI approval and required checks
- [ ] Stop keepalive only after the exact clean-session-closeout phrase is provided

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
