## Next Continuation Prompt

```text
Continue Aries-Serpent/_codex_ from No active issue and PR #5935.

Objective:
Align 0D_base_ with main and complete PR 5935 exact-SHA closeout.

Verified handoff state:
- Branch: copilot/align-0d-base-with-main-20261218
- HEAD: 1b8f8b115d57d29ad976e92d32717dd1bff4dcc6
- origin/main: 9f1a06ab4864f9bdad4467f8f1144a5e3bd1a71e
- origin/0D_base_: 7ac4350905be08daacc36943297311f2e7e0f20d
- Checkpoint: cp_20261218_5b938252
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
- [ ] Prepare a minimal Agent Token Delegation session-release fix for actions_variables=read, but do not patch setup workflows or dispatch runs without explicit authorization
- [ ] Stop keepalive only after the exact clean-session-closeout phrase is provided
- [ ] Resolve the remaining PR 5935 review threads and rerun exact-SHA CI gate
- [ ] Push the alignment branch and merge PR 5935 into 0D_base_
- [ ] Open 0D_base_ to main promotion PR and merge through live controls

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
