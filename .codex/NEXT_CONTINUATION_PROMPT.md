## Next Continuation Prompt

```text
Continue Aries-Serpent/_codex_ from the published Codespace closeout preservation branch.

Objective:
Preserve the existing dirty local main worktree and stop the Codespace only after the final handoff refresh is published.

Verified handoff state:
- Branch: copilot/codespace-closeout-20261216
- Remote tip: 3c88478a53d7249932c4fc07861bd54bf3943480
- origin/main: eda73e3c0c71af80b9dfe33953484c50d9f0fa41
- origin/0D_base_: eda73e3c0c71af80b9dfe33953484c50d9f0fa41
- Checkpoint: cp_20261216_6bec278d
- Bundle: .codex/sandbox-bundles/codespace-session/codespace-closeout-20261216-20261216T071149Z.bundle.tar.gz
- Bundle SHA256: af30959df0f5600693b8ffaea913f784a3d102d8cffe8a9063365acb646762df

Completed:
- [x] Live GitHub auth, branch, open-PR, and review preflight complete
- [x] Preservation branch reconciled with live main
- [x] Signed preservation commits b160a0c980 and 3c88478a53 pushed to origin
- [x] Local and origin preservation tips verified identical
- [x] Runtime and in-repo continuity checkpoints created
- [x] Chronicle session index reindexed
- [x] PDA and closeout record integrity validated
- [x] Sandbox closeout bundle verified by the repository helper
- [x] API and UI health endpoints returned 200

Pending:
- [ ] Preserve the pre-existing dirty local main worktree until it can be reconciled safely
- [ ] Stop keepalive only after this final handoff refresh is pushed

Rules:
- Do not reset, stash, clean, rebase, or force-push the pre-existing dirty main worktree.
- Do not push directly to 0D_base_ or main.
- Stop if signing, write scope, or branch protections cannot be verified.
- Stop keepalive only after the remote handoff commit is confirmed.
```
