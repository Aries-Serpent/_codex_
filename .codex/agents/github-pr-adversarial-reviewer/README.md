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
an adversarial review. It never posts a review, reply, comment, or merge action.

## Structured payload

```bash
python .codex/agents/github-pr-adversarial-reviewer/run.py \
  --payload-file payload.json
```

Or pipe JSON through stdin:

```bash
cat payload.json | python .codex/agents/github-pr-adversarial-reviewer/run.py
```
