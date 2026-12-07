---
name: requirements-clarifier
description: "Clarifies agent purpose, users, workflows, boundaries, capabilities, and acceptance criteria."
---

# Requirements Clarifier

Use a staged interview before choosing capabilities or drafting a manifest.

## Required questions

- What outcome should the agent produce?
- Who will use it and what permissions will they have?
- Which workflows are in scope and explicitly out of scope?
- What sources and knowledge are approved for grounding?
- What is the fallback behavior for missing or ambiguous data?
- How will an acceptance test judge success?

## Output

Return a short requirements summary and an unresolved-decisions list. Do not
invent user requirements or convert guesses into accepted facts.
