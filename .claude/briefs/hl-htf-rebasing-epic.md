# Epic — HTF re-basing: finish the "NEXT" roadmap block (A + B + prune)

> **What this brief finishes.** The `DOC-004` *NEXT — HTF re-basing* section in full:
> **(A)** re-base the existing DoopieCash/structural setups off 1m onto a fee-surviving higher
> timeframe and run them live there; **(B)** add the two net-new HTF edges (EWMAC + Funding Carry);
> **prune** the live book of setups that survive fees at no timeframe. It is an **epic**: five
> sequenced phases, each independently shippable behind its own gate. A1 is the keystone — nothing
> in (A) or (B) reaches live without it. Promote each phase to its own `/implement` brief as it
> comes up, or implement straight from the phase sections here.

## Why (context) — read first

The live 1m book is fee-dominated: gross move captured per trade (~1.8–2.0 bps) sits **below** the
~12 bps round-trip cost (5 bps taker + ~7 bps slippage). No amount of sizing flips the sign — only a
**bigger gross move per trade** does, and the cheapest source of a bigger gross move is a **longer
holding horizon**. That is the entire thesis of the NEXT block: lift the *same, already-built and
tested* pattern logic off 1m onto 15m/1h/4h where the move can clear cost.

The **enabling work is already shipped** (do not redo it — confirm and build on it):

- **L2-imbalance gate is relaxable** — `BaseStrategy.imbalance_confirms(...)` + the
  `require_microstructure_gates` toggle (also honored by `RegimeFilter.volatility_lockout`), default
  ON=live, OFF=backtest. This is what lets OHLC-only data emit signals. (`c1ecd37`)
- **Interval-aware ATR stop sizing + round-trip-cost floor** — `src/exits/stop_engine.py` now floors
  `min_stop_distance` at `max(min_atr_pct, min_stop_cost_mult × round_trip_bps)` and overlays
  per-interval stop params via `bar_interval` + `stop_params_by_interval`. Fixed both live 1m
  fee-bleed AND HTF Sharpe inflation (BTC 1d Sharpe 7–12 → 0.39 plausible). (`16e4ffc`)
- **Timeframe Config Mapper** — `src/strategy/timeframe_params.py`
  (`resolve_timeframe_params(config, setup_id)`): a pure per-interval × per-setup overlay, live 1m =
  no-op identity. First consumers wired in `hl_abrupte_ontsnapping` (ATR-fraction retest band +
  per-interval `rel_volume_min`). (`16e4ffc`)
- **Backtest harness Phase 1 / Track B (Yahoo OHLC)** — `PipelineBacktester` replays a registered
  strategy through the **real** risk + exit + fee pipeline over yfinance OHLC, writes R-tagged
  trades to `hl_trade_journal` (`variant=bt_*`), reports net-of-cost metrics. Honest cost model
  (`taker_fee_bps` + `slippage_bps`, research preset = 12 bps round trip). (`c1ecd37`, `bf8a361`)
- **One validation already run** — `hl_trend_continuation` 15m/1h/1d go/no-go = **NO-GO** (positive
  in the bull window but Sharpe 4–5 = flattery, 1d-2022 bear net-negative). Stays paused. The
  *method* (honest-cost multi-regime go/no-go) is the template for A2. (`bf8a361`)

**What is NOT done** (this epic): no strategy actually *runs live on a HTF*; the engine still
evaluates every strategy at 1m cadence off one flat snapshot; the three positive-at-1d calibration
candidates are untuned/unvalidated/undeployed; 4h isn't aggregated; EWMAC and Funding Carry don't
exist; no formal prune pass.

## The precise finding (VERIFIED against code — confirm, do not re-derive)

- **The engine already aggregates HTF bars + per-timeframe TA.** `OnlineFeatureEngine`
  (`src/features/online.py`) routes every 1m `Candle` through `CandleAggregator.on_1m_close`, which
  emits **closed 5m/15m/1h bars** (`_on_bar_close` updates that timeframe's TA and persists the bar
  to `hl:closed_candles:{symbol}:{tf}`). **4h is NOT in the set** — adding it is an aggregator
  timeframe addition, not a new pipeline.
- **But strategies fire at 1m cadence off ONE flat snapshot.** `HLTAAgent.run_cycle`
  (`src/agents/hl_ta_agent.py:117-142`) reads `hl:features:{symbol}:latest`, change-detects on
  `updated_ts_ms`, and calls `_evaluate_strategies` → `strat.on_bar(features)` for **every** enabled
  strategy **every time the 1m snapshot updates**. There is no per-timeframe trigger and no
  per-timeframe feature routing. **This is the (A) keystone gap.**
- **`StrategyMeta` has no timeframe.** (`src/strategy/meta.py:45-52`) — `setup_id`, `display_name`,
  `family`, `valid_regimes`, `capital_pct`, `management_profile_key`, `venues`, `symbols`. A strategy
  cannot declare "I trade the 1h bar." Adding `bar_interval` (default `"1m"`) to the meta is the
  declaration seam — symmetric with the stop engine's `bar_interval` and the timeframe_params key, so
  no second interval source is invented.
- **The strategy stop/target HINT path is interval-agnostic and already wired.**
  `Signal.stop_px`/`Signal.targets` → `apply_stop_hint`/`apply_targets_hint` → risk agent. The
  interval-aware stop floor already applies. So once a strategy is *triggered* on a HTF bar with HTF
  features, the exit/fee stack is already correct (that was `16e4ffc`'s point).
- **Funding is half-present.** `normalize.py:120-140` reads `funding` off the asset ctx into
  `funding_rate`, and `snapshot_views.py:107` surfaces it as `funding_rate` in the feature snapshot.
  There is **no funding-history / predicted-funding feed and no cumulative-carry accumulation** — the
  Funding Carry sleeve (B) needs that ingestion; EWMAC (B) needs nothing new (pure price).
- **Config seams (HL-isolated).** Strategy/exit knobs live in the HL risk **dict** — BOTH
  `src/risk/hl_default_risk_config.py` AND `scripts/run_hl.py` (must not drift). Exit knobs:
  `hyperliquid.exits.{stop_engine,target_planner}` in `config/defaults.yaml`. `timeframe_params`
  overlay rides the strategy config. **Never** `config/hyperliquid.yaml` (drops unknown keys).
- **Track boundary.** Everything here is HL-only (`src/domain/`, `src/strategy/`, `src/exits/`,
  `src/risk/hl_*`, `src/features/`, `src/agents/hl_*`, `src/backtest/`). Zero Polymarket / `contracts`
  imports; zero change to shared `config.risk.*`.

---

## Phase A1 — HTF run loop (engine substrate) — **KEYSTONE, do first**

**Goal.** Let a strategy declare a bar interval and have the live engine evaluate it **only on that
interval's bar close**, against **that interval's features** — while the 1m path stays
byte-identical for any strategy still on `bar_interval="1m"`.

**Approach (WHAT — implementer owns code).**
- **Declare.** Add `bar_interval: str = "1m"` to `StrategyMeta` (`src/strategy/meta.py`). Validate
  against the aggregator's known set. This is the single source of a strategy's timeframe.
- **Aggregate 4h.** Add the 4h (H4) timeframe to `CandleAggregator` (`src/market_data/candles.py`)
  and the `_on_bar_close` / `_write_closed_candle` routing in `src/features/online.py` so a closed 4h
  bar updates 4h TA and persists to `hl:closed_candles:{symbol}:4h`. 15m/1h already exist.
- **Route HTF features.** Decide the snapshot shape (pick one, justify in the PR):
  *(preferred)* publish a **per-interval snapshot** `hl:features:{symbol}:{interval}:latest` written
  by `OnlineFeatureEngine` on that interval's bar close, carrying the same feature keys computed off
  that timeframe's TA/range/volume — so a strategy reads generic keys (`adx`, `rel_volume`,
  `range_*`) and gets HTF values without per-strategy rewrites; OR namespace HTF keys inside the one
  snapshot. The per-interval snapshot is cleaner (mirrors `hl:closed_candles:{sym}:{tf}`) and keeps
  `:latest` 1m byte-identical.
- **Trigger per interval.** In `HLTAAgent`, group enabled strategies by `meta.bar_interval`, and for
  each (symbol, interval) read that interval's snapshot, change-detect on its `updated_ts_ms`, and
  evaluate only the strategies bound to that interval. The existing 1m group is the unchanged default
  path (regression-guard it). Feedback-threshold / open-side reads stay per-symbol.
- **Plumb interval into the exit stack.** The risk/exit path already keys on `bar_interval`
  (`16e4ffc`); ensure the per-interval evaluation passes the strategy's interval through so the
  interval-aware stop floor + `stop_params_by_interval` + `timeframe_params` resolve to the HTF row,
  not 1m. (Mostly verify — the seams exist.)

**TDD (co-located `tests/unit/test_hl_*.py`).**
- A 1h-bound strategy evaluates **once per 1h** bar close, not 60× per hour (change-detect on the 1h
  snapshot ts). A 1m strategy is unaffected (regression: identical call count + signals).
- 4h closed bar emits from twelve 5m closes / aggregator parity with the existing 1h test.
- HTF strategy reads HTF `adx`/`range_*` (per-interval snapshot wired), and its resolved stop uses
  the interval's `stop_params_by_interval` row + `timeframe_params` override.
- `make test-hl` + `make test-unit` + **`make test`** (the per-interval routing touches the
  integration e2e) + `make lint`.

**Exit criteria.** A strategy with `meta.bar_interval="1h"` runs live on the 1h bar with 1h features
and the 1h-floored stop; all 1m strategies byte-identical. Ship behind no behavior change (no
strategy is *on* a HTF yet — A1 only makes it *possible*).

---

## Phase A2 — Per-timeframe calibration + go/no-go (research, no deploy)

**Goal.** Decide, with the honest-cost harness, the winning timeframe (if any) for each of the three
Phase-1 calibration candidates, and fix the two known HTF strategy-geometry bugs so they are
*testable*.

**Candidates (from the Phase-1 exercise — adequate N, positive 1d expectancy):**
`hl_range_reversion`, `hl_onderbreking`, `hl_v_reversal` (v_reversal split at 1h). `trend_continuation`
is already **NO-GO**; `hl_abrupte_ontsnapping` is a *prune* candidate unless it turns positive once
testable.

**Approach.**
- **Fix `hl_range_reversion` HTF stop-hint geometry** (the open follow-up). The `range_low ± buffer`
  hint is on the wrong side for SHORT at daily bars (session range adapts slower than the day's
  move), spamming warnings and falling back to the ATR planner. Make the hint side-correct and
  interval-aware (anchor to the side-relevant structural level for the entry side), or drop the hint
  at HTF and rely on the interval-aware ATR plan. Decide via the harness.
- **Make `hl_abrupte_ontsnapping` testable** (already half-done in `16e4ffc`: ATR-fraction retest
  band). Confirm it fires >0 trades at 1h/1d; if still net-negative after that, it is a prune, not a
  calibration, candidate.
- **Per-timeframe retune via `timeframe_params`.** For each candidate, sweep its thresholds (ADX/ATR
  regime gates, retest bands, rel-volume mins, lookbacks) **per interval** through the
  `timeframe_params` overlay — never hardcode a per-interval constant (the `16e4ffc` lesson: the
  brief's recommended `rel_volume_min=2.2` *starved* the daily setup; 1.8 was right). Tune on BTC,
  **validate out-of-sample on ETH** (and vice versa).
- **Honest-cost multi-regime go/no-go** (the `bf8a361` template). Net-of-12bps. A candidate is GO
  only if it clears: (1) **plausible Sharpe** (<~3 — Sharpe 4+ = directional flattery / tiny-sizing
  inflation, reject); (2) **regime robustness** — not net-negative in the only reachable bear proxy
  (1d 2022; remember yfinance 1h/15m are capped at 730 days so 2022 is **1d-only**); (3) positive net
  **dollars** after cost, not just R. Record the verdict + winning interval in `DOC-004` per
  candidate.

**Caveats to honor (don't relitigate).** 1h yfinance window is ~1yr and bull-flattered → a 1h GO is
*provisional* pending Phase-2/Track-A HL-archive replay (separate epic). Tiny-sizing Sharpe inflation
is mitigated by the cost floor but still cross-check position sizes are realistic.

**Exit criteria.** A written GO/NO-GO + winning `bar_interval` for each of the three candidates;
`hl_range_reversion` stop geometry fixed; `hl_abrupte_ontsnapping` either testable-and-kept or flagged
prune. Research-only — `variant=bt_*`, isolated from `variant='live'`. No deploy.

---

## Phase A3 — Live HTF deploy of the GO candidates

**Goal.** Run each A2-GO candidate live on its winning timeframe.

**Approach.**
- Set `meta.bar_interval` to the winning interval on each GO strategy; commit its per-interval
  `timeframe_params` row into BOTH HL config homes.
- Let the **allocator** govern it (it already lowers `capital_pct`; the registry plumbs the
  override). Confirm the regime rules admit the strategy at its interval.
- **Paper soak** before trusting: track per-strategy net $/trade, gross bps captured/trade vs the 12
  bps round-trip cost, target-hit rate, hold-time distribution (should lengthen to the bar interval).
  Compare against the strategy's A2 backtest expectation — a live/backtest divergence is the signal
  that the live HTF feature routing (A1) or fees differ from the sim.

**Deploy.** VPS `root@138.201.88.30`, `/root/AI_Trading_Bot`, `venv/`, systemd `hl-trading-bot`
(**no docker rebuild for the engine**): `git pull` + `systemctl restart hl-trading-bot` (rides ~30s
lock-TTL backoff). Allow the HTF warmup (e.g. 60× the bar interval for range levels) — until then the
strategy is silent (expected). Only restart `hl-dashboard-api` if an API/replay surface changed.

**Exit criteria.** Each GO candidate emits live on its HTF bar, sized by the interval-aware stop,
governed by the allocator; paper soak shows hold times at the bar interval and net $/trade tracking
the backtest. NO-GO candidates stay paused/1m.

---

## Phase P — Prune the live book

**Goal.** Retire every setup that survives fees at **no** timeframe.

**Approach.** With A2 verdicts + the existing `hl_trend_continuation` NO-GO, run each *currently
live/paused* setup through the honest-cost harness at 1m/15m/1h/1d. A setup that is net-negative
after 12 bps at every interval is **pruned**: disable it in the registry/config (the
`trend_continuation` pause `ec173e7` is the precedent), log the verdict + evidence in `DOC-004`, and
remove it from the allocator's known-setups pool so the book reflects reality. Keep the code (cheap
to re-enable if Track-A archives change the verdict) but mark it dormant.

**Exit criteria.** The live book contains only fee-surviving setups; each retirement has a recorded
multi-timeframe net-of-cost verdict. `_ALL_KNOWN_SETUPS` / allocator pool updated.

---

## Phase B — HTF Pivot: EWMAC + Funding Carry (net-new edges)

> Gated on (A): only worth building net-new HTF edges once the substrate (A1) and the re-base method
> (A2/A3) are proven. EWMAC and Funding Carry are the canonical fee-surviving systematic-futures
> edges (slow trend + carry), naturally HTF, naturally cheap per unit of gross move.

### B1 — EWMAC (exponentially-weighted moving-average crossover trend)

**What.** A new strategy plugin: signal = a normalized fast-minus-slow EWMA crossover (the classic
multi-speed EWMAC forecast, e.g. 16/64 and/or 32/128), scaled by recent vol (ATR), long when the fast
EWMA leads, short when it lags. Pure price → **needs nothing new** beyond A1; runs straight through the
existing OHLC backtest harness and the live HTF run loop. Bidirectional (the live book is long-biased;
EWMAC supplies the missing short leg cleanly).

**Approach.** Subclass `BaseStrategy`, declare `StrategyMeta` with `family="trend"`,
`bar_interval` = the A2-proven trend horizon (likely 4h/1d), regimes = TRENDING (+ maybe RANGE-short
via the forecast sign). Emit `Signal` with an interval-aware ATR stop hint. Register in
`strategy.plugins`. Validate with the **same honest-cost multi-regime go/no-go as A2** before any
deploy — EWMAC's whole reputation is regime-robustness, so the 1d-2022 bear proxy is the key test.

### B2 — Funding Carry

**What.** A carry strategy: hold the side that is **paid** funding (short when funding is positive /
longs pay shorts, long when negative), sized by the carry magnitude net of cost, only when carry
clears the round-trip fee over the expected hold. Slow horizon (funding accrues hourly on HL).

**Approach (needs a data feed first).**
- **Funding-history ingestion** — the missing piece. Only spot `funding_rate` is in the snapshot
  (`normalize.py`). Add a feed for **predicted + cumulative funding** from the HL info endpoint
  (`predictedFundings` / `fundingHistory`), persisted to a Redis key (e.g.
  `hl:funding:{symbol}:history` / `:predicted`) and surfaced into the feature snapshot. This is a
  small pipeline addition in `src/venues/hyperliquid/` + `src/features/`.
- **Carry strategy plugin** — subclass `BaseStrategy`, `family="carry"`, slow `bar_interval`, signal
  from the funding sign/magnitude with a cost-clearing threshold. Backtest needs funding in the
  replay source (extend `PipelineBacktester` to charge/credit funding over the hold — the journal
  already models a `funding` ledger kind in `hl_performance_models.py`, so the accounting shape
  exists).
- Validate net-of-cost (funding edge is small per unit time — the go/no-go bar is whether accrued
  carry > round-trip cost over realistic holds), deploy gated like A3.

**Exit criteria (B).** EWMAC and Funding Carry each: registered plugin, harness-validated
net-of-cost multi-regime GO, paper-soaked live on their HTF interval, governed by the allocator.
Funding ingestion live and feeding both the carry strategy and the journal's funding accounting.

---

## Sequencing & gates

```
A1 (substrate) ──► A2 (calibrate+go/no-go) ──► A3 (deploy GO) ──► P (prune) ──► B1 (EWMAC) ──► B2 (Carry)
   keystone          research, no deploy         paper soak       book hygiene    net-new        net-new
```

Each arrow is a gate: do not start the next phase until the prior phase's exit criteria are met and
recorded in `DOC-004`. A2 is allowed to NO-GO every candidate — in which case (A) collapses into P
(prune) and the value shifts to B. Promote each phase to its own `/implement` brief at start.

## Cross-cutting rules (every phase)

- **HL-isolated.** No `contracts` import, no Polymarket/shared `config.risk.*` change. Regression-guard
  Polymarket + live 1m on every phase.
- **Both config homes.** Any HL risk/strategy knob → `src/risk/hl_default_risk_config.py` AND
  `scripts/run_hl.py` (must not drift). `timeframe_params` rows ride the strategy config.
- **`make test` (full) before any `/finish`** — the per-interval routing (A1) and exit changes touch
  the integration e2e in `tests/integration/`, which `make test-hl`/`make test-unit` miss.
- **Research isolation.** All backtest trades `variant=bt_*`, never mixed with `variant='live'` in any
  metric. Honest cost = 12 bps round trip (taker + slippage).
- **Failure-safe.** Every HTF branch falls back to the existing path on warmup/absent features; a
  strategy with no `bar_interval` is 1m by default. No new way to bypass risk/breakers.

## References

- Roadmap source: `DOC-004` *NEXT — HTF re-basing*; this epic finishes it.
- Shipped substrate: `16e4ffc` (interval stops + timeframe_params), `c1ecd37` (harness + micro gate
  toggle), `bf8a361` (honest-cost + trend_continuation NO-GO template), `ec173e7` (pause precedent).
- Key files: `src/features/online.py` (HTF aggregation + snapshot), `src/market_data/candles.py`
  (`CandleAggregator` — add 4h), `src/agents/hl_ta_agent.py:117-142` (per-1m eval loop — make
  per-interval), `src/strategy/meta.py:45-52` (add `bar_interval`), `src/strategy/timeframe_params.py`
  (per-interval overlay), `src/exits/stop_engine.py` (interval floor — verify HTF plumbing),
  `src/backtest/pipeline_backtester.py` + `scripts/run_backtest.py` (harness + funding extension for
  B2), `src/venues/hyperliquid/normalize.py:120-140` (funding_rate — extend for funding history),
  `src/risk/hl_default_risk_config.py` + `scripts/run_hl.py` (both config homes).
- Phase-brief template + style: `.claude/briefs/hl-structural-r-phase1-structural-stops-targets.md`.
- Memory: `project_north_star_ai_allocator`, `project_backtest_harness_epic`,
  `project_hl_no_trade_zone_entry_gap`, `project_doopiecash_structural_features`.
</content>
</invoke>
