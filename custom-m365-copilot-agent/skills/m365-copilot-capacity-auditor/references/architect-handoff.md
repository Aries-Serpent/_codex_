# Agent Architect Handoff Contract

Return a structured handoff with these fields:

```json
{
  "target_agent_or_skill": "",
  "objective": "",
  "current_state": "",
  "tenant_scope": "",
  "user_scope": "",
  "evidence_cutoff": "",
  "confirmed_enablement": [],
  "confirmed_disabled": [],
  "insufficient_evidence": [],
  "missing_evidence": [],
  "tenant_action_required": [],
  "evidence_refs": [],
  "source_urls": [],
  "next_verification_tests": [],
  "accessed_at": "",
  "recommended_package_change": "",
  "package_paths": [],
  "package_actions": [],
  "test_plan": [],
  "confidence": "unknown",
  "contradictions": [],
  "tenant_owner": "",
  "external_feedback_needed": true,
  "approval_authority": false,
  "live_mutation": false,
  "deployment_authorized": false,
  "production_proof": false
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
