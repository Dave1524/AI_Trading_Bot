# Cleanup 03 — HL operator tooling: stack toggle, pipeline-only mode, paper reset scripts

**Spec:** Operator UX follow-up to Phase 4/5 decomposition  **Date:** 2026-05-19  **Effort:** medium

## Context

Phase 4 introduced the `decomposed` HL stack (`run_hl.py --fully-decomposed`) alongside
the legacy `monolith` mode, and Phase 5 wired venue routing. Two operator pain points
remained, both surfaced by `fix-hl-terminal-banners-persist-operational.md` and
`fix-hl-terminal-halted-stale-signals.md`:

1. There's no quiet way to keep the HL terminal "active" without the executor latching
   `hl:kill_switch` on stale features after a restart.
2. After a kill-switch trip, operators have to hand-roll `redis-cli SET` + SQLite
   cleanup to bring the dashboard back to a clean state.

This brief packages four working-tree additions that fix both:

- `scripts/hl-stack` — show / persist the HL stack mode (`decomposed` | `monolith`).
- `scripts/include/polyscalper_hl_stack.inc.sh` — bash include used by `start.sh` and
  `start_hl.sh` to resolve the stack mode (file → env → default decomposed) and pass the
  right `run_hl.py` flag.
- `scripts/reset_hl_trading_halt.py` — clear `hl:kill_switch`, `hl:kill_switch:reason`,
  and `hl:circuit_breaker:state` from Redis. `scripts/start.sh --stop` now runs it
  automatically.
- `scripts/clean_hl_paper_state.py` — wipe Redis paper trade state (`hl:trade_log:*`,
  positions, realized PnL, monitoring metrics, CB state) **and** SQLite `hl_fills`
  rows; supports `--redis-only`, `--sqlite-only`, dry-run default.
- `run_hl.py --pipeline-only` — runs `HLDataPipelineAgent` only (no monolith, TA, risk,
  or executor) so the dashboard sees fresh features without the executor running.
- `src/storage/hl_fills_repo.clear_all_hl_fills(db) -> int` — helper used by the clean
  script; the repo function it composes onto already exists.

## Acceptance criteria

1. New scripts exist and are executable:
   - `scripts/hl-stack` (chmod +x), `scripts/include/polyscalper_hl_stack.inc.sh`
   - `scripts/reset_hl_trading_halt.py`, `scripts/clean_hl_paper_state.py`

2. `scripts/start.sh` and `scripts/start_hl.sh` source the include and call
   `polyscalper_hl_stack_run_extra_args` to construct the right `run_hl.py` flag set.
   `--stop` path runs `scripts/reset_hl_trading_halt.py` before `docker compose down`.

3. `run_hl.py` supports `--pipeline-only` and the new flag is mutually exclusive with
   `--use-pipeline` / `--use-ta-agent` / `--fully-decomposed` (argparse error if combined).

4. `src/storage/hl_fills_repo.py` exposes `clear_all_hl_fills(db: DatabaseManager) -> int`
   returning the deleted rowcount.

5. `tests/unit/test_hl_fills_repo.py` adds `test_clear_all_hl_fills` covering: insert
   2 rows → clear → returns 2 → `get_hl_fills(db)` returns `[]`.

6. `make test-hl` clean; `make test` clean; `make lint` clean.

7. Sanity: `./scripts/hl-stack show` prints current mode; `./scripts/hl-stack set monolith`
   then `show` reports `monolith`; flipping back to `decomposed` works.

8. `scripts/clean_hl_paper_state.py` dry-run (no `--yes`) prints what it would do and
   exits without changes (do not commit anything that mutates Redis/SQLite by default).

## Files in scope

**New:**
- `scripts/hl-stack` (88 lines)
- `scripts/include/polyscalper_hl_stack.inc.sh` (36 lines)
- `scripts/reset_hl_trading_halt.py` (53 lines)
- `scripts/clean_hl_paper_state.py` (147 lines)

**Modified:**
- `scripts/start.sh` (~35 lines added: source include, --stop reset, stack mode in HL launch)
- `scripts/start_hl.sh` (~13 lines added: source include, stack mode helper)
- `scripts/run_hl.py` (~31 lines: `--pipeline-only` flag + branch)
- `src/storage/hl_fills_repo.py` (`clear_all_hl_fills` function, ~7 lines)
- `tests/unit/test_hl_fills_repo.py` (1 new test, ~9 lines)

## Leave untouched

- HL agent code (`hl_executor_agent.py`, `hl_risk_agent.py`, `hl_ta_agent.py`,
  `hl_data_pipeline.py`) — covered by other cleanup briefs or already shipped.
- Terminal banner / dashboard route changes — separate cleanup brief.
- Frontend Zod schema work — separate cleanup brief.
- CLAUDE.md / workflow command docs — separate cleanup brief (they reference these
  scripts; CLAUDE.md commit should land **after** this one so the docs match reality).

## Tests

```
make lint
make test-hl
make test
./scripts/hl-stack show
./scripts/hl-stack set monolith && ./scripts/hl-stack show
./scripts/hl-stack set decomposed && ./scripts/hl-stack show
python scripts/clean_hl_paper_state.py        # dry-run, must not mutate
python scripts/reset_hl_trading_halt.py       # safe to run; no-op if keys absent
```

## Commit

```
feat(hl): operator tooling — stack toggle, pipeline-only mode, paper-state reset

- scripts/hl-stack persists HL stack mode (decomposed | monolith) via .polyscalper-hl-stack;
  start.sh / start_hl.sh resolve mode through scripts/include/polyscalper_hl_stack.inc.sh.
- scripts/reset_hl_trading_halt.py clears hl:kill_switch + hl:circuit_breaker:state;
  start.sh --stop runs it automatically so the next start does not see a latched halt.
- scripts/clean_hl_paper_state.py wipes Redis paper state + SQLite hl_fills rows
  (dry-run default, --yes required to mutate, --redis-only / --sqlite-only scopes).
- run_hl.py --pipeline-only runs HLDataPipelineAgent only — keeps hl:features fresh
  without the executor running, so the terminal stays "active" between sessions.
- hl_fills_repo.clear_all_hl_fills(db) helper + regression test.
```
