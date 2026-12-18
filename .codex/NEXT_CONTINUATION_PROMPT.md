## Next Continuation Prompt

```text
Continue Aries-Serpent/_codex_ from No active issue and PR #5933.

Objective:
Complete final PR 5933 MCP, handoff, and merge readiness closeout

Verified handoff state:
- Branch: copilot/codespace-closeout-20261216
- HEAD: af706109ef485c60ea900f8a5b6b99119ce941c3
- origin/main: eda73e3c0c71af80b9dfe33953484c50d9f0fa41
- origin/0D_base_: 7ac4350905be08daacc36943297311f2e7e0f20d
- Checkpoint: cp_20261218_68a2556c
- Bundle: none

Completed:
- [x] Live GitHub auth, branch, open-PR, and review preflight complete
- [x] Preservation branch reconciled with live main and implementation pushed
- [x] Runtime and in-repo continuity checkpoints created
- [x] Chronicle session index reindexed
- [x] PDA and closeout record integrity validated
- [x] Sandbox closeout bundle verified by the repository helper
- [x] Signed implementation commit 32dd403fae pushed and PR 5933 opened
- [x] GitHub MCP 50-tool probe, CLI API 8765, Vite 5173, Node/npx, Chromium, uvx, and keepalive verified
- [x] Focused MCP, runtime, installer, auth, and token resolver tests passed
- [x] Sanitized continuity patch replay for external MCP discovery
- [x] Corrected PDA branch/SHA records and regenerated startup/handoff state
- [x] Sanitized continuity patch replay and startup/handoff state for PR 5933

Pending:
- [ ] Merge PR 5933 only after exact-SHA checks, AI review, branch protection, and unresolved-thread evidence pass
- [ ] Reconcile the pre-existing dirty local main worktree without reset, stash, clean, rebase, or discard
- [ ] Remove only reconciled/generated local artifacts after commit and stop keepalive only after the final remote handoff commit
- [ ] Stop the Codespace only after the user states the specified clean-session-closeout phrase
- [ ] Rerun exact-SHA CI and Copilot review after final corrective commit
- [ ] Merge PR 5933 only after all required checks and review evidence are terminal
- [ ] Rerun exact-SHA checks and Copilot review after final corrective commit
- [ ] Merge PR 5933 only after exact-SHA CI and AI review evidence are terminal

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
