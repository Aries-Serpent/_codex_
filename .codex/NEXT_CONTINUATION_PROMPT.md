## Next Continuation Prompt

```text
Continue Aries-Serpent/_codex_ from No active issue and PR #5910.

Objective:
Continue PR 5910 0D_base_/main promotion as one MAI-constrained Copilot Cloud Agent session

Verified handoff state:
- Branch: 0D_base_
- HEAD: 509525b3bb1dfa22dfddb7ef6442761924d91cd0
- origin/main: 4fe7fd21c316f27a20ddb08114e9eb7379cf2059
- origin/0D_base_: 509525b3bb1dfa22dfddb7ef6442761924d91cd0
- Checkpoint: cp_20261206_24f2a5fc
- Bundle: none

Completed:
- [x] PR 5909 merged and 0D_base_/main aligned; Node/npm, MCP, keepalive, CLI API, and Cognitive App restarted; session reindexed
- [x] Fast-forwarded 0D_base_ to manifest-refresh commit 1bce3af4c2; verified Node/npm/MCP/CLI/Cognitive App/keepalive; reindexed and created relaunch checkpoint
- [x] Published continuation handoff, prompt, metrics, and preservation bundle to live 0D_base_
- [x] Opened PR 5910 and posted exactly one MAI Code 2/MAI Code 2 Flash @copilot trigger; verified live head c6f7d01eddf26e9b16cbc2ec6aea8bb5ac8d4a56 and initial gate
- [x] Verified 41/42 initial required checks passing, one Cognitive Pre-flight failure, no unresolved review threads, mergeable branch, and no exact-SHA AI approval yet
- [x] Opened PR 5910 and posted exactly one MAI Code 2/MAI Code 2 Flash @copilot trigger; verified live 0D/main refs and the active PR head

Pending:
- [ ] Preserve audit_run_manifest.json and closeout/audit dirty state
- [ ] Leave GitHub write routes at approved protected controls
- [ ] Observe one Copilot Cloud Agent session on PR 5910 using MAI Code 2 or MAI Code 2 Flash only
- [ ] Resolve Cognitive Pre-flight and remaining exact-SHA checks/review without bypassing protected controls
- [ ] Wait for the one Copilot Cloud Agent session; resolve exact-SHA CI/review; preserve audit manifest and protected controls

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
