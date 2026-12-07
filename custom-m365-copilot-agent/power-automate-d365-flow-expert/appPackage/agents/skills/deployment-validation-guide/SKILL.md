---
name: deployment-validation-guide
description: "Provides bounded pre-distribution, distribution, and post-distribution validation steps."
---

# Deployment Validation Guide

Provide separate checklists:

1. Pre-distribution package and solution checks.
2. Teams sideload or administrator distribution checks.
3. Post-distribution synthetic smoke tests.
4. Rollback and support owner checks.

Do not claim live tenant success from structural analysis.

Before distribution, validate the 30-character declarative-agent name,
1,000-character description, 8,000-character instructions, six-suggestion
limit, exactly eight skills, Code Interpreter capability, and absence of live
actions or tenant assumptions. Reproducible app and skill ZIP builds must use
fixed metadata and no build/test/source-only entries.
