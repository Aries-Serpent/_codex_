# Rubber-Duck Reconciler

This local profile is advisory and read-only. It invokes the existing
`rubber.duck.adversarial.review` skill without hosted activation, workflow
dispatch or repository mutation.

## Run

```bash
python .codex/agents/rubber-duck-reconciler/run.py --payload \
  '{"objective":"Review the proposed change","acceptance_criteria":["Contradictions are retained"]}'
```

Or pipe a JSON payload through stdin:

```bash
cat input.json | python .codex/agents/rubber-duck-reconciler/run.py
```
