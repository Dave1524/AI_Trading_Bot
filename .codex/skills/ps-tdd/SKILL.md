---
name: ps-tdd
description: Proposal skill: apply a strict red-green-refactor TDD loop in this repo (prefer `make test`). Use only when the user explicitly asks for a TDD workflow or to implement via TDD.
metadata:
  short-description: Red-green-refactor loop
---

# TDD Loop (Repo-Oriented)

## When to use

Use when the user asks for “TDD”, “tests first”, or wants a reliable, incremental implementation approach.

## Loop

1) Pick the smallest externally visible behavior to add/change.

2) Write a failing test:
- Prefer the project’s established test harness (`make test` in this repo).
- Keep one reason to fail per test (single assertion focus when possible).

3) Run only what you need:
- Start with the narrowest test invocation the repo supports.
- Periodically run the full suite (`make test`) before calling the work “done”.

4) Make it pass with minimal code:
- Avoid refactors while the test is red.
- Do not disable safety/risk controls to “get green”.

5) Refactor:
- Remove duplication, tighten names, simplify control flow.
- Keep behavior identical; rely on the tests to guard it.

6) Add regression coverage:
- If a bug was fixed, ensure there’s a test that fails on the old behavior.

## Output expectations

- Prefer small, reviewable diffs.
- Always report which tests you ran (exact command).

