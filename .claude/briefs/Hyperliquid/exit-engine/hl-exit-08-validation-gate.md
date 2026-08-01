# Brief: Risk-of-Ruin / Monte Carlo + Walk-Forward Validation Gate

**Spec:** SPEC-009 S11, S7  **Track:** HL  **Date:** 2026-06-08  **Story:** 08  **Depends on:** Story 01 (MAE/MFE/R data), Stories 02/03/04 (stop/target/sizing params)

---

## Goal

Deliver an **offline pre-live validation harness** that is the mandatory risk gate before any real-capital deployment on Hyperliquid. The harness combines (a) analytical Monte Carlo simulation of drawdown/ruin probability from win-rate and R-multiple statistics, (b) a walk-forward backtest through `ReplayRunner` + `PaperSim` with realistic slippage, funding, and fees, and (c) a per-archetype study measuring stop/target/trailing/time-exit impact on expectancy by strategy type. A CLI (`scripts/validate_exit_engine.py`) produces a structured JSON/CSV report; all run metadata persists via `RunStore`. Closes EXIT_ENGINE_REVIEW.md §7 (Risk of Ruin) and §0 (Research Question #0 — per-archetype empirical study), and hl_exit_engine_feedback.md §5 (rigorous statistical validation with walk-forward and Monte Carlo ruin).

---

## Acceptance criteria

- AC-01: `MonteCarloValidator.simulate(win_rate, avg_win_r, avg_loss_r, risk_pct, n_trades, n_sims)` returns `MCResult` with `p_ruin_10pct`, `p_ruin_20pct`, `p_ruin_50pct`, `median_drawdown_r`, `p95_drawdown_r`, `p99_drawdown_r`, `median_streak`, `p99_streak`, `ev_per_trade_r`. All fields are finite floats; `p_ruin_10pct` in [0, 1].
- AC-02: With win_rate=0.35, avg_win_r=3.0, avg_loss_r=1.0, risk_pct=0.01, n_trades=200, n_sims=10000 the result has `ev_per_trade_r > 0` and `p_ruin_50pct < 0.01` (positive expectancy system survives easily at 1% risk).
- AC-03: With win_rate=0.35, avg_win_r=3.0, avg_loss_r=1.0 and risk_pct=0.05 (5% per trade), `p_ruin_50pct > 0.05` — high risk% generates measurable ruin probability.
- AC-04: `CostAdjustedExpectancy.compute(win_rate, avg_win_r, avg_loss_r, entry_slip_bps, stop_slip_bps, target_slip_bps, fee_bps, avg_funding_bps)` returns `NetExpectancyResult` with `gross_ev_r`, `cost_r`, `net_ev_r`, `net_ev_positive: bool`. Slippage costs reduce `net_ev_r` vs `gross_ev_r` by the exact formula from SPEC-009 §S5.1 and §S7. [VERIFY: confirm HL fee bps taker rate and funding interval before hardcoding defaults]
- AC-05: Walk-forward runner `WalkForwardRunner.run(symbols, date_range, config, window_days, step_days)` returns a list of `WalkForwardWindow` results, each with `in_sample_metrics` and `out_of_sample_metrics` (n_trades, win_rate, avg_win_r, avg_loss_r, net_ev_r, max_drawdown_pct, sharpe). `out_of_sample_metrics.net_ev_r` is computed net of realistic costs from `CostAdjustedExpectancy`.
- AC-06: Per-archetype study `ArchetypeStudy.run(trade_records)` accepts a list of `ArchetypeTradeRecord` (containing setup_type, exit_reason, r_multiple, mae_r, mfe_r, regime) and returns `ArchetypeReport` mapping each `(setup_type, exit_style)` key to `ArchetypeMetrics` (n, win_rate, avg_r, median_mfe_r, avg_mae_r, net_ev_r). `setup_type` values mirror HL strategy archetypes: `"trend"`, `"mean_reversion"`, `"breakout"`, `"funding_arb"`. `exit_style` values: `"stop_only"`, `"fixed_target"`, `"trailing"`, `"time_exit"`.
- AC-07: CLI `scripts/validate_exit_engine.py --symbols BTC ETH --start 2025-01-01 --end 2025-03-31 --risk-pct 0.01 --window-days 30 --step-days 7 --n-sims 10000 --out-dir reports/` runs to completion without error when replay data files are present; writes `run_summary.json` and `equity_curve.csv` to `--out-dir`; stores run metadata via `RunStore`.
- AC-08: When replay data files are absent, `WalkForwardRunner.run()` logs a WARNING and returns an empty list (not an exception) — missing files are skipped per `ReplayRunner` contract.
- AC-09: With fewer than `min_trades_for_gate` (default 30) resolved trades in the out-of-sample window, `WalkForwardRunner` marks that window as `skipped=True` and excludes it from aggregate metrics.
- AC-10: `MonteCarloValidator.simulate()` with `n_sims < 1` or `n_trades < 1` raises `ValueError`.
- AC-11: Pre-live gate `PreLiveGate.evaluate(mc_result, wf_results, archetype_report)` returns `GateDecision(approved: bool, reasons: list[str])`. Gate approves iff: `mc_result.p_ruin_20pct <= max_ruin_20pct` AND `net_ev_r > 0` across >= `min_passing_windows` fraction of walk-forward windows AND `wf_results` has >= `min_windows` non-skipped windows. Every rejection includes a human-readable reason string.
- AC-12: `RunStore.start_run` / `end_run` are called correctly; stored `metrics_json` includes `gate_approved`, `p_ruin_20pct`, `n_windows`, `avg_net_ev_r` keys.
- AC-13: All pure simulation modules (`MonteCarloValidator`, `CostAdjustedExpectancy`, `ArchetypeStudy`, `PreLiveGate`) have zero external I/O and no Redis dependency — pure functions on plain Python dicts/dataclasses; testable without fixtures.

---

## Files to modify

- `src/config/schema.py` — add `ValidationConfig` dataclass (see New Interfaces below) and add it as `validation: ValidationConfig` field on `GlobalConfig`
- `config/defaults.yaml` — add `validation:` section with defaults matching `ValidationConfig`
- `src/storage/run_store.py` — no code change needed; confirm `start_run(config_dict, code_version, data_hash) -> int` and `end_run(run_id, metrics_dict, equity_csv_path, trade_ledger_csv_path)` signatures match usage in CLI (they do per existing source)

---

## Files to create

- `src/validation/__init__.py` — empty package marker
- `src/validation/monte_carlo.py` — `MonteCarloValidator`, `MCResult`; pure simulation; seeds via `random.seed` for reproducibility
- `src/validation/cost_model.py` — `CostAdjustedExpectancy`, `NetExpectancyResult`; formula-only, no I/O
- `src/validation/archetype_study.py` — `ArchetypeStudy`, `ArchetypeTradeRecord`, `ArchetypeMetrics`, `ArchetypeReport`; aggregates R-multiple records by `(setup_type, exit_style)`
- `src/validation/walk_forward.py` — `WalkForwardRunner`, `WalkForwardConfig`, `WalkForwardWindow`; wraps `ReplayRunner` + `PaperSim`; event-driven sim loop
- `src/validation/gate.py` — `PreLiveGate`, `GateDecision`; rule-based go/no-go from MC + WF + archetype results
- `src/validation/report.py` — `ReportWriter`; serialises all results to JSON summary + equity CSV; calls `RunStore`
- `scripts/validate_exit_engine.py` — CLI entry point (argparse); wires all components; exits 0 on gate pass, 1 on gate fail/error
- `tests/unit/test_hl_monte_carlo.py` — unit tests for `MonteCarloValidator` (AC-01..03, AC-10)
- `tests/unit/test_hl_cost_model_validation.py` — unit tests for `CostAdjustedExpectancy` (AC-04)
- `tests/unit/test_hl_archetype_study.py` — unit tests for `ArchetypeStudy` (AC-06)
- `tests/unit/test_hl_pre_live_gate.py` — unit tests for `PreLiveGate` (AC-11)
- `tests/unit/test_hl_walk_forward.py` — unit tests for `WalkForwardRunner` (AC-05, AC-08, AC-09)

---

## New interfaces

```python
# src/validation/monte_carlo.py
@dataclass
class MCResult:
    n_sims: int
    n_trades: int
    win_rate: float
    avg_win_r: float
    avg_loss_r: float
    risk_pct: float
    ev_per_trade_r: float           # gross EV in R per trade
    median_drawdown_r: float        # median max drawdown across sims (in R)
    p95_drawdown_r: float           # 95th-pctile max drawdown
    p99_drawdown_r: float           # 99th-pctile max drawdown
    p_ruin_10pct: float             # P(equity drops 10%)
    p_ruin_20pct: float             # P(equity drops 20%)
    p_ruin_50pct: float             # P(equity drops 50%)
    median_streak: float            # median max losing streak length
    p99_streak: float               # 99th-pctile losing streak

class MonteCarloValidator:
    def __init__(self, seed: int = 42) -> None: ...
    def simulate(
        self,
        win_rate: float,
        avg_win_r: float,
        avg_loss_r: float,
        risk_pct: float,
        n_trades: int,
        n_sims: int = 10_000,
    ) -> MCResult: ...

# src/validation/cost_model.py
@dataclass
class NetExpectancyResult:
    gross_ev_r: float          # Win%*avgWinR - Loss%*avgLossR  [SPEC-009 §S7]
    cost_r: float              # Total cost expressed in R units
    net_ev_r: float            # gross_ev_r - cost_r
    net_ev_positive: bool      # net_ev_r > 0

class CostAdjustedExpectancy:
    @staticmethod
    def compute(
        win_rate: float,
        avg_win_r: float,
        avg_loss_r: float,
        entry_slip_bps: float,
        stop_slip_bps: float,
        target_slip_bps: float,
        fee_bps: float,           # round-trip taker fee [VERIFY HL default ~2.5 bps/side]
        avg_funding_bps: float,   # expected total funding over avg hold [VERIFY HL 1h interval]
        stop_distance_pct: float, # |entry - stop| / entry, used to convert bps -> R
    ) -> NetExpectancyResult: ...

# src/validation/archetype_study.py
@dataclass
class ArchetypeTradeRecord:
    setup_type: str     # "trend" | "mean_reversion" | "breakout" | "funding_arb"
    exit_style: str     # "stop_only" | "fixed_target" | "trailing" | "time_exit"
    r_multiple: float   # realized R (positive = win, negative = loss)
    mae_r: float        # maximum adverse excursion in R  [from Story 01]
    mfe_r: float        # maximum favorable excursion in R  [from Story 01]
    regime: str         # "TRENDING" | "RANGE" | "VOLATILE"  [from Story 231]

@dataclass
class ArchetypeMetrics:
    n: int
    win_rate: float
    avg_r: float
    median_mfe_r: float
    avg_mae_r: float
    net_ev_r: float    # gross EV; caller applies cost adjustment via CostAdjustedExpectancy

@dataclass
class ArchetypeReport:
    by_key: dict[tuple[str, str], ArchetypeMetrics]  # key = (setup_type, exit_style)
    by_regime: dict[tuple[str, str, str], ArchetypeMetrics]  # key = (setup_type, exit_style, regime)

class ArchetypeStudy:
    @staticmethod
    def run(records: list[ArchetypeTradeRecord]) -> ArchetypeReport: ...

# src/validation/walk_forward.py
@dataclass
class WalkForwardConfig:
    window_days: int = 30
    step_days: int = 7
    min_trades_for_gate: int = 30
    fee_bps: float = 2.5           # [VERIFY HL taker fee per side]
    funding_interval_hours: float = 1.0  # [VERIFY HL funding interval]

@dataclass
class WalkForwardWindow:
    in_sample_start: date
    in_sample_end: date
    out_of_sample_start: date
    out_of_sample_end: date
    skipped: bool
    in_sample_metrics: dict   # n_trades, win_rate, avg_win_r, avg_loss_r, net_ev_r, max_drawdown_pct
    out_of_sample_metrics: dict  # same keys

class WalkForwardRunner:
    def __init__(
        self,
        replay_runner: ReplayRunner,
        paper_sim: PaperSim,
        config: WalkForwardConfig,
    ) -> None: ...
    def run(
        self,
        symbols: list[str],
        date_range: tuple[date, date],
        exit_config: dict,   # stop k_atr, target_r, trailing params from Stories 02/03/04
    ) -> list[WalkForwardWindow]: ...

# src/validation/gate.py
@dataclass
class GateDecision:
    approved: bool
    reasons: list[str]

class PreLiveGate:
    def __init__(
        self,
        max_ruin_20pct: float = 0.05,     # [SPEC-009 §S11]
        min_passing_windows_frac: float = 0.60,
        min_windows: int = 3,
    ) -> None: ...
    def evaluate(
        self,
        mc_result: MCResult,
        wf_results: list[WalkForwardWindow],
        archetype_report: ArchetypeReport,
    ) -> GateDecision: ...

# src/config/schema.py — new dataclass
@dataclass
class ValidationConfig:
    n_sims: int = 10_000
    window_days: int = 30
    step_days: int = 7
    min_trades_for_gate: int = 30
    max_ruin_20pct: float = 0.05
    min_passing_windows_frac: float = 0.60
    min_windows: int = 3
    fee_bps: float = 2.5            # [VERIFY HL taker fee per side]
    funding_interval_hours: float = 1.0  # [VERIFY HL hourly funding]
    mc_seed: int = 42
    report_dir: str = "reports/validation"
```

No new Redis keys — this is a fully offline module.

---

## Design notes (rule-based + cited)

### Monte Carlo methodology (SPEC-009 §S11; EXIT_ENGINE_REVIEW.md §7)

Each simulation runs `n_trades` Bernoulli draws with `win_rate` probability. Each winning trade contributes `+avg_win_r * risk_pct` to the equity curve; each losing trade contributes `-avg_loss_r * risk_pct`. Equity starts at 1.0 (normalized). Ruin thresholds are measured as fractional drawdown from the starting equity.

```
# single sim step
outcome = random() < win_rate
pnl = avg_win_r * risk_pct if outcome else -avg_loss_r * risk_pct
equity *= (1.0 + pnl)
max_drawdown = max(max_drawdown, (peak - equity) / peak)
```

Gross EV per trade: `ev_r = win_rate * avg_win_r - (1 - win_rate) * avg_loss_r` [SPEC-009 §S7; EXIT_ENGINE_REVIEW.md §10 — maximize expectancy, not R:R ratio].

10000 simulations with `random.seed(mc_seed)` for reproducibility. Outputs: distribution of `max_drawdown`, `losing_streak_length`, and terminal equity → derive `p_ruin_X` as fraction of sims ending below `(1 - X)` of starting equity.

### Net expectancy with costs (SPEC-009 §S5.1, §S7; EXIT_ENGINE_REVIEW.md §6; hl_exit_engine_feedback.md §5)

Convert all costs from bps to R-units. Stop distance as fraction of entry: `stop_pct = k_atr * atr / entry`. 1 R = `stop_pct * entry`. Cost in R = `total_cost_bps / 10_000 / stop_pct`.

```
# cost components (all in bps unless noted)
entry_cost_bps   = entry_slip_bps + fee_bps
exit_win_bps     = target_slip_bps + fee_bps + avg_funding_bps
exit_loss_bps    = stop_slip_bps + fee_bps + avg_funding_bps
total_cost_bps   = entry_cost_bps + (win_rate * exit_win_bps + (1-win_rate) * exit_loss_bps)
cost_r           = total_cost_bps / 10_000 / stop_distance_pct
net_ev_r         = gross_ev_r - cost_r
```

[VERIFY: HL taker fee ~2.5 bps per side (confirm from venue docs). HL funding paid hourly: avg_funding_bps = hourly_rate_bps * expected_hold_hours. Confirm exact maintenance-margin formula for liquidation distance guard in Stories 02/06.]

### Walk-forward structure (SPEC-009 §S11)

Rolling-window expanding in-sample, fixed-length out-of-sample (non-overlapping). For each window: replay raw HL events via `ReplayRunner.replay(symbols, date_range, on_event_cb)` in `exchange_ts` order. Simulate entry + stop/target placement via `PaperSim.fill(order, l2_snapshot, oracle_px, mid_px)`. Track per-trade R-multiples using the stop distance from Stories 02/04. Apply `CostAdjustedExpectancy.compute()` to net out slippage, funding, and fees from the raw R-multiple.

The `on_event_cb` passed to `ReplayRunner` maintains a stateful `SimTradeEngine` (internal to `walk_forward.py`) that manages the in-flight trade lifecycle: ENTRY_PENDING → ACTIVE → CLOSED. This engine does NOT talk to Redis; all state is in-memory Python dicts for the duration of a window replay. It consumes `Candle` events to check trailing/time-stop conditions and `L2Book` events for stop/target simulation.

Slippage on stop-outs uses the exit bid (SHORT entry = ask sweep, stop = bid sweep). Slippage on target-exits uses the exit ask. `PaperSim.fill()` returns `PaperFillResult.slippage_bps` directly; this is fed into `CostAdjustedExpectancy`.

### Per-archetype study (EXIT_ENGINE_REVIEW.md §0; hl_exit_engine_feedback.md §5)

Research Question #0 (EXIT_ENGINE_REVIEW.md §0): measure stop/target/trailing/time-exit impact on expectancy by strategy type. `ArchetypeStudy.run()` accepts a flat list of `ArchetypeTradeRecord` from Story 01 MAE/MFE output. Groups by `(setup_type, exit_style)` and `(setup_type, exit_style, regime)` using the regime field from `hl:regime:current:{symbol}` (Story 231 RegimeClassifierAgent). Produces `ArchetypeMetrics.net_ev_r` per cell. Cells with fewer than `min_trades_for_gate` records are marked `n < min_trades_for_gate` in the report and excluded from gate evaluation.

Key findings reported (non-prescriptive — empirical):
- For `setup_type="trend"` + `regime="TRENDING"`: compare `stop_only` vs `trailing` net_ev_r.
- For `setup_type="mean_reversion"` + `regime="RANGE"`: compare `fixed_target` vs `time_exit` net_ev_r.
- Stop efficacy by regime: trend stops help trend strategies, can hurt mean-reversion [SPEC-009 §S3.1; Phase-1 principle #10; EXIT_ENGINE_REVIEW.md §3].

### Pre-live gate thresholds (SPEC-009 §S11)

Gate approves iff ALL three conditions hold:
1. `mc_result.p_ruin_20pct <= max_ruin_20pct` (default 0.05 = 5% ruin probability at 20% drawdown threshold).
2. `n_passing / n_valid_windows >= min_passing_windows_frac` (default 0.60) where a window passes iff `out_of_sample_metrics["net_ev_r"] > 0`.
3. `n_valid_windows >= min_windows` (default 3 non-skipped windows).

[VERIFY: thresholds are configurable in `ValidationConfig`; the specific defaults cited above are reasonable starting values but must be tuned against actual backtested data. Do not hardcode; read from config.]

### Failure-safe behavior (SPEC-009 §S9)

- Missing replay data files: `ReplayRunner._load_stream` already logs WARNING and returns `[]`; `WalkForwardRunner` propagates this by marking windows with `n_trades < min_trades_for_gate` as `skipped=True`. Gate fails if fewer than `min_windows` non-skipped windows exist (AC-09, AC-11).
- Story 01 MAE/MFE records unavailable (empty input to `ArchetypeStudy`): returns an `ArchetypeReport` with empty dicts and `n=0` for all keys; gate evaluates archetype report as "inconclusive" (does not block gate, logged as WARNING).
- MC simulation with `n_sims < 1` or `n_trades < 1`: raises `ValueError` immediately (AC-10).
- CLI exits 1 on gate rejection or any unhandled exception; structured error message to stderr.

### Relation to existing Polymarket Monte Carlo

`src/learner/monte_carlo_runner.py` operates on `contracts.TradeLog` + `contracts.TradeOutcome` — Polymarket-specific types. The new `src/validation/monte_carlo.py` must NOT import from `contracts/`; it takes plain `(win_rate, avg_win_r, avg_loss_r, risk_pct)` float parameters. No shared code between the two (track boundary rule).

---

## Test plan

### Unit: `tests/unit/test_hl_monte_carlo.py`
- `test_mc_positive_ev_system_survives`: win_rate=0.35, avg_win=3.0, avg_loss=1.0, risk_pct=0.01, n_trades=200, n_sims=10000 → `ev_per_trade_r > 0` and `p_ruin_50pct < 0.01` (AC-02)
- `test_mc_high_risk_pct_raises_ruin`: same win/loss R, risk_pct=0.05 → `p_ruin_50pct > 0.05` (AC-03)
- `test_mc_result_fields_finite`: all float fields are finite (AC-01)
- `test_mc_p_ruin_bounds`: all `p_ruin_*` values in [0.0, 1.0]
- `test_mc_invalid_params_raises`: n_sims=0 → ValueError; n_trades=0 → ValueError (AC-10)
- `test_mc_seed_reproducibility`: two calls with same seed return identical `MCResult`
- `test_mc_ev_formula`: verify `ev_per_trade_r = win_rate * avg_win_r - (1 - win_rate) * avg_loss_r` exactly

### Unit: `tests/unit/test_hl_cost_model_validation.py`
- `test_costs_reduce_ev`: net_ev_r < gross_ev_r when any cost > 0 (AC-04)
- `test_zero_costs_identity`: entry/stop/target/fee/funding all 0 → net_ev_r == gross_ev_r
- `test_net_ev_positive_flag`: net_ev_r=0.1 → net_ev_positive=True; net_ev_r=-0.01 → False
- `test_cost_r_units_formula`: verify bps-to-R conversion: cost_r = total_cost_bps / 10_000 / stop_distance_pct

### Unit: `tests/unit/test_hl_archetype_study.py`
- `test_archetype_grouping`: records with 3 different (setup_type, exit_style) keys produce 3 cells in `by_key`
- `test_archetype_regime_grouping`: records with 2 regimes produce cells in `by_regime`
- `test_archetype_empty_input`: `ArchetypeStudy.run([])` returns report with empty dicts
- `test_archetype_metrics_win_rate`: verify win_rate = count(r_multiple > 0) / n
- `test_archetype_avg_r_formula`: verify avg_r = mean of r_multiple values

### Unit: `tests/unit/test_hl_pre_live_gate.py`
- `test_gate_approves_passing_system`: mc_result with p_ruin_20pct=0.02, wf_results all net_ev_r>0 (4 windows) → approved=True (AC-11)
- `test_gate_rejects_high_ruin`: p_ruin_20pct=0.10 > 0.05 → approved=False, reason mentions ruin
- `test_gate_rejects_too_few_windows`: only 2 non-skipped windows < min_windows=3 → approved=False
- `test_gate_rejects_too_few_passing_windows`: 2/5 windows pass < 0.60 → approved=False
- `test_gate_reasons_non_empty_on_reject`: any rejection → `len(decision.reasons) >= 1`
- `test_gate_empty_archetype_warns_not_blocks`: archetype_report with empty dicts → gate still evaluates MC + WF normally

### Unit: `tests/unit/test_hl_walk_forward.py`
- `test_walk_forward_empty_data_returns_empty`: `ReplayRunner` with nonexistent data_dir → `run()` returns `[]` (AC-08)
- `test_walk_forward_skips_thin_windows`: inject mock replay with < 30 trades → window marked `skipped=True` (AC-09)
- `test_walk_forward_window_dates`: verify in-sample end + 1 = out-of-sample start for each window
- `test_walk_forward_metrics_keys`: each non-skipped window has all required keys in `out_of_sample_metrics`
- Use `fakeredis` NOT needed (no Redis); use `tmp_path` for `RunStore` DB path in CLI integration test; stub `ReplayRunner` with an in-memory event list via monkeypatch

---

## Do not touch

- `contracts/` — HL track boundary; new validation module must not import from it
- Polymarket agents/executor (any file in `src/agents/` that imports from `contracts/`)
- `src/learner/monte_carlo_runner.py` — existing Polymarket MC; different track, different types
- `src/execution/oms.py`, `src/agents/hl_executor_agent.py` — this story adds no live-execution changes
- `src/pre_trade/framework_gate.py` — blocking validator lift is the Phase-2 acceptance gate (Snag #36 fix), out of scope for Story 08

---

## Pre-conditions / notes

**Depends-on outputs consumed:**
- Story 01 must write `ArchetypeTradeRecord`-compatible fields (mae_r, mfe_r, r_multiple, exit_reason, setup_type, regime) to a queryable source (SQLite `hl_fills` table with MAE/MFE columns, or a separate analysis table). `ArchetypeStudy` reads from that source; the exact query is implemented in `walk_forward.py`'s report pipeline.
- Stories 02/03/04 must expose their stop/target parameter configs as a dict that `WalkForwardRunner.run(exit_config=...)` can accept to parameterise the sim engine — exact shape TBD by Story 04 output.

**Verified current state:**
- `ReplayRunner.replay(symbols, date_range, on_event_cb)` emits `Trade | L2Book | Candle | OI` domain events; bbo has no domain type and is skipped (confirmed from source).
- `PaperSim.fill(order, l2_snapshot, oracle_px, mid_px) -> PaperFillResult` — `order.side` takes `Side.LONG / Side.SHORT` only (confirmed; NOT BUY/SELL).
- `RunStore.start_run(config_dict, code_version, data_hash) -> int`; `end_run(run_id, metrics_dict, equity_csv_path, trade_ledger_csv_path=None)` — signatures confirmed from source.
- `GlobalConfig` has no `ValidationConfig` yet — must be added.
- `src/learner/monte_carlo_runner.py` imports `contracts.TradeLog` and `contracts.TradeOutcome` — cannot be reused from HL track.

**[VERIFY] items to resolve before hardcoding:**
- HL taker fee per side (currently assumed ~2.5 bps; confirm from HL venue docs / fee schedule).
- HL funding interval: reviewer confirmed hourly (8h rate divided by 8); verify exact formula for expected funding cost over a given hold duration.
- HL liquidation/maintenance-margin formula for liquidation-distance guard (relevant to Stories 02/06; referenced here only in the `WalkForwardConfig` comment).
- Monte Carlo ruin thresholds (`max_ruin_20pct=0.05`, `min_passing_windows_frac=0.60`): reasonable priors but must be calibrated against first backtested data before treating as hard gates.
- Minimum sample requirement for archetype cells (`min_trades_for_gate=30`): standard statistical floor but may need lifting for low-frequency archetypes.
