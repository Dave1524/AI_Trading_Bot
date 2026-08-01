# Brief: Strategy backtest harness — Phase 1 (shared foundation + Yahoo/OHLC pattern research)

**Spec:** N/A (capability-driven). **Date:** 2026-06-17 _(refreshed 2026-06-22 — verified against current code; added `hl_range_reversion`; tied first payload to crypto-at-HTF)_
**Epic:** 2-track backtest harness. This brief = **Track B** (research the pattern thesis on broad/deep OHLC). **Track A** (faithful HL-archive replay of the deployed bot) is briefed separately *after* Phase 1 lands.

> **Roadmap linkage (2026-06-22).** This is the **NOW keystone** on the [AI Trading Bot Roadmap](https://app.notion.com/p/3878d7681ede81b7aa79dec7bc34765b): the validation loop that lets every later decision be evidence-based. Its first real question is the user's HTF thesis — **"do the DoopieCash structural patterns (V-Reversal / Abrupte Ontsnapping / Onderbreking) survive at a higher timeframe, once the L2 gate is off?"** The harness is symbol/interval-agnostic; **the first real payload is `BTC-USD` and `ETH-USD` on `1d` and `1h`** (yfinance has deep daily + ~730d hourly for crypto). `SPY 1d` in AC1 is just an end-to-end smoke example, not the goal. The current 7 live setups are all 1m-tuned and fee-dominated (net-negative live); this answers whether the *structural edge* is real at a tradeable timeframe before any HTF live wiring.

> **Why this brief exists.** We want to "load a strategy and backtest it against real
> OHLC." Reconnaissance found we are **~70% there already**: `src/backtest/` holds
> `ReplayRunner`, `BacktestSimulator`, `WalkForwardRunner`, and `reports.py`. The gap is
> **three bridges**: (1) a strategy *adapter* so a registered `BaseStrategy` plugin drops
> into the sim, (2) wiring the **real risk + exit + fee pipeline** (all pure functions
> today) so results reflect net P&L, and (3) a **journal writer** so backtest trades land
> in `hl_trade_journal` and the *existing* scorecard / expectancy / EOD stack "just works"
> via a `variant` filter.
>
> **The data reality that shaped this:** every current strategy hard-gates on order-book
> imbalance (`l2_imbalance`) and most need funding/oracle px — **none of which exist in
> OHLC candles.** So Yahoo/`stock-data` data cannot test the strategies *as deployed*
> (that's Track A on HL archives). It *can* test the **price-action core** of the patterns
> on deep, broad history — provided we add a **price-action-only mode** that disables the
> microstructure gates. That is Phase 1's purpose: a real strategy-testing harness on real
> OHLC that answers "does the V-Reversal / range / breakout *idea* have edge?"

---

## Context — existing assets to REUSE (do not rebuild)

| Asset | Location | Reuse as |
|---|---|---|
| Event replay (heap-merge by `exchange_ts`) | `src/backtest/replay.py` (`ReplayRunner`) | Track A data source (Phase 2) |
| Feature engine, Redis-stubbed | `src/features/online.py` (`OnlineFeatureEngine`, `_NullRedisOps`) | Compute features offline from Candle events |
| Paper fills + fees + funding | `src/execution/paper_sim.py` (`PaperSim`) | Entry fill + fee/funding accounting |
| Equity-curve metrics | `src/backtest/reports.py` (`compute_metrics`) | Post-run Sharpe/Sortino/MaxDD/expectancy |
| Pure risk fns | `compute_stop_plan` (`src/exits/stop_engine.py`), `compute_target_plan` (`src/exits/target_planner.py`), `edge_vs_cost_reason` (`src/risk/hl_edge_vs_cost.py`), `no_trade_zone_reason` (`src/risk/hl_no_trade_zone.py`), `compute_size_from_stop` (`src/risk/hl_sizing.py`) | Call directly — no Redis |
| Exit math | `chandelier_level` (`src/exits/chandelier.py`) | Trail computation |
| Strategy registry + plugins | `src/strategy/registry.py`, `src/strategy/plugins/`, `src/strategy/base.py` (`BaseStrategy.on_bar(features)->Signal`) | Strategy under test, loaded by `setup_id` |
| Journal write + analysis SQL | `src/storage/journal_repo.py` (`insert_journal_entry`, `get_scorecard_rows`, `get_expectancy_by_setup`/`_by_regime`, `get_trade_series_by_setup_regime`), schema `src/storage/schema.py:247` (`hl_trade_journal`) | Persist + analyze backtest trades |
| R-series metrics | `src/dashboard_api/services/hl/scorecard_service.py` (`sharpe`, `sortino`, `max_drawdown`, `risk_score`) | Pure fns, importable |

**Do NOT** instantiate the live agents (`HLTAAgent`, `HLRiskAgent`, `HLExecutorAgent`) — they are Redis-coupled. The harness calls the **pure functions** above directly.

---

## Goal & non-goals

**Goal:** a CLI + library that loads a registered strategy by `setup_id`, replays it through the **full pipeline** (entry → risk gates → sizing → exit engine → fees) over **real OHLC** from the local `stock-data`/`yfinance` source, writes R-tagged trades to `hl_trade_journal` (`variant="bt_yahoo"`), and prints a metrics summary using the existing analysis stack.

**Non-goals (Phase 1):** HL-archive replay (Track A, Phase 2); multi-symbol portfolio/correlation heat (single-symbol runs first); parameter optimization / walk-forward UI (the existing `WalkForwardRunner` is available but wiring it is a follow-up); dashboard surfacing of backtest results.

---

## Acceptance criteria (each a testable behavior)

1. `python scripts/run_backtest.py --strategy <setup_id> --source yahoo --symbols SPY --start 2015-01-01 --end 2024-12-31 --interval 1d --capital 10000` runs end-to-end and prints a metrics summary (trades, win rate, expectancy, Sharpe, max DD, total R, net P&L).
2. A `BacktestDataSource` yields domain `Candle` events in ascending `exchange_ts`. `YahooDataSource` maps `yfinance` rows → `Candle` (one per bar) for a given symbol/interval/date-range.
3. With **price-action mode ON** (default for `--source yahoo`), strategies that gate on `l2_imbalance` / spread still emit entries: a `None` microstructure feature must **not** block a signal, and the imbalance confirmation is skipped.
4. With **price-action mode OFF** (the live default, flag absent), behavior is **byte-identical to live**: a `None` `l2_imbalance` blocks the entry exactly as today. (Regression: existing strategy unit tests unchanged and green.)
5. Exit triggers are **intrabar / OHLC-aware**: for a LONG, a protective stop fires when `bar.low <= stop_px` (fills at `stop_px`); a take-profit fires when `bar.high >= target_px` (fills at `target_px`). When both a stop and a TP fall inside the same bar's range, the **stop wins** (pessimistic). SHORT is mirrored.
6. Each closed backtest trade is written via `insert_journal_entry` with `variant="bt_yahoo"`, `r_unit = abs(entry_px - stop_px)`, side-adjusted `realized_R`, entry-time `regime`, and the strategy's `setup_id`. Live/shadow rows are untouched (unique key `(trade_id, variant)`).
7. After a run, `get_scorecard_rows(db, variant="bt_yahoo")` and `get_expectancy_by_setup(db)` return the backtest's rows, and `reports.compute_metrics` produces an equity-curve report — i.e. the existing analysis code consumes backtest output with no changes.
8. Time-dependent strategy logic is deterministic on event time: the snapshot's `updated_ts_ms` carries the **event's** `exchange_ts`, not wall-clock, so `hl_v_reversal` bar-bucketing and any staleness check behave reproducibly.

---

## Design decisions (LOCKED)

- **Full pipeline, not signals-only.** Run real risk gates + exit engine + fees; the whole point is net-of-cost answers (fees/exits dominate live P&L).
- **Reuse `hl_trade_journal` via a `variant` tag** (`bt_yahoo` here, `bt_archive` in Phase 2). Same DB (`data/hl_trading.db`). Live analysis tools filter `variant='live'`, so backtest rows never leak into EOD/daily; backtest reporting passes the bt variant explicitly.
- **Price-action mode = config toggle, default preserves live behavior.** Add a strategy/regime config knob (e.g. `require_microstructure_gates`, default `True`). When `False`: `RegimeFilter.volatility_lockout` ignores the (None) spread component, and each strategy's `l2_imbalance` confirmation is skipped / treated as pass. The live default path must be unchanged.
- **Yahoo bar = the engine's BASE timeframe unit.** Feed Yahoo bars to `OnlineFeatureEngine` as `Timeframe.M1` with **synthetic uniform timestamps** (`exchange_ts = base + i * 60_000`). `CandleAggregator` then derives the "5m"/"15m" features as **5-bar / 15-bar** aggregates of the base bar (on daily data: 5-day / 15-day structure). *Naming caveat:* on Yahoo, the `_5m`/`_15m` snapshot keys mean "5-bar"/"15-bar"; this cosmetic debt is accepted for Phase 1. (Alternative — extending the `Timeframe` enum to D1/H1 — is rejected as invasive and still requires remapping the `_5m`/`_15m` keys the strategies read.)
- **Intrabar OHLC exit resolution** is required (daily bars have wide ranges; close-only triggers would be wildly optimistic). New thin component resolves stop/TP/trail against each bar's high/low; `PaperSim` is still used for entry fill + fee/funding accounting.
- **Event-time snapshot stamping.** The pipeline overrides `snapshot["updated_ts_ms"]` with the triggering event's `exchange_ts` before calling the strategy (the engine stamps wall-clock today — `online.py:118`).
- **Single-symbol runs first.** Portfolio-level gates (family heat, concurrency, allocator active-set) are stubbed to permissive defaults; backtest state tracks one symbol's positions/PnL.

---

## Architecture / data flow

```
YahooDataSource ──Candle(M1, synthetic ts)──▶ OnlineFeatureEngine(_NullRedisOps)
                                                      │ get_snapshot() (+ event-time updated_ts_ms)
                                                      ▼
                                          StrategyAdapter(plugin.on_bar) ──Signal──▶
                                          RiskPipeline (pure fns; stubbed allocator/regime/positions)
                                                      │ approved → entry fill (PaperSim, fee)
                                                      ▼
                            per subsequent bar ─▶ BarExitResolver (stop/TP/chandelier/BE/time on OHLC)
                                                      │ on close → ClosedTrade
                                                      ▼
                                    journal_repo.insert_journal_entry(variant="bt_yahoo")
                                                      │
                                          reports.compute_metrics + journal_repo SQL → summary
```

**Stubs for live-coupled stages** (from recon; see `hl_risk_agent.py` gate order):
- Allocator active-set (`hl:allocator:current_config`) → fixed config: strategy-under-test active.
- Regime (`hl:regime:current`) → run `RegimeClassifier` offline on the feature stream (entry-time regime; for Yahoo, use `close` as `oracle_px` proxy, None-safe).
- Positions / realized PnL / daily-loss / exposure / heat / session-drawdown / anomaly deque → backtest-tracked state, reset per run.
- `mark_px` / entry & exit price basis → bar close (entry), resolved level (exits); funding → 0 when funding feature absent.

---

## Files to create

- `src/backtest/data_source.py` — `BacktestDataSource` protocol (yields domain events in `exchange_ts` order).
- `src/backtest/yahoo_source.py` — `YahooDataSource` (yfinance → `Candle`; interval map; date range; symbol).
- `src/backtest/strategy_adapter.py` — wraps a registered `BaseStrategy`; `on_bar(snapshot)->Signal | None`; fresh instance per run (strategy state must not leak across runs).
- `src/backtest/bar_exit_resolver.py` — intrabar high/low resolution of stop/TP/chandelier/breakeven/time-stop; pessimistic stop-before-TP.
- `src/backtest/pipeline_backtester.py` — orchestrates feature engine → adapter → risk pipeline → exit resolver → journal; produces equity curve + `SimResult`-compatible output.
- `src/backtest/journal_bridge.py` — `ClosedTrade` builder + `insert_journal_entry(variant=...)`; correct `r_unit`/`realized_R`/`mae_R`/`mfe_R` (intrabar excursion from OHLC).
- `scripts/run_backtest.py` — CLI (args: `--strategy --source --symbols --start --end --interval --capital [--variant] [--report]`).
- Co-located tests for each (see Test plan).

## Files to modify

- `src/strategy/regimes.py` (`RegimeFilter`) — None-safe `volatility_lockout` + honor `require_microstructure_gates`.
- Each strategy reading `l2_imbalance` (`trend.py`, `breakout.py`, `mean_reversion.py`, `plugins/v_reversal.py`, `plugins/abrupte_ontsnapping.py`, `plugins/onderbreking.py`, `plugins/hl_range_reversion.py`) — skip the imbalance confirmation when gates disabled. **All 7 registered setups gate on `l2_imbalance`** (`hl_range_reversion` added after the original brief; it uses `range_reversion_imbalance_min`). Prefer centralizing in a shared helper so each strategy calls one gate method rather than duplicating the toggle.
- `src/strategy/base.py` / strategy config plumbing — surface `require_microstructure_gates` (default `True`).

---

## New interfaces (sketches — implementer may refine)

```python
# src/backtest/data_source.py
class BacktestDataSource(Protocol):
    def events(self) -> Iterator[Candle | L2Book | OI]: ...   # ascending exchange_ts

# src/backtest/yahoo_source.py
class YahooDataSource:
    def __init__(self, symbol: str, start: str, end: str, interval: str = "1d") -> None: ...
    def events(self) -> Iterator[Candle]: ...   # Candle(M1, synthetic ts), trades=0

# src/backtest/bar_exit_resolver.py
@dataclass
class BarExit:
    exit_px: float
    exit_reason: str   # stop_hit | target_hit | runner_trail_stop | breakeven_stop | time_stop
def resolve_bar_exit(position, bar: Candle, plan) -> BarExit | None: ...

# src/backtest/pipeline_backtester.py
class PipelineBacktester:
    def __init__(self, *, config: dict, capital_usd: float, variant: str = "bt_yahoo") -> None: ...
    def run(self, strategy_id: str, source: BacktestDataSource) -> SimResult: ...
```

---

## Test plan (TDD — tests/unit/, fakeredis + tmp_path)

1. **YahooDataSource mapping** — mock a yfinance-shaped DataFrame → assert ordered `Candle` list with correct OHLCV + monotonic synthetic `exchange_ts`.
2. **BarExitResolver** (`it.each`): LONG stop fires on `bar.low <= stop` (fills at stop); LONG TP fires on `bar.high >= tp`; both-in-bar → stop wins; SHORT mirrored; no-touch bar → None.
3. **Price-action toggle** — strategy fixture with `l2_imbalance=None`: gates OFF → emits on price action; gates ON → returns None (regression). Assert live default (flag absent) === current behavior.
4. **Journal bridge** — `ClosedTrade` → row with `r_unit==abs(entry-stop)`, side-correct `realized_R`, `variant=="bt_yahoo"`; `get_scorecard_rows(variant="bt_yahoo")` reads it back; live rows untouched.
5. **Event-time stamping** — snapshot `updated_ts_ms` equals event `exchange_ts`; `hl_v_reversal` samples exactly one close per synthetic bar.
6. **End-to-end** — engineered V-shape candle fixture → `hl_v_reversal` (price-action variant) opens, stop/TP resolves intrabar, journal + equity deterministic.

Run via `make test-unit` (new files are `test_*` under `tests/unit/`; note `make test-hl -k` skips non-`test_hl_*` files — use `test-unit`).

---

## Calibration / retuning note (out of scope to *tune*, in scope to *enable*)

M1-perp thresholds (ADX 25, imbalance 0.05, descent/impulse=3, ATR-compression 0.90, **`time_stop_sec`**) will not transfer to daily/hourly bars. Phase 1 ships the harness with current defaults so the pipeline runs; a follow-up calibration pass tunes per timeframe. **`time_stop`** must be interpreted in **bar count**, not wall-clock seconds, for non-realtime sources — expose a bar-based time-stop in backtest config.

---

## Out of scope → Phase 2 (Track A, separate brief)

- `ArchiveDataSource` wrapping `ReplayRunner` over `data/raw/*.jsonl.gz` (BTC/ETH, ~12 wk; freshest archives may live on the VPS — sync TBD).
- Strategies run **as deployed** (microstructure gates ON; full L2/funding fidelity).
- Offline regime at entry-time vs live close-time (fixes known journal debt).
- Sanity cross-check: backtest of the live window ≈ what the live journal recorded.

---

## Pre-conditions / verified facts (recon, 2026-06-17)

- `Candle` (`src/domain/events.py:34`): `exchange_ts:int(ms)`, `market`, `timeframe`, OHLC `Money(float)`, `volume:float`, `trades:int`. Frozen.
- `BaseStrategy.on_bar(features: dict) -> Signal | None` (`src/strategy/base.py:80`); `Signal` (`base.py:40`) carries `setup_id`, `side` (`Side.LONG/SHORT` only), `confidence`, `stop_px`, `targets`, `management_profile`, `exchange_ts` (= `features["updated_ts_ms"]`).
- Strategies are **stateful** (`v_reversal._closes`, `breakout._atr_history`, `abrupte._break_record`) → pass a **fresh instance per run**.
- Feature groups: TA (ATR/EMA/ADX/BB/VWAP/volume/range) are **pure from candles**; microstructure (`l2_imbalance`, `spread_bps`, `ofi`, depth) and macro (`funding_rate`, `oracle_px`, `mark_px`, `open_interest`) need live L2/OI → **`None` on Yahoo**.
- Every strategy hard-gates on `l2_imbalance` confirmation → without the price-action toggle, **zero signals** on OHLC-only data.
- Paper fill today (`paper_sim.py`): entry at `mark_px` (= synthetic L2 at mark, zero slippage), entry/exit fee `taker_fee_*_bps` default 2.5 (≈5 bps round trip). Exit fills at trigger price.
- Journal schema `hl_trade_journal` (`schema.py:247`): unique `(trade_id, variant)`; `r_unit` = stop distance; `realized_R` GROSS; `regime` is close-time today (Phase 2 fixes to entry-time).
- Analysis fns accept a `variant` param (default `'live'`): `get_scorecard_rows`, `get_expectancy_by_setup`/`_by_regime`, `get_trade_series_by_setup_regime` (`journal_repo.py`).
