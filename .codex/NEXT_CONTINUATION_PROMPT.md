## Next Continuation Prompt

```text
Continue Aries-Serpent/_codex_ from live postmerge main closeout.

Objective:
Finish final closeout after PR 5933 and PR 5934, align 0D_base_ with main,
remove no-longer-needed branches, and explicitly resolve or document MCP and
workflow residuals.

Verified handoff state:
- Branch: main
- HEAD: 9f1a06ab4864f9bdad4467f8f1144a5e3bd1a71e
- origin/main: 9f1a06ab4864f9bdad4467f8f1144a5e3bd1a71e
- origin/0D_base_: 7ac4350905be08daacc36943297311f2e7e0f20d
- PR 5933: MERGED
- PR 5934: MERGED
- Worktree: must be verified clean before publishing
- Keepalive: PID 39307 active

Completed:
- [x] Reconciled and fast-forwarded local main to live origin/main
- [x] Preserved the external dirty-work patch, archive, and status snapshots
- [x] PR 5933 and PR 5934 were merged through live exact-SHA controls
- [x] GitHub MCP initializes with 50 tools
- [x] Playwright/npx and Chromium resolve successfully
- [x] CLI API, Cognitive Brain, and keepalive process reports pass
- [x] MCP discovery is opt-in/disabled for external providers
- [x] Azimuthal/adversarial review contract was integrated into the reviewer

Residual work:
- [ ] Refresh .codex/session_handoff.json and this prompt to the final main HEAD
- [ ] Refresh .codex/session_startup_packet.json, PDA, CHANGELOG, and accountability
- [ ] Align 0D_base_ through a normal PR; never direct-push 0D_base_ or main
- [ ] Close/delete only branches proved merged/redundant; preserve 0D_base_, main,
      dependabot branches, active-PR branches, and protected branches
- [ ] Prepare or implement the Agent Token Delegation session-release actions_variables=read fix
- [ ] Explicitly recheck VS Code MCP registrations and reload the window if the UI remains stale
- [ ] Stop keepalive only after the exact clean-session-closeout phrase is provided

Setup-workflow boundary:
- This request does not contain SETUP_WORKFLOW_AUTHORIZATION=true.
- Do not edit agent-auth-delegation.yml, dispatch workflows, rotate secrets,
  deploy, or publish workflow setup changes.
- Preparation may produce a minimal diff, exact test plan, and review evidence.

Mandatory review contract:
Before a generic Copilot PR review, use MAI Code 2 Flash when available,
Effort Level Max, and Context 1M.

Bind exact PR SHA, base SHA, candidate manifest, cutoff, scope, and policies.
Create four hypotheses: mainline, strongest alternative, missing evidence,
and strongest falsifier. Apply policy, security, architecture, adversarial,
verification, operations, portability, history, and dissent bearings.
Externalize premise, inference, evidence, assumption, dependency, alternative,
contradictory observation, confidence, and falsification test. Array findings
as supports, contradicts, neutral, or absent. Reconcile with evidence exhaustion.
Never approve stale SHA, unresolved thread, pending check, or unknown authority.

Validation:
1. Fetch origin and verify refs, open PRs, merge state, checks, and threads.
2. Run branch_cleanup.py --base-branch main read-only.
3. Run MCP/runtime/setup, JSON/JSONL, shell, secret, Ruff, pytest, startup-health,
   and git diff validation.
4. Compare 0D_base_...main and open a PR if alignment is required.
5. Recheck VS Code MCP through the Codex MCP server recheck task.

After each milestone:
1. Update session_handoff.json.
2. Refresh session_startup_packet.json.
3. Append a real-SHA PDA record.
4. Update CHANGELOG and accountability evidence.
5. Re-run strict readiness and secret checks.
```
