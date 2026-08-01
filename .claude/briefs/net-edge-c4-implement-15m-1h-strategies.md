# Brief: C4 — Implement 15m/1h strategies (flag-off, harness-runnable)
**Date:** 2026-07-31   **Verify:** `make test-hl` + `make lint` + `python scripts/run_backtest.py --strategy <id> --source archive` per strategy
**Isolation:** worktree (concurrent agents likely; master must stay runnable)
**Notion:** [C4](https://app.notion.com/p/3a58d7681ede81b7b5a2df3d8310b61e) (Net-Edge Reset, story 260)

> **Blocked by C2 (rails) + C3 (signed-off specs) + D1 (harness interval binding).** Do not start
> until all three have landed. Shipping a strategy before the validator is trusted is the exact
> sequencing failure the 07-22 root-cause map named.

## Why
Implementation of the C3 specs. **Ships dark**: registered but not enabled, weight 0, flag-off by
default. Nothing reaches the live book without clearing the repaired harness (Phase E). The
implementation's job is to be *runnable and provable*, not live.

## Acceptance criteria
- [ ] Each C3 candidate is implemented as a `strategy/plugins/<name>.py` module: a `BaseStrategy`
      subclass with `@register(StrategyMeta(...))`, `bar_interval` set to its designed interval
      (`"15m"` or `"1h"`), plus one `from strategy.plugins import <name>  # noqa: F401` line in
      `strategy/plugins/__init__.py`. That is the entire wiring — no kernel edit.
- [ ] **Ships dark, proven by test:** with the shipped default config, each new strategy is absent
      from `strategies_enabled` **and** from every `allocator_regime_rules` list, and a test
      asserts `compute_allocation(...)` reports `active[setup_id] is False` in every regime.
- [ ] **Passes the C1 fee-floor guard automatically.** Since each new strategy is *not* in the
      roster yet, the C1 guard will not cover it by construction — so this story adds
      `stop_params_by_interval` floors ≥ 60 bps for `"15m"` and `"1h"` (raising today's 20/50 bps)
      **and** a test asserting `fee_floor_violations()` reports zero violations for a *hypothetical*
      roster containing the new setup_ids. That is the "would pass if promoted" proof.
- [ ] **Harness-runnable at its own interval:** `python scripts/run_backtest.py --strategy <id>
      --source archive --symbols BTC --start <d> --end <d>` completes for each strategy and
      produces **>0 evaluated bars AND >0 signals** on a window deliberately chosen to contain
      known setups. This guards the EWMAC "never actually ran / 0 trades" defect — a 0-signal run
      is a FAILURE here, not a result.
- [ ] Unit tests per strategy covering: signal logic (fires on the designed condition, silent
      otherwise), stop construction (side-correct, ≥ the interval floor), TP-ladder / runner policy
      matching the C3 spec, and regime gating (silent in disallowed regimes).
- [ ] `make test-hl` green, `make lint` green.

## Files to create
- `src/strategy/plugins/<candidate_1>.py` — first C3 candidate.
- `src/strategy/plugins/<candidate_2>.py` — second C3 candidate.
- `tests/unit/test_<candidate_1>.py`, `tests/unit/test_<candidate_2>.py` — per-strategy unit tests.
- `tests/unit/test_hl_15m_1h_ships_dark.py` — the dark-ship contract: absent from roster surfaces,
  `compute_allocation` inactive in every regime, zero live orders under default config, and the
  hypothetical-roster fee-floor proof.

## Files to modify
- `src/strategy/plugins/__init__.py` — one import line per new plugin (the discovery seam).
- `src/strategy/hl_default_strategy_config.py` — the new strategies' knobs, in a clearly-marked
  **"DORMANT — flag-off, Phase E gated"** block. Do **not** add them to `strategies_enabled`.
- `src/risk/hl_default_risk_config.py` — raise `stop_params_by_interval["15m"]["min_atr_pct"]`
  (0.0020 → ≥0.0060) and `["1h"]["min_atr_pct"]` (0.0050 → ≥0.0060), to the values the C3 specs
  state. Comment the arithmetic: `60 bps / 12 bps toll = 5.0× → fee_in_R = 0.20`. **This table is
  the SOLE owner** (HL PR-25 slice 3 P5) — the harness reads it via `config/hl_runtime_defaults.py`.
  Do not create a second copy.
- `src/exits/default_management_profiles.py` — one row per new setup_id (`stop_style` + `tp_split`)
  matching the C3 spec's runner policy. A missing row silently reverts that strategy to the legacy
  single-TP engine and breaks live/harness exit parity.
- `src/allocator/families.py` — a `DEFAULT_FAMILIES` entry per new setup_id if its correlation tag
  is not already covered, per STRAT-006's family assignment.
- `Docs/DOC-004-Development_Plan.md` — dated `[2026-07-31]` entry: implemented, dark, awaiting E1.

## Test plan
- Per-strategy unit tests (above), plus:
- **Dark-ship contract test** (`test_hl_15m_1h_ships_dark.py`) — model it on
  `tests/unit/test_hl_mean_reversion_suspended_allocator.py`: assert against the **real** config
  dicts, not a synthetic fixture, so a future accidental enable is a test-breaking change.
- **Interval-floor test** — `stop_floor_bps("15m", DEFAULT_HL_RISK_CONFIG) >= 60.0` and same for
  `"1h"`, reusing `src/strategy/fee_floor.py` from C1 rather than re-deriving the max().
- **Regression on the raised floors** — the 15m/1h floors feed `min_stop_distance`, which gates
  strategy stop hints. Any existing test that asserts a 15m/1h stop distance will move. Fix by
  updating the expected value **only after confirming the new value is the designed floor**; a
  test that silently accepts any floor is not pinning anything.
- **Harness run per strategy** (the `harness` gate from the repo verification contract — this IS a
  STRATEGY brief, so it applies):
  ```bash
  python scripts/run_backtest.py --strategy <setup_id> --source archive --symbols BTC --start <d> --end <d> --report
  ```
  Record evaluated bars and signal count in the PR body. Zero signals = red.
- `make test-hl` (4280 tests; never an `-k` subset — Snag #62).

## Out of scope / do not touch
- **Enabling anything.** No `strategies_enabled` entry, no `allocator_regime_rules` entry, no
  weight. Promotion is E1/E2's decision, on harness evidence.
- Any edge claim. A harness run that completes proves the strategy *ran*; it does not prove edge.
  Do not report PF/Sharpe as a verdict in this PR — the gate calibration is D3's work.
- The 1d roster (`hl_range_reversion`, `hl_ewmac`), the exit engine internals, the allocator maths.
- Reviving `hl_trend_continuation` / `hl_mean_reversion` in any form.
- Deploying to the VPS. `/finish` opens the PR and stops; `/deploy` is post-merge only.

## Notes / preconditions
- **Verify what the green actually ran**: run the gate with `git status --porcelain` EMPTY. This
  repo has a test that shells out to real `git status` via `code_revision()` — a dirty tree makes
  it pass spuriously (`HL_CODE_REVISION` env override exists for pinning it).
- **PR base branch**: open the PR against `master`, not a feature branch. PR #53 merged into an
  already-merged branch and every surface said "shipped" while `origin/master` lacked the code.
  Confirm with `git log origin/master` before believing a merge.
- Worktree gotchas (`scripts/new_worktree.sh` handles them): `.venv` symlink, brief copy
  (`.claude/briefs/` is gitignored so briefs do NOT propagate), and the **empty `hl_trading.db`**
  in a fresh worktree — tests that read the journal behave differently there. Re-run `make test-hl`
  on master after merge.
- Contract pitfalls: `Side.LONG`/`Side.SHORT` (no BUY/SELL); `HLRiskLimits(config: dict)` takes a
  dict not kwargs; `compute_size()` returns `0.0` during ATR warmup (expected); `Candle.trades` is
  an `int` count; all `exchange_ts` are `int` **milliseconds**.
- Snag #47 (bar sampling): a plugin that samples on tick rather than bar close inflates its
  evaluation count by ~60× at 1m-derived HTF. Follow the `ewmac_bar_interval_ms` /
  `open_ts_ms // interval_ms` bucket pattern already used by `ewmac.py` and `v_reversal.py`.
- `StrategyMeta.__post_init__` validates `bar_interval` against `KNOWN_BAR_INTERVALS` — "15m" and
  "1h" are both already valid; no change needed there.
- Track boundary: HL only — `src/domain/` event types, never `src/contracts/`.

## Verification (E2E, manual — after the gate is green, before merge)
1. Full harness run per strategy on real HL archive data; chart spot-check the `bt_*` entries and
   exits for sane geometry.
2. Start the live stack with defaults (`pgrep -f run_hl.py` **and** `docker ps | grep hl_engine`
   first — singleton lock): zero orders from the new strategies, features consumed without error,
   no new errors in the log.
3. In a **local sandbox only**, flip one flag on: signals flow Pipeline→TA→Risk→Executor in paper.
   Flip it back off and confirm the roster is clean before committing.
