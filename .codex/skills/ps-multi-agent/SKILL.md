---
name: ps-multi-agent
description: Proposal skill: simulate a multi-agent workflow (planner/implementer/reviewer/QA) within a single Codex session for this repo. Use only when the user explicitly asks for multi-agent use or a structured cross-checking workflow.
metadata:
  short-description: Simulated multi-role workflow
---

# Simulated Multi-Agent Workflow (Single Session)

Codex CLI runs as a single agent, but you can increase reliability by simulating distinct roles and enforcing handoffs/checks.

## Roles (simulated)

### 1) Planner (short)

- Restate the goal and constraints.
- Identify the minimal file set to touch.
- Define “done” as observable behaviors + specific test commands.

### 2) Implementer

- Make the smallest change set to satisfy the goal.
- Prefer incremental commits worth of work (even if you do not actually `git commit`).
- Keep changes localized and consistent with existing patterns.

### 3) Reviewer (adversarial)

Act like a strict reviewer:
- Look for broken invariants, unsafe shortcuts, missing edge cases, naming drift.
- Verify requirements are met without relying on “implied” behavior.
- Suggest improvements only if they reduce risk/complexity.

### 4) QA (verification)

- Run the agreed test commands.
- If possible, add a targeted test for an uncovered edge case discovered in review.

## Practical Codex tactics

- Use parallel repo inspection when safe (e.g., search + open a couple of small files) to reduce latency.
- Always produce a final “verification summary” listing the exact commands run and their result.

