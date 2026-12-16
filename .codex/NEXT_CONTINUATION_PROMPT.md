## Next Continuation Prompt

```text
Continue Aries-Serpent/_codex_ from PR #5930 closeout.

Objective:
Publish and verify the resumable Codespace closeout preservation branch.

Verified handoff state:
- Branch: copilot/codespace-closeout-20261216
- Base: eda73e3c0c71af80b9dfe33953484c50d9f0fa41
- origin/main: eda73e3c0c71af80b9dfe33953484c50d9f0fa41
- origin/0D_base_: eda73e3c0c71af80b9dfe33953484c50d9f0fa41
- Checkpoint: cp_20261216_6bec278d
- Bundle: .codex/sandbox-bundles/codespace-session/codespace-closeout-20261216-20261216T071149Z.bundle.tar.gz
- Bundle SHA256: af30959df0f5600693b8ffaea913f784a3d102d8cffe8a9063365acb646762df

Completed:
- [x] Live GitHub auth, branch, open-PR, and review preflight complete
- [x] Preservation branch reconciled with live main
- [x] Runtime and in-repo continuity checkpoints created
- [x] Chronicle session index reindexed
- [x] PDA and closeout record integrity validated
- [x] Sandbox closeout bundle verified by the repository helper

Pending:
- [ ] Run the final pre-conclusion and pre-push guards
- [ ] Commit and push copilot/codespace-closeout-20261216
- [ ] Verify the remote branch, checkpoint, and bundle SHA
- [ ] Preserve the pre-existing dirty local main worktree until it can be reconciled safely
- [ ] Stop keepalive only after remote verification

First checks:
1. Read .codex/session_handoff.json and this prompt.
2. Fetch origin and verify the preservation branch and live refs.
3. Run secrets/PDA, focused tests, git diff, and wrap-up guards.
4. Commit and push with live CODEX_MASTER_KEY write credentials.

Rules:
- Do not reset, stash, clean, rebase, or force-push the pre-existing dirty main worktree.
- Do not push directly to 0D_base_ or main.
- Stop if signing, write scope, or branch protections cannot be verified.
- Stop keepalive only after the remote branch and checkpoint evidence are confirmed.
````
