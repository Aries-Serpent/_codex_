# GitHub PR Adversarial Reviewer

This local profile is read-only. It wraps
`rubber.duck.adversarial.review` and does not submit a formal review or mutate
a pull request.

## Replay fixture

```bash
python scripts/ci/github_pr_adversarial_review.py \
  --fixture .codex/agents/github-pr-adversarial-reviewer/fixtures/pr5917_reference.json
```

## Live read-only collection

```bash
python scripts/ci/github_pr_adversarial_review.py \
  --repo Aries-Serpent/_codex_ \
  --pr 5917 \
  --sha 4d5a1996912aea407cf448aca88084c39cb7e95e
```

The live command requires read authentication and emits bounded PR context plus
an adversarial review. Analysis does not mutate PR state.

To publish one COMMENT-only review after exact-SHA rebind and runtime
confirmation, use:

```bash
python scripts/ci/github_pr_adversarial_review.py \
  --repo Aries-Serpent/_codex_ \
  --pr 5917 \
  --sha 4d5a1996912aea407cf448aca88084c39cb7e95e \
  --publish-comment \
  --confirm-mai-code-2-flash \
  --json
```

Publication requires the live actor to be `mbaetiong`, performs a second live
head rebind immediately before submission, and posts exactly one create-review
request with `event: "COMMENT"`. It never approves or requests changes.

For machine-readable and Markdown artifact output, use the allowlisted CLI
interfaces:

```bash
python scripts/ci/github_pr_adversarial_review.py \
  --fixture .codex/agents/github-pr-adversarial-reviewer/fixtures/pr5917_reference.json \
  --json

python scripts/ci/github_pr_adversarial_review.py \
  --fixture .codex/agents/github-pr-adversarial-reviewer/fixtures/pr5917_reference.json \
  --output /tmp/pr-review.md
```

JSON stdout contains only status, convergence, repository/PR/SHAs, and fixed
publication flags; raw PR payloads, reconciler internals, and exception text
are excluded. Markdown output is cumulatively redacted for credentials, PII,
and unknown external URLs.

## Structured payload

```bash
python .codex/agents/github-pr-adversarial-reviewer/run.py \
  --payload-file payload.json
```

Or pipe JSON through stdin:

```bash
cat payload.json | python .codex/agents/github-pr-adversarial-reviewer/run.py
```

The runner accepts `--json` for the allowlisted summary and `--output <path>`
for the redacted Markdown review artifact.
