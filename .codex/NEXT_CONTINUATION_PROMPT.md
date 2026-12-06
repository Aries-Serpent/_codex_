## Next Continuation Prompt

```text
Continue Aries-Serpent/_codex_ from No active issue and No active PR.

Objective:
Relaunch verified; preserve closeout and audit state

Verified handoff state:
- Branch: 0D_base_
- HEAD: 9b92f05fba086cb7130799902578bbb9a38fea53
- origin/main: 4fe7fd21c316f27a20ddb08114e9eb7379cf2059
- origin/0D_base_: 9b92f05fba086cb7130799902578bbb9a38fea53
- Checkpoint: cp_20261206_069b91b6
- Bundle: none

Completed:
- [x] PR 5909 merged and 0D_base_/main aligned; Node/npm, MCP, keepalive, CLI API, and Cognitive App restarted; session reindexed
- [x] PR 5909 merged and main/0D_base_ aligned; Node/npm/MCP/restart services repaired and verified; session reindexed
- [x] Fast-forwarded 0D_base_ to manifest-refresh commit 1bce3af4c2; verified Node/npm/MCP/CLI/Cognitive App/keepalive; reindexed and created relaunch checkpoint
- [x] Verified live 0D_base_/main sync, no active PR, Node/npm/MCP/CLI/Cognitive App/keepalive relaunch, and checkpoint integrity
- [x] Published continuation handoff, prompt, metrics, and preservation bundle to live 0D_base_
- [x] Bound continuation handoff and prompt to published commit 9b92f05fba

Pending:
- [ ] Preserve audit_run_manifest.json and closeout/audit dirty state
- [ ] Leave GitHub write routes at approved protected controls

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
