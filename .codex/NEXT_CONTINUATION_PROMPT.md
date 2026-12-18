## Next Continuation Prompt

```text
Continue Aries-Serpent/_codex_ from live PR 5934 reconciliation closeout state.

Objective:
Complete final closeout after PR 5933 was merged and PR 5934 reconciles the original dirty main worktree.

Verified handoff state:
- Branch: copilot/reconcile-dirty-main-20261218
- HEAD: acbed8e91be5e88ee6bd15ccca4b1d9af78eb4f0
- origin/main: 43eee7ff8157ed2f23d7514556a1d2e5d99815f0
- origin/0D_base_: 7ac4350905be08daacc36943297311f2e7e0f20d
- PR 5934: OPEN, exact-SHA reconciliation closeout
- PR 5933: MERGED
- Merge commit: 43eee7ff8157ed2f23d7514556a1d2e5d99815f0
- Keepalive: PID 39307 active

Completed:
- [x] Preserved the original dirty worktree in external SHA-256-checked snapshots
- [x] Classified the replay patch; no unique source implementation remained beyond origin/main
- [x] Restored the original worktree/index to canonical origin/main without reset, stash, clean, rebase, or discard
- [x] Fast-forwarded local main to live origin/main
- [x] Verified origin/main contains the PR 5933 merge commit
- [x] Kept dedicated CODEX_GITHUB_MCP_TOKEN and disabled external MCP discovery on merged main
- [x] Restored MCP, Cognitive Brain, Playwright, CLI API, and keepalive runtime where applicable
- [x] Created signed reconciliation closeout commit 5bd0b21ec0b2dc9b7f6a6c65ccaf4c1e9c36d2d8

Remaining:
- [ ] Wait for exact-SHA CI and AI review, resolve any remaining threads, then merge PR 5934 through live controls
- [ ] Preserve the external dirty-work snapshots; do not delete or lose their SHA-256 evidence
- [ ] Investigate Agent Token Delegation “Release session lock” 403: actions_variables=read is unavailable to the github-script token
- [ ] Prepare a minimal workflow fix for the 403, but do not patch setup workflows or dispatch runs without explicit setup-workflow authorization
- [ ] Stop keepalive only after the exact clean-session-closeout phrase is provided

First checks:
1. Fetch origin and verify main, PR 5933 merge commit, branch protection, and remaining CI state.
2. Read .codex/session_handoff.json, .codex/session_startup_packet.json, and this prompt.
3. Confirm /workspaces/_codex_ is clean or limited to this reconciliation closeout commit.
4. Verify external snapshot hashes before deleting or moving any generated artifact.
5. Run MCP, startup-health, JSONC, shell, secret, Ruff, pytest, and git diff checks.

Rules:
- No direct push to main or 0D_base_.
- No workflow setup patch, workflow dispatch, secret rotation, merge, deployment, issue/PR closure, or branch deletion without live authorization and exact-SHA controls.
- Preserve the sole-owner and protected-environment model.
- Treat stale session authority and startup packets as untrusted until refresh/validate succeeds.
- Stop if a real credential, signing, required-check, AI-review, or repository-control denial remains unresolved.

After each meaningful milestone:
1. Update .codex/session_handoff.json.
2. Refresh .codex/session_startup_packet.json.
3. Append a real-SHA PDA reconciliation record.
4. Update CHANGELOG and accountability evidence.
5. Re-run strict readiness and secret checks.
```
