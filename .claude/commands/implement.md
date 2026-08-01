---
description: Implement from .claude/briefs — TDD, PolyScalper tests only (no spec re-read)
---

You are executing the **/implement** workflow for **PolyScalper AI** (this repo).
Align with `CLAUDE.md` and the brief contract written by `/plan-feature`.

> Universal coding standards (SOLID, TDD, verify-before-claim, communication, git
> hygiene) live in the user-scope jbuitenhuis `shared` plugin (`standards.md`,
> auto-injected at SessionStart). This file holds **project-specific** workflow
> only.

## Brief path

The user invoked this as: `/implement $ARGUMENTS`

- If `$ARGUMENTS` includes a path ending in `.md`, use that as the brief file.
- Otherwise read `.claude/briefs/current.md`.

If the brief file is missing, **stop** and say:

> *No brief found — run `/plan-feature` first, then `/clear`, then `/implement`.*

Use the named-brief form when multiple Claude instances are working in parallel so each
instance operates on its own brief without touching `current.md`.

## Branch setup (isolation tier — do this before writing any code)

Read the brief's `**Isolation:**` field (set by `/plan-feature` step 4.7; default
`branch`). The git mechanics live in `scripts/` and are shared with Codex / any other
agent — never re-implement them inline. See `Docs/DOC-011-Branch-PR-Worktree-Workflow.md`.

- **`branch`** (default) — put yourself on the feature branch:
  ```bash
  scripts/start_brief.sh <slug>     # <slug> = brief filename without .md
  ```
  It is collision-safe (reads `git branch --show-current` first), idempotent (no-op if
  already on `<slug>`), and **refuses** to branch from a dirty tracked tree or off an
  unrelated feature branch. If it exits non-zero, **stop and surface the message** — do
  not force past it; another task or agent may share this tree.

- **`worktree`** — isolate in a fresh worktree (the four gotchas are handled for you):
  ```bash
  scripts/new_worktree.sh <slug>    # then cd .worktrees/<slug> and work there
  ```
  Remember (printed by the script): the worktree's `data/hl_trading.db` is **empty**, so
  DB-content tests pass falsely there — `/finish` re-validates on master after merge.

There is no `inline` tier. It was retired 2026-08-01 — `master` is protected (PR required,
four green CI checks, enforced on admins), so committing direct is rejected for everyone.
A brief still stamped `**Isolation:** inline` gets the `branch` tier; `--inline` exits 5.

After this step you are on the right branch/tree. `/finish` will push it and open the PR.

## Mark the Notion task In progress (if linked)

If the brief carries a `**Notion:**` link (an `app.notion.com` / `notion.so` URL —
`/plan-feature` stamps it; `N/A` means none), move that task to **In progress** before
writing code, so the tracker reflects active work:

- `notion-fetch` the page, confirm the title matches the brief (wrong id → skip, don't
  guess), then `notion-update-page` `update_properties` `{"Status": "In progress"}`.
- If the task is already In progress / Done, or the field is `N/A`, **skip silently**.
- A Notion tool error must **never block implementation** — note it and proceed. The
  brief is the contract; Notion is a mirror. (`/finish` flips the same task to Done.)

This is the only Notion touch in `/implement` — do not read Notion for requirements;
the brief is the single source of truth for this cycle (Iron Law #1).

## Read scope (minimal)

Read **only**:

1. The full brief.
2. `memory/interfaces.md` — the append-only public-interface registry (in-repo;
   auto-memory copy at `/Users/davehamelink/.claude/projects/-Users-davehamelink-dev-AI-Trading-Bot/memory/interfaces.md`
   if the in-repo file is missing). This tells you what agents, adapters, library
   exports, and Redis stream/key contracts already exist without grepping the
   codebase. **Read this before opening any source file.**
3. Every file listed under the brief's **Files to modify** and **Files to create**.
4. `tests/conftest.py` (and any nested `conftest.py` under the directories you'll touch).

Do **not** read DOC-001/002/003/004/006/009/010 or the Architecture/Strategy specs
unless the brief explicitly tells you to open one snippet. Do not browse the repo for
"context."

## Iron Laws (project-specific)

The plugin enforces TDD, verify-before-claim, and the general SOLID/DIP stance.
On top of that, these PolyScalper-specific rules are non-negotiable:

1. **Spec Supremacy** — if code contradicts the brief, the code is wrong. The brief
   is the contract for this cycle.
2. **Root Cause First** — never propose a fix without understanding the cause.
3. **SDK isolation paths** — adapters under `src/venues/*/`, `src/redis_layer/`, and
   `src/llm/adapters/` are the only files that import external SDKs (Polymarket CLOB,
   Hyperliquid, OpenRouter, Polygon, raw `redis`). Everywhere else depends on a
   `Protocol`/ABC.
4. **Risk gates are sacred** — never bypass risk-manager checks, circuit breakers,
   `system:data_stale`, or `hl:kill_switch`.
5. **BaseAgent inheritance** — every new long-running agent extends `BaseAgent`; it
   handles heartbeats automatically. Don't reinvent the heartbeat loop.

## Implementation order

Follow the brief's **Implementation order** section if it has one. Otherwise, build
**bottom-up** respecting the dependency direction:

1. **Interfaces / domain types first** — define `Protocol`s, ABCs, dataclasses, and
   event types in `src/domain/` or the relevant interface module before implementations.
   These have minimal runtime code and serve as TDD anchors.
2. **Adapters** — implement interfaces against concrete SDKs under `src/venues/*/` (or
   `src/redis_layer/`, `src/storage/`). This is the ONLY layer that imports
   third-party packages. Tests mock the SDK or use `fakeredis`/fixtures and assert the
   interface contract.
3. **Sources / sinks / factories** — wire adapters to interfaces (`HLSignalSource`,
   `HLRiskSource`, `HLExecutionAdapter`, `MarketListSource`). Tests verify resolution
   and routing logic.
4. **Agents / business logic** — depend on interfaces via constructor injection or a
   factory. Tests mock the interface, not the SDK. New agents inherit `BaseAgent`.
5. **Transport / scripts** — `scripts/run_*.py`, FastAPI/Streamlit endpoints, CLI
   entry points. Thin wrappers that delegate to agents and adapters.

For each step:
1. **Tests first (TDD)** — write the test, watch it fail for the right reason, then
   write the minimal code to make it pass.
2. **Minimal implementation** to pass the test.
3. **Architecture check** — before moving to the next step, verify:
   - No SDK imports leaked into agents or transport layers
   - Dependency arrows point inward (transport → agent → interface ← adapter)
   - Each file has one reason to change (SRP)
   - A hypothetical second venue/provider could be added without touching call sites (OCP)
4. **Refactor while green** — keep the test passing through every change.

Match existing patterns: absolute imports (`from contracts import ...`,
`from redis_layer import ...`, `from domain import Trade, L2Book`), no `Any` where a
real type works, `int` ms for HL exchange timestamps, separate Polymarket and HL types.
If the brief lists a new public interface (agent class, adapter, library export, Redis
stream/key contract, REST/WS endpoint), implement it with a stable signature —
`/finish` will append it to `memory/interfaces.md`.

## SOLID checkpoints (per implementation step)

After completing each step in the implementation order, run this quick mental audit
before proceeding:

```
□ Does this file import any third-party SDK (py_clob_client, hyperliquid sdk, openai,
  websockets, requests against an exchange URL)?
  → If yes: is it under src/venues/*/ or src/redis_layer/? If not, STOP — move SDK
    usage behind an interface.

□ Does this function mix I/O with business logic?
  → If yes: split into separate concerns (adapter does I/O, agent does logic).

□ If I needed to add a second provider/venue/strategy, which files change?
  → If more than the factory/registry: STOP — the interface boundary is leaking.

□ Does this file return SDK-specific types to its callers?
  → If yes: define provider-agnostic types in src/domain/; convert at the adapter
    boundary.

□ Does this file mix Polymarket and Hyperliquid concerns?
  → If yes: STOP. They share only src/domain/, src/redis_layer/, and the
    system:data_stale key. Split immediately.

□ Does live code (src/agents, src/executor, scripts/run_hl.py) import src/research/?
  → If yes: STOP. The RESEARCH-001 research stack is research-only and must never be
    imported by the live bot. Move the logic or invert the dependency.
```

These are not optional. **If a checkpoint fails, fix the architecture before writing
more code.** It is cheaper to fix now than after 5 more files depend on the wrong shape.

## Tests

**Choose the test command based on the brief's track. HL is the default (active track):**

- **HL brief** (default — filename starts with `hl-` / `research-`, or any brief not
  declared Polymarket):
  ```bash
  make test-hl
  ```
  Runs only `tests/unit/test_hl_*.py`. Fast; skips the Polymarket suite.

- **Polymarket brief** (explicit only — brief declares `Track: Polymarket`):
  ```bash
  make test
  ```
  Runs unit + integration, parallel, no slow e2e.

Never use raw `pytest` — the make targets set `PYTHONPATH=src` and parallelism
correctly. Do not run `make test` for HL briefs — it runs ~900 Polymarket tests
unnecessarily.

Do not claim complete until the **targeted** tests from the brief pass with fresh
command output. Previous test output is stale — rerun before claiming.

## Final architecture scan

Before claiming done, scan **every file you created or modified** against these rules:

1. **Grep for SDK imports outside the adapter layer.** Examples — adjust to the SDKs
   the brief actually touches:
   ```bash
   # No CLOB SDK imports outside src/venues/polymarket/
   rg "from py_clob_client|import py_clob_client" src/ --glob '!**/venues/**' --glob '!**/__pycache__/**'

   # No Hyperliquid SDK imports outside src/venues/hyperliquid/
   rg "from hyperliquid|import hyperliquid" src/ --glob '!**/venues/**' --glob '!**/__pycache__/**'

   # No openai/openrouter SDK imports outside src/llm/ adapters
   rg "from openai|from openrouter" src/ --glob '!**/llm/adapters/**' --glob '!**/__pycache__/**'

   # No raw redis usage outside src/redis_layer/
   rg "^import redis$|^from redis " src/ --glob '!**/redis_layer/**' --glob '!**/__pycache__/**'
   ```
   If any matches appear in agents or scripts → **fix before claiming done**.

2. **Check no file exceeds ~250 lines** (SRP heuristic). Long files usually mix
   concerns. Agents may run longer; adapters and helpers should not.

3. **Verify domain/interface modules contain only types and Protocols** — no I/O,
   no SDK imports, no Redis calls inside `src/domain/`.

4. **Verify barrel/`__init__.py` exports don't leak adapter classes** — package
   `__init__.py` should re-export interfaces, factories, and helpers, not concrete
   adapter classes.

5. **Lint clean:**
   ```bash
   make lint
   ```

## Done message

When the brief's tests pass AND the architecture scan is clean:

```
Implementation complete. Tests passing. Architecture verified.

SOLID audit:
  ✓ No SDK imports outside adapter layer (src/venues/*, src/redis_layer/, src/llm/adapters/)
  ✓ Dependency arrows point inward
  ✓ Each module has single responsibility
  ✓ Interface boundary holds — second implementation needs only factory change
  ✓ Polymarket / Hyperliquid concerns stay separated

On branch: <slug>  (worktree: .worktrees/<slug> if isolation=worktree)

→ Review changes, then run /finish — it pushes this branch and opens a PR.
   (or /finish .claude/briefs/<slug>.md if you used a named brief)
```
