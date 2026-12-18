---
name: pr-format
description: "Detailed guidance for testsuite contributors: load when the core contributing skill routes you here."
metadata:
  type: reference
  audience: agents
  maturity: stable
---

# PR description format

## Purpose

A pull request description should let a reviewer understand the user-facing
problem, the change, and the evidence without searching the conversation. This
repository has no `.github/PULL_REQUEST_TEMPLATE.md`; use the relevant sections
below as an outline.

## Suggested outline

```markdown
## Problem
Describe the behavior that needs to change and the evidence for it.

## Changes
Summarize what changed and why it addresses the problem.

## Validation
List each check and its result. Say when a check could not run and why.

## Test plan
List the focused scenario or workflow that will exercise the change.

## Related work
Link the issue and any upstream change that explains the expected behavior.
```

Keep details specific enough to review: name the affected scenario or workflow,
link the relevant run, and distinguish a failed check from one that could not
run in the current environment. For issue closure and validation on another
image, follow the rules in [`AGENTS.md`](../../../../../AGENTS.md).
