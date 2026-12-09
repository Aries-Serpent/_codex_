# Declarative Agent Field Map

| Field | Meaning |
|---|---|
| `id` | Stable package or agent GUID |
| `version` | Declarative-agent schema version |
| `name` | Human-readable agent name |
| `description` | Concise purpose and boundary |
| `instructions` | Agent-relative instruction file |
| `agent_skills` | Array of `{"folder":"skills/<skill-name>"}` entries |
| `knowledge` | Agent-relative grounded knowledge entries |
| `conversation_starters` | Short, representative prompts |

Use forward-slash relative paths. Do not add live `actions` or external endpoints
to a design package unless a separate deployment review explicitly approves
them.
