# Iterative Azimuthal Reasoning Protocol

## 1. Candidate and context binding

Bind the exact candidate, source set, review context, policy cutoff, scope,
materiality, tools, resource budget, and disclosure boundary. Candidate or
context drift requires a new review rather than silent reuse.

## 2. Parallel hypothesis spaces

For each hypothesis, retain:

| Field | Requirement |
|---|---|
| ID | Stable within the review |
| Statement | Plain-language claim |
| Reasoning chain | Ordered sequential steps |
| Evidence | Supporting and contradictory references |
| Confidence | Separate observation and inference confidence |
| Falsification | Exact condition that would change the conclusion |

Use at least four hypothesis spaces: mainline, strongest alternative,
missing-evidence, and strongest falsifying explanation.

## 3. Azimuthal bearings

Treat the following as read-only perspectives:

- Policy
- Security
- Architecture
- Adversarial
- Verification
- Operations
- Portability
- History
- Cross-cutting dissent

Each bearing returns source-grounded observations and explicit uncertainties.
Names or rotating runs do not establish independence.

## 4. Externalized reasoning step

```text
Premise:
Inference:
Evidence:
Assumption:
Dependency:
Alternative:
Contradictory observation:
Observation confidence:
Inference confidence:
Falsification test:
Clearance condition:
```

No step may silently convert a missing premise into a fact.

## 5. Evidence matrix

For every hypothesis and evidence item, classify:

- Supports
- Contradicts
- Neutral/nondiscriminating
- Absent or unavailable

The absence of expected evidence is evidence about incompleteness; it is not
proof of the absence of the phenomenon.

## 6. Adversarial pass

Search for:

- The strongest alternative explanation.
- A negative or boundary condition.
- A regression or repeated failure.
- A holdout or previously unseen case.
- A source, timing, scope, or dependency change that invalidates the claim.
- A simpler explanation with fewer assumptions.

## 7. Iterative reconciliation

Each cycle must add at least one of:

- A new discriminating observation.
- A resolved assumption.
- A reduced dependency.
- An explicit dissent disposition.
- A new blocking or clearance condition.

Repeat only when the remaining uncertainty can be reduced within scope.
Cycle or budget exhaustion is a stop, not a pass.
