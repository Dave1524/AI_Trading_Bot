# Brief: Make bar interval a derived fact, not a typed label
**Spec:** RESEARCH-001 §5 / HL PR-25 review  **Track:** HL  **Date:** 2026-07-20
**Notion:** N/A  **Isolation:** branch  **Slug:** hl-pr-28-interval-as-derived-fact
**Phase:** 3 of 4  **Depends on:** PR-26 (suite integrity)

## The defect

`--interval` is ONE knob that silently means THREE different things, and nothing
reconciles them. PR-25's whole thesis is that provenance must be *a consequence
of the run, not a label the caller attaches* (`promotion_gate.evaluate_gate`
docstring) — true now for `variant` and `run_id`, false for interval, in four
places:

1. **The strategy's REGISTERED cadence is never checked.** `hl_range_reversion`
   registers `bar_interval=1d`; `--source archive` defaults to `1m`. Running it
   at the default produced **75 trades in a single day, 97.33% win rate,
   +$6,682 on $10k** — pure artifact, no warning. That is the same
   "manufactures an edge that isn't there" failure the fill-model work exists to
   prevent, reached by a different route.

2. **The DATA's real event spacing is independent of the declared interval.**
   `yahoo_source.py:22` and `hl_source.py:29` both stamp `_M1_MS = 60_000`
   synthetic timestamps regardless of `--interval`. `ArchiveDataSource.__init__`
   (`archive_source.py:34-44`) takes NO interval parameter at all and always
   replays its native ~1m recorded cadence.

3. **Funding pro-ration divides by the DECLARED interval.** `self._bar_seconds`
   comes from `config["bar_interval"]` (`pipeline_backtester.py:213-215`,
   default 86400.0) and `_accrue_funding` computes
   `interval_fraction = (bar_seconds / 3600) / 8`. Declaring `1d` against bars
   that are actually 60s apart yields **3.0 funding intervals per bar — a 1440×
   over-accrual**, reachable today via `--source archive --interval 1d`
   (archive is the only source with real funding). Currently documented ONLY in
   a comment inside `tests/unit/backtest_contract_cases.py`, which `src/` never
   imports; the `hl_funding_carry` contract case works around it with a
   `bar_interval: "1m"` override rather than fixing it. Measured there:
   **$182.34 vs the honest $0.13**.

   `config_adapter.py`'s `synthetic_bar_spacing` overlay corrects the three
   `*_bar_interval_ms` knobs but never the bare `bar_interval` string, and
   `bar_interval` is declared a "research-frame key with no live counterpart"
   (`:188-192`) — so it sits OUTSIDE the P5 disposition system by construction
   and P5's completeness checks cannot see this.

4. **The gate's `--bar-interval` is a fourth, operator-typed copy.**
   `evaluate_promotion_gate.py:65` passes `args.bar_interval` straight through;
   `BacktestRunMetrics` does not carry the field, though the manifest's
   `config_json` already stores the truth and `config_sha256` hashes it.
   Measured DSR hurdle on ONE run: **0.375** (operator claims 1m) vs **0.426**
   (true 1d) vs **1.544** (invented `--mean-bars-held 500`) — a 4× swing from
   typed arguments, and understating cadence LOWERS the bar.

## Acceptance criteria

1. **`bar_interval` rides on `BacktestRunMetrics`**, read off the completed
   manifest, and `evaluate_gate` consumes THAT rather than a caller argument.
   Same treatment as `variant`/`run_id`: provenance as consequence, not label.
   If a CLI flag survives for override, a mismatch against the manifest must
   REFUSE (raise), not warn.

2. **`mean_bars_held` is derived or refused.** It is the second unverified
   annualization input. The journal has `entry_ts_ms`/`exit_ts_ms` per trade —
   derive it, or make the flag mandatory-and-recorded so a verdict states which
   value produced it. Do not leave it silently invented.

3. **A run whose declared interval contradicts the strategy's registered
   `bar_interval` refuses at startup**, before a manifest is minted — the same
   fail-early seam `_validate_strategy` already established (`run_backtest.py:127`).
   An explicit override flag is acceptable; silence is not.

4. **Funding pro-ration derives from OBSERVED timestamp spacing**, not the
   declared string. The event stream knows its own cadence. Kill the 1440×
   path at the root rather than documenting it.

5. **The `hl_funding_carry` contract case drops its `bar_interval` override**
   and tests the shipped preset. Its current override is a hand-correction for
   this bug; once fixed, the workaround must go, or the case keeps proving less
   than the other eight.

6. **Trap #1b is NOT accidentally "fixed" here.** bt-row timestamps remain
   synthetic, not calendar time — that is a separate known-open item. Deriving
   *spacing* from timestamps is in scope; making timestamps calendar-real is not.

## Files to modify

- `src/backtest/run_metrics_types.py`, `src/backtest/run_metrics.py` — carry the field.
- `src/research/promotion_gate.py`, `src/research/evaluate_promotion_gate.py` — consume it.
- `src/backtest/pipeline_backtester.py` — `_bar_seconds` derivation, `_accrue_funding`.
- `scripts/run_backtest.py` — startup reconciliation against `StrategyMeta.bar_interval`.
- `src/backtest/config_adapter.py` — if `bar_interval`'s disposition changes.
- `tests/unit/backtest_contract_cases.py` — criterion 5.
- `Docs/DOC-004`, `Docs/DOC-009`, `Docs/DOC-010` (close the snags).

## Test plan

- RED first. Mutate the gate back to a caller-supplied interval and confirm red.
- A test proving a 1d-registered strategy run at 1m REFUSES.
- A funding test with known bar spacing asserting the accrual against a
  hand-computed figure — the `$182.34 vs $0.13` case is the regression fixture.
- Assert the manifest-vs-argument mismatch raises rather than warns.

## Verification

- verify: `make test-unit`  ·  extra-gates: `make lint`  ·  clean tree, retries 0

## Do not touch

- Live executor / risk / allocator. Strategy alpha.
- The ladder-stop defect (PR-27).
