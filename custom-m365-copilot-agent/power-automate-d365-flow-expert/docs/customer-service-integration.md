# Dynamics 365 Customer Service Integration

Use the agent for design and review, not as an active tenant integration.

## Dataverse

Prefer bounded Dataverse change triggers and filtered queries. Review table,
column, trigger scope, and record-ownership assumptions. Warn for row-wide
updates or loops that can scale beyond intended transaction limits.

## Teams

Identify logical Teams connection references and target channels or owners.
Do not expose or invent channel IDs, tenant IDs, or display names.

## HTTP

Treat HTTP actions as external integration boundaries. Confirm approved hosts,
authentication mechanisms, retry behavior, and data handling separately. The
synthetic examples use `example.invalid`; they are never live endpoints.

## Solution awareness

Keep Cloud flows, connection references, environment variables, and dependent
Dataverse components inside a coordinated solution lifecycle. Validate target
environment settings and import dependencies before activation.
