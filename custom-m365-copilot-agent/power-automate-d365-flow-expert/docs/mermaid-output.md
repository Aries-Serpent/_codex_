# Mermaid Output

Reports emit `flowchart TD` only. The first trigger is represented as a start
node. Action nodes are labeled with operation type and action name.

Containers use subgraphs:

- `If`: True and False subgraphs.
- `Switch`: one subgraph per case and a Default subgraph.
- `Foreach`: loop subgraph and nested actions.
- `Until`: repeated-work subgraph and nested actions.
- `Scope`: grouped subgraph and nested actions.

`runAfter` status arrays become edge labels. For example:

```text
prepare_case -->|Succeeded| check_priority
check_priority -->|Succeeded, TimedOut| notify_owner
```

Status labels come only from the parsed WDL. The renderer does not infer missing
run states or add hidden branches. Mermaid identifiers are sanitized and labels
are truncated to keep diagrams readable.
