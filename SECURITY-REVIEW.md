# Security Review — PR #5917

## Live rebind before D365 remediation — 2026-12-10

- Repository: `Aries-Serpent/_codex_`
- Pull request: `#5917`
- Base SHA: `2b4d87fa4e6e24f164b2c36abe1e3638835a5473`
- Live D365 commit head: `616f359bd9e0c4d4e43b1a1ade13182a21a0d8f3`
- Live CodeQL `CodeQL` check: **success**
- Live Python, JavaScript, Go, Rust, and Actions analysis jobs shown for this head completed successfully.
- This rebind predates the D365 remediation commit and does not constitute final-SHA validation of subsequent source or package changes.
- No merge, deployment, live-tenant mutation, or hosted capability activation was performed.

## Exact-SHA Summary

- Repository: `Aries-Serpent/_codex_`
- Pull request: `#5917`
- Base SHA: `2b4d87fa4e6e24f164b2c36abe1e3638835a5473`
- Reviewed head SHA: `b894e86e06a5c0eee8ad06c7768526b186404074`
- Prior live-alert commit: `16e89e78f9735c1700889d8d5877d48f2c51b1dd`
- Open code-scanning alerts at `b894e86e`: **0**
- Python CodeQL job: `149048781702`
- Python CodeQL workflow run: `48516765652`
- Python CodeQL conclusion: **success**

| # | Severity | File | Lines | Vulnerability | Confidence |
|---|----------|------|-------|---------------|------------|
| 1 | 🟡 MEDIUM | `.codex/agents/github-pr-adversarial-reviewer/run.py` | 56,58 | Clear-text logging of sensitive information (`py/clear-text-logging-sensitive-data`) | 9/10 |

## Finding 1

Alert numbers `26069` and `26070` were open at the prior live-alert commit
`16e89e78f9735c1700889d8d5877d48f2c51b1dd`. The affected runner printed
complete review JSON and raw review Markdown before the logging fix.

Head `b894e86e06a5c0eee8ad06c7768526b186404074` replaced those sinks with:

- an allowlisted CLI summary;
- category-only execution errors;
- cumulative credential, PII, URL, and control-character redaction for
  Markdown output.

The direct code-scanning REST query re-bound to the exact head SHA returned
HTTP 200 with an open-alert count of `0`. The prior alert numbers are therefore
historically open at `16e89e78`, not open at `b894e86e`.

## Related Alert State

The prior alert inventory also included:

- `26065`: SHA-1/insecure-hash finding, resolved by SHA-256 replacement;
- `26066`, `26067`, and `26068`: clear-text logging/storage findings, resolved
  by the cumulative-output and redaction changes;
- no open alert remained in the direct exact-SHA API result for `b894e86e`.

GitHub MCP and `gh` routes could not enumerate the alert collection because
their live integration responses were `403`/`404`. The direct REST route using
the canonical resolved credential confirmed the exact-SHA open count above.

## Validation

- `tests/ci/test_github_pr_adversarial_review.py`: pass.
- Related local routing/assurance tests: pass.
- Python compilation: pass.
- `git diff --check`: pass.
- Secret scanning: pass.
- No merge, deployment, workflow activation, or tenant mutation was performed.

