## Next Continuation Prompt

```text
Continue Aries-Serpent/_codex_ from the published Codespace closeout preservation branch.

Objective:
Complete MCP/runtime closeout, merge PR #5933, reconcile the dirty local main worktree safely, and publish a clean relaunch handoff.

Verified handoff state:
- Branch: copilot/codespace-closeout-20261216
- Implementation SHA: 32dd403faeae8ca6bcb910689cc70fbc0b965e55
- PR: https://github.com/Aries-Serpent/_codex_/pull/5933
- origin/main: eda73e3c0c71af80b9dfe33953484c50d9f0fa41
- origin/0D_base_: 7ac4350905be08daacc36943297311f2e7e0f20d
- Checkpoint: cp_20261218_bdde5a59
- Bundle: .codex/sandbox-bundles/codespace-session/codespace-closeout-20261216-20261216T071149Z.bundle.tar.gz
- Bundle SHA256: af30959df0f5600693b8ffaea913f784a3d102d8cffe8a9063365acb646762df

Completed:
- [x] Live GitHub auth, push, and PR preflight complete
- [x] Signed implementation commit 32dd403fae pushed to the preservation branch
- [x] GitHub MCP direct probe returned 50 tools
- [x] Cognitive Brain API and UI restored on ports 8765 and 5173
- [x] Playwright/Chromium, Node/npm/npx, uvx, and keepalive verified
- [x] Focused MCP, runtime, installer, auth, and token resolver tests passed
- [x] Fresh checkpoint and Chronicle reindex created
- [x] PR #5933 opened into main without protected-control bypass

Pending:
- [ ] Merge PR #5933 only after exact-SHA checks, AI review, branch protection, and unresolved-thread evidence pass
- [ ] Reconcile the pre-existing dirty local main worktree without reset, stash, clean, rebase, force-push, or discard
- [ ] Remove only reconciled/generated local artifacts after they are committed and verified
- [ ] Stop keepalive only after the final remote handoff commit is confirmed
- [ ] Stop the Codespace only after the exact clean-session-closeout phrase is given

Rules:
- Do not reset, stash, clean, rebase, or force-push the pre-existing dirty main worktree.
- Do not push directly to 0D_base_ or main.
- Stop if signing, live write scope, branch protection, exact-SHA review, or required checks cannot be verified.
- Stop keepalive only after the final remote handoff commit is confirmed.
- Stop the Codespace only after the explicit closeout phrase is received.
```
