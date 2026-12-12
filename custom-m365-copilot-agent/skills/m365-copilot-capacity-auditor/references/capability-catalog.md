# Microsoft 365 Copilot Capability Catalog

The auditor should classify capability evidence against the following official
or tenant-controlled families.

## Capability families

| Capability | Typical evidence | Main tenant controls |
|---|---|---|
| Licensing and readiness | license export, readiness report | assignment, update channel, app usage |
| Agent Builder | tenant settings, screenshots, export | admin availability, user assignment, web policy |
| Declarative agent v1.9 | manifest, schema, app package | model mode, skills, capabilities, source grounding |
| Agent Store/Registry | lifecycle export, admin registry | request, publish, assign, block, remove, restore |
| Standalone skills | ZIP, frontmatter, attachment report | upload route, size, count, depth |
| Code Interpreter | capability setting, usage evidence | license, tenant enablement, sandbox availability |
| GraphicArt | capability setting, usage evidence | tenant route, model availability |
| Web search | policy export, Knowledge setting | web search tenant policy |
| Work IQ | enablement export, billing, service principal | usage-based billing, consent, permissions |
| Knowledge sources | SharePoint, OneDrive, Teams, Outlook, Meetings, connector reports | source scope, source permission, connector setup |
| Copilot connectors | deployment report, consent, permissions | AI administrator, service account, admin consent |
| Cowork | spending policy, assignment, model template | usage-based billing, security group, service limit |
| Researcher/Computer Use | admin control, assignment, allowed website list | user/group assignment, Work access, browser policy |
| Model mode | manifest or tenant model template | Auto, Quick response, Think deeper, optional templates |
| GPT model availability | official model catalog, tenant template, rollout evidence | eligibility, region, tenant, rollout |
| App Builder/workflows | admin capability/flow export | environment, connection, deployment |
| Teams deployment | Teams sideload/admin deployment export | tenant policy, app package approval |
| Purview DLP/sensitivity | DLP export, label evidence | sensitive information, label, web-search behavior |
| Information Barriers | policy export | cross-group access and agent grounding |

## Source register

This register records official-source alignment only. It does not prove target
tenant licensing, policy, assignment, billing, consent, or availability.

| URL | Accessed | Old claim | Corrected claim | Confidence | Tenant follow-up |
|---|---|---|---|---|---|
| https://learn.microsoft.com/en-us/microsoft-365/admin/activity-reports/microsoft-365-copilot-readiness | 2026-12-09 | Readiness means assigned entitlement. | Readiness, assigned licenses, and available licenses are separate columns. | High | Export assigned and available-license counts for scope. |
| https://learn.microsoft.com/en-us/microsoft-agent-365/admin/manage-copilot-agents-integrated-apps | 2026-12-09 | Publish and assignment are one action. | Agent management separates publish, assignment, block, removal, and lifecycle. | High | Capture registry and assignment state. |
| https://learn.microsoft.com/en-us/microsoft-agent-365/admin/agent-actions | 2026-12-09 | Delete is immediate and final. | Soft-delete has a 30-day window; restore or permanent-delete are distinct actions. | High | Capture deleted, restore, and audit state. |
| https://learn.microsoft.com/en-us/microsoft-365-copilot/extensibility/agent-builder; https://learn.microsoft.com/en-us/microsoft-365-copilot/extensibility/overview-declarative-agent | 2026-12-09 | Agent Builder is always globally available and usable in Teams group/1:1 chat. | Availability is host and tenant/rollout-dependent, with web-policy precedence; current declarative-agent guidance excludes Agent Builder agents from Teams group and 1:1 chats. | Medium | Verify user/group, region, client, web policy, cloud, and Teams chat route. |
| https://learn.microsoft.com/en-us/microsoft-365-copilot/extensibility/declarative-agent-skills | 2026-12-09 | Personal, Agent Builder, Cowork, and standalone skills share limits. | Routes and limits are separate; Agent Builder supports eight skills and 50 MB ZIP packages. | High | Record the actual package route and limits. |
| https://learn.microsoft.com/en-us/microsoft-365-copilot/extensibility/agent-builder-add-skills | 2026-12-09 | Any skill count/file shape is allowed. | One complete ZIP is 50 MB; 25 MB per file, 350 files, and three levels apply across the agent. | High | Test host attachment and file count. |
| https://learn.microsoft.com/en-us/microsoft-365-copilot/extensibility/declarative-agent-manifest-1.9 | 2026-12-09 | Manifest model is fixed. | v1.9 supports behavior overrides, capability UI removal, and host-resolved model modes. | High | Verify manifest behavior and target-host support. |
| https://learn.microsoft.com/en-us/microsoft-365-copilot/extensibility/declarative-agent-best-practices | 2026-12-09 | Source grounding is implicit. | Behavior overrides can discourage model knowledge and control capability use. | High | Review manifest behavior overrides and tenant policy. |
| https://learn.microsoft.com/en-us/microsoft-365-copilot/extensibility/code-interpreter | 2026-12-09 | The package assumes network and package installation. | Code Interpreter is host-managed and sandboxed; arbitrary network/package assumptions require tenant evidence. | Medium | Verify tenant enablement, sandbox, file types, and network policy. |
| https://learn.microsoft.com/en-us/microsoft-365-copilot/extensibility/work-iq/ | 2026-12-09 | Work IQ is available by package presence. | Work IQ is host/user/tenant-controlled and remains dependent on setup, billing, and permissions. | Medium | Verify setup, consent, scope, and billing. |
| https://learn.microsoft.com/en-us/microsoft-365-copilot/extensibility/work-iq/enable-work-iq | 2026-12-09 | A service principal is optional. | Work IQ setup requires billing-plan configuration and service-principal provisioning/consent. | High | Verify Azure/billing plan, global-admin setup, and service principal. |
| https://learn.microsoft.com/en-us/copilot/cowork/cowork-admin-governance | 2026-12-09 | Billing budget determines Cowork access. | A Cowork-selecting spending policy grants access; a low limit does not remove access. | High | Export every policy scope and selected Cowork service. |
| https://learn.microsoft.com/en-us/copilot/cowork/copilot/cowork/cowork-customize; https://learn.microsoft.com/en-us/copilot/cowork/cowork-customize | 2026-12-09 | Cowork skills follow Agent Builder ZIP limits. | Cowork uses 50 custom skills and distinct prompt/archive limits. | High | Record Cowork route, archive size, prompt size, and file count. |
| https://learn.microsoft.com/en-us/microsoft-agent-365/admin/manage-plugins-skills-mcp-servers | 2026-12-09 | Uploaded plugins work immediately. | Registry upload, scope, approval, consent, and shared MCP controls are separate lifecycle stages. | High | Capture registry status, scope, and consent. |
| https://learn.microsoft.com/en-us/microsoft-365/copilot/connectors/deployment-overview | 2026-12-09 | A source URL proves grounding. | Connector deployment requires AI-admin/service-account authority, admin consent, index state, and source permissions. | High | Verify deployment, consent, index, and signed-in-user permission. |
| https://learn.microsoft.com/en-us/purview/dlp-microsoft365-copilot-location-learn-about | 2026-12-09 | Sensitivity labels alone prove safe grounding. | DLP/SITs, sensitivity labels, citation behavior, and Information Barriers require separate evidence. | High | Export DLP, label, exception, and IB controls. |
| https://learn.microsoft.com/en-us/copilot/manage/researcher-agent-computer-use | 2026-12-09 | Researcher/Computer Use is always available. | User/group, Work access, and allowed/blocked website controls are tenant-dependent. | Medium | Export admin access and website/Work controls. |
| https://learn.microsoft.com/en-us/plugins/build-copilot-chat-skills | 2026-12-09 | Personal Chat skills use Agent Builder attachment limits. | Personal/Chat standalone skills use a separate upload route and should not inherit Agent Builder package limits. | High | Verify user route, tenant permission, and host mechanism. |
| https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/whats-new | 2026-12-09 | Skills, manifest v1.9, and host sharing changes are stable across all tenants. | Standalone Chat skills are generally available, manifest v1.9 has top-level `agent_skills`, and tenant/host rollout still controls availability. | Medium | Recheck target tenant host, Agent Builder, GCCH, and rollout. |
| https://learn.microsoft.com/en-us/microsoft-365-copilot/extensibility/copilot-studio-experience | 2026-12-09 | Agent Builder and Copilot Studio are interchangeable host routes. | Agent Builder is guided declarative authoring; Copilot Studio is the route for workflows, integrations, broader publishing, and application lifecycle needs. | High | Capture the target authoring and deployment route. |
| https://learn.microsoft.com/en-us/copilot/cowork/cowork-models | 2026-12-09 | A model name is a package-level fixed capability. | Cowork model availability is tenant-controlled and Auto selects from enabled models. | Medium | Confirm model route and tenant-enabled model list. |
| https://learn.microsoft.com/en-us/microsoft-copilot-studio/prompt-model-availability | 2026-12-09 | A public model catalog proves tenant availability. | Model availability and retirement vary by region and environment; never pin public model names in the package. | Medium | Record tenant region, environment, and rollout evidence. |
