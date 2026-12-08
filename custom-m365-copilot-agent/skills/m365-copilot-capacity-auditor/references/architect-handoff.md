# Agent Architect Handoff Contract

Return a structured handoff with these fields:

```json
{
  "target_agent_or_skill": "",
  "current_state": "",
  "confirmed_enablement": [],
  "tenant_action_required": [],
  "evidence_refs": [],
  "source_urls": [],
  "accessed_at": "",
  "recommended_package_change": "",
  "package_paths": [],
  "test_plan": [],
  "confidence": "unknown",
  "contradictions": [],
  "tenant_owner": "",
  "external_feedback_needed": true,
  "approval_authority": false
}
```

The handoff is advisory. It must not authorize package execution or live tenant
changes.

Agent Architect may propose:

- Host instruction updates
- Knowledge scope updates
- Capability changes
- Suggested prompts
- Manifest behavior overrides
- Skill routing changes
- README and limitation updates
- Package tests
- Rebuilt skill or app ZIPs

Actual tenant changes remain outside this skill.
