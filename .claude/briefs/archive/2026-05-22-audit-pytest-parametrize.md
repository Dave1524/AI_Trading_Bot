# Brief: Audit — Parametrize shape-identical pytest cases
**Spec:** N/A (audit issue #10)  **Date:** 2026-05-20

## Acceptance criteria
- Every group of 3+ shape-identical test cases (same arrange / act / assert pattern, varying only input/output) is collapsed under `@pytest.mark.parametrize`.
- Each affected test file covers a single concern (no monolithic 500–650 LOC file mixing unrelated suites).
- `make test-unit` passes with the same or higher test count (count cases, not function defs) AND the same or better coverage.
- `make lint` clean.
- Grep gate: `grep -rln "pytest.mark.parametrize" tests/unit/` returns at least the affected files (was empty before; non-empty after).

## Confirmed current state (verified, 2026-05-20)
- `grep -rln "pytest.mark.parametrize" tests/ 2>/dev/null` returns no files — zero parametrize usage across 167 test files.
- Largest test files (LOC):
  - `tests/unit/test_hl_features.py` — 649 LOC
  - `tests/unit/test_hl_strategies.py` — 622 LOC
  - `tests/unit/test_hl_ta_agent.py` — 533 LOC
  - `tests/unit/test_hl_data_pipeline.py` — 364 LOC
  - `tests/unit/test_hl_risk.py` — 359 LOC
  - `tests/unit/test_hl_executor_agent.py` — 353 LOC
- Concrete shape-identical clusters observed during the audit (these are the must-fix; the implementer should sweep additional ones with the same heuristic):
  - **`test_hl_strategies.py::TestRegimeFilter` (lines 87–169):** 8 of these tests share the shape "construct `RegimeFilter`; prime with one feature snapshot; assert `is_trend` / `is_range` / `volatility_lockout` returns the expected bool":
    - `test_trend_true`, `test_trend_adx_low`, `test_trend_ema_slope_flat`, `test_trend_ema_slope_negative`, `test_trend_first_call_false`, `test_trend_none_adx` (six trend cases — parametrize over `(adx_first, ema_first, adx_second, ema_second, expected)`).
    - `test_range_true`, `test_range_false_high_adx`, `test_range_none_adx` (three range cases — parametrize over `(adx, expected)`).
    - `test_volatility_lockout_*` (four cases — parametrize over `(features_kwargs, config, expected)`).
  - **`test_hl_features.py` lines 76–93:** three `l2_imbalance(bids, asks)` cases (`bullish`, `bearish`, `empty`) — parametrize over `(bids, asks, expected_sign_or_value)`.
  - **`test_hl_features.py` lines 277+ (around L2Book → snapshot tests):** if 3+ shape-identical "construct L2Book, feed engine, assert snapshot field" cases exist, parametrize over `(book_fixture, expected_field, expected_value)`.
- Plenty more candidates likely lurk in `test_hl_strategies.py` strategy classes (`TrendContinuationStrategy`, etc.) — apply the same heuristic anywhere a group of 3+ tests differ only in input args and expected output.

## Files to modify
- `tests/unit/test_hl_strategies.py`:
  - Collapse the trend-related `TestRegimeFilter` tests into a single parametrized test. Sketch:
    ```python
    @pytest.mark.parametrize(
        ("adx_first", "ema_first", "adx_second", "ema_second", "expected"),
        [
            (30.0, 100.0, 30.0, 101.0, True),     # test_trend_true
            (10.0, 100.0, 10.0, 101.0, False),    # test_trend_adx_low
            (30.0, 100.0, 30.0, 100.0, False),    # test_trend_ema_slope_flat
            (30.0, 101.0, 30.0, 100.0, False),    # test_trend_ema_slope_negative
            (None, None, 30.0, 100.0, False),     # test_trend_first_call_false
            (None, 100.0, None, 101.0, False),    # test_trend_none_adx (adx_1m=None)
        ],
        ids=["trend_true", "adx_low", "slope_flat", "slope_negative", "first_call", "none_adx"],
    )
    def test_is_trend(adx_first, ema_first, adx_second, ema_second, expected):
        rf = RegimeFilter({})
        rf.is_trend(make_features(adx_1m=adx_first, ema20_15m=ema_first))
        assert rf.is_trend(make_features(adx_1m=adx_second, ema20_15m=ema_second)) is expected
    ```
  - Same treatment for `is_range` (3 cases) and `volatility_lockout` (4 cases).
  - Repeat for any other 3+-case shape-identical cluster discovered in the strategy class tests.
- `tests/unit/test_hl_features.py`:
  - Collapse `test_l2_imbalance_bullish` / `_bearish` / `_empty` into a single parametrized test.
  - Sweep for other clusters (the file is 649 LOC; multiple are likely).
- Other large files (`test_hl_ta_agent.py`, `test_hl_data_pipeline.py`, `test_hl_risk.py`, `test_hl_executor_agent.py`, `test_hl_strategies.py` strategy sections):
  - Scan for groups of 3+ tests sharing setup + assert shape; parametrize them.
- File splits (only if a file remains over the 150–200 LOC ceiling AND visibly mixes multiple concerns after parametrize):
  - Allowed pattern: split by class/module under test, with names like `test_hl_features_microstructure.py` (the `l2_imbalance`, `ofi`, `spread_bps`, `depth_at_bps` group) vs `test_hl_features_engine.py` (the `OnlineFeatureEngine` snapshot tests). The audit acceptance says "each affected test file covers a single concern" — interpret this as "no file mixing microstructure unit math with engine integration"; not "every file under 150 LOC".
  - Do NOT split for the sake of size if the file's tests are already a single concern.

## Files to create
- Only if splits are warranted. Place new test files in `tests/unit/` (per CLAUDE.md: backend tests live in the `tests/unit/` parallel tree — do not migrate to co-located). Naming: `test_<module>_<concern>.py`.

## New interfaces
None — test-only refactor.

## Test plan
- Baseline: capture `pytest --collect-only -q tests/unit/ | tail -1` before changes (count of collected items).
- After: `pytest --collect-only -q tests/unit/ | tail -1` — must be ≥ baseline (parametrize keeps each case as a distinct collected item; coverage cannot regress).
- `make test-unit` — must pass.
- `make test-hl` — must pass.
- `make lint` clean.
- Coverage check (if the repo runs coverage in CI): line coverage on affected source files (`src/strategy/hl_*`, `src/features/microstructure.py`, `src/features/online.py`) must be ≥ pre-refactor.
- Manual spot-check: open one parametrized test, run with `-k <case-id>` to confirm the IDs are usable and stable for failure debugging.

## Do not touch
- `src/` — no source code changes.
- Tests with idiosyncratic setups (only 1–2 cases, or shapes that diverge) — leave them as separate functions. Parametrize is for repetition, not for unifying tests with different scaffolding.
- Module docstrings — leave intact; the audit is about runtime parametrize, not narrative.
- Integration tests (`tests/integration/`) — out of scope.

## Pre-conditions / notes
- Test-only brief — exempt from full SOLID audit per the audit issue.
- Use `ids=[...]` on every `parametrize` so failures show readable case names in `pytest -v` output. Do NOT rely on the default `param0`/`param1` IDs.
- When a case differs by a single boolean flag (e.g. `expected=True` vs `expected=False`), parametrize is still preferred over two near-identical functions — but only if 3+ cases share the shape. Two-case clusters stay as two functions (the audit threshold is explicit: 3+).
- `make test` and `make test-hl` set PYTHONPATH=src; never invoke `pytest` directly per CLAUDE.md.
- Single atomic commit — title: `test: parametrize shape-identical HL test cases; trim large files`. If file splits happen, a second commit `test: split test_hl_features into microstructure + engine modules` is fine.
