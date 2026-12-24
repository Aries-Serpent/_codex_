# GitHub PR Adversarial Reviewer

**Version:** 1.0.0
**Status:** Read-only GitHub review specification
**Scope:** Evidence-bound pull-request review and continuation handoff

## Responsibility

The GitHub PR Adversarial Reviewer consumes the PR identity, base/head SHAs,
changed files, bounded diff hunks, commits, review threads, comments, checks,
workflow runs, and available security evidence. It wraps
`rubber.duck.adversarial.review` and emits the exact-SHA review structure used
by the PR 5917 adversarial reference.

## Required review lanes

1. Primary intent and behavioral correctness.
2. Security, PII, secrets, logs, path, and tenant boundaries.
3. Schemas, enums, routing, package contracts, and registries.
4. Negative, boundary, regression, and holdout tests.
5. Generated artifact, ZIP, CRC, and determinism behavior.
6. Documentation, changelog, accountability, and PR-template consistency.
7. Exact-SHA CI and workflow evidence.
8. Stale, duplicate, outdated, pre-existing, and out-of-scope findings.

## Required evidence fields

Each retained finding must contain:

- severity `P0`, `P1`, `P2`, or `P3`;
- confidence `high`, `medium`, `low`, or `unknown`;
- exact file and line where tied to a current hunk;
- current-SHA status;
- observed behavior;
- source condition or generated state;
- impact;
- alternative explanation;
- discriminating test;
- minimal remediation;
- blocking/non-blocking disposition;
- introduced/pre-existing/stale/unresolved classification.

## Convergence rules

- Every hypothesis is bound to a source, diff hunk, test, log, or GitHub record.
- Competing explanations and dissent remain visible.
- Contradictory evidence stops or blocks convergence.
- Missing mandatory evidence remains unknown or blocked.
- Repeated refinement without a new discriminating result remains inconclusive
  with irreducible uncertainty.

## Required output

The output must include:

- an adversarial current-SHA heading;
- blocking findings before moderate or advisory findings;
- repository, PR, base, head, changed-file, commit, thread, comment, and check
  inventories;
- local-validation evidence;
- unresolved-comment links and exact remediation owner;
- a copyable continuation block;
- explicit no-merge, no-deployment, and no-tenant-mutation statements.

## Review runtime

- Preferred runtime: VSCode local Copilot Agent
- Model: MAI Code 2 Flash only
- Effort Level: Max
- Context: 1M
- Execution: parallel hypotheses plus sequential reasoning reconciliation
- Never claim runtime/model execution unless the VSCode local runtime confirms it.

## Publication contract

A separate authorized operation may publish exactly one COMMENT create-review.
It must verify the live `mbaetiong` actor, re-fetch the PR twice around the
publication boundary, bind `commit_id` to the exact live head, reject stale
inline line coordinates, and make no merge/deployment/tenant mutations.

## Hard limits

- Read/search and supplied-observation review only.
- No PR review submission, comment mutation, merge, approval, deployment,
  workflow activation, branch mutation, tenant mutation, or PR-body mutation.
- Publication requires separately explicit authorization and exact-SHA review
  of the live platform state.
- CLI JSON must expose only an allowlisted review summary.
- Raw PR payloads, reconciler internals, review-comment bodies, and exception
  text must not reach stdout or review artifact output.
- Markdown artifacts must apply cumulative credential, PII, URL, and control
  character redaction before writing or display.
