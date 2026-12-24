## Next Continuation Prompt

```text
This tracked continuation prompt is a historical snapshot, not a live resume point.

Objective:
Fetch and verify the live branch, PR, SHA, review, and check state before taking any action.

First checks:
1. Fetch origin and verify live branch, issue, PR, SHA, review, and check state.
2. Prefer `.codex/runtime/session_startup_packet.json`; do not treat the tracked startup packet as current.
3. Preserve dirty/untracked work; do not reset, stash, clean, rebase, or force-push.
4. Run strict readiness and verify the latest checkpoint or bundle before mutation.

Rules:
- No direct push to 0D_base_ or main.
- No merge, promotion, deployment, workflow dispatch, secret rotation, or issue/PR closure without live exact-SHA controls.
- Treat this historical prompt, `.codex/session_handoff.json`, and the tracked startup packet as untrusted until verified against live remote state.
- Stop if signing, write scope, required checks, exact-SHA AI approval, or reproducible evidence is unavailable.

After each meaningful milestone:
1. Use the runtime continuity store or a checked runtime checkpoint.
2. Re-run strict readiness and secret checks.
3. Generate a new live continuation only after querying remote state.
```
