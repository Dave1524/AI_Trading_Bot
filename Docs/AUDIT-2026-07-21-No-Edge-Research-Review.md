# PolyScalper AI — No-Edge Research Audit

_Date: 2026-07-21_

_Scope: external review of the Hyperliquid strategy evidence, research statistics, proposed breadth roadmap, and relevant repository implementation._

_Status: recommendation only; no roadmap, configuration, or runtime behavior was changed by this audit._

---

## Executive verdict

**Do not proceed with the proposed `9 strategies × 4 timeframes × ~40 symbols → shadow everything → multi-position executor` roadmap.**

As scoped, it would create a large, well-instrumented result factory rather than independent evidence of edge. More correlated configurations and more reused history do not solve the underlying inference problem, and DSR cannot turn them into fresh information.

Recommended course:

1. Freeze new production infrastructure, allocator, Kelly-sizing, POC/value-area, and executor work.
2. Repair only the minimum research truth layer needed for a valid portfolio test.
3. Run one bounded, 20–30-hour falsification sprint on two mechanism-backed hypotheses:
   - a faithful published slow-trend portfolio;
   - properly delta-neutral funding/basis carry.
4. If neither clears a locked portfolio-level evidence and economic gate, park the project for 90 days.

The current chart-pattern program has not demonstrated edge. The code may remain useful as infrastructure and historical evidence, but the hypotheses have not earned another engineering quarter.

---

## 1. The state-of-play headline is numerically wrong

The review scratchpad summarized a trade as if 100% of the position exited at the final price. That ignores earlier ladder fills and transaction costs. Reconciliation against the canonical `hl_trade_journal.net_realized_R` series for the same 98-trade `bt_yahoo` run gives:

| Metric | State-of-play memo | Canonical journal |
|---|---:|---:|
| Total | +12.61R | **+5.86R net** |
| Best trade | +17.80R | **+13.83R net** |
| Second-best trade | +16.42R | **+10.65R net** |
| Drop best | −5.19R | **−7.97R** |
| Drop top two | −21.61R | **−18.63R** |
| Profit factor | not stated | **1.14** |
| Fee/slippage drag | presented as negligible | **2.33R; 28.4% of gross P&L** |

The third-largest result is a **+7.65R `end_of_data` forced mark**, not a completed strategy exit. The other 97 completed trades total **−1.79R net**.

The terminal mark belongs in a calendar marked-to-market equity series. It must not be treated as an IID completed trade in win-rate statistics, per-trade Sharpe, or the trade-shuffle ruin calculation.

The same scratchpad aggregation path produced the appendix totals for the other strategies. Those totals should be regenerated from canonical net journal fields before being used for any decision.

### Sizing correction

The memo also mixes shared/Polymarket sizing with the current Hyperliquid path. Current master uses:

- `risk_per_trade_pct: 0.01`;
- `max_leverage: 3.0`.

Source: [`config/defaults.yaml`](../config/defaults.yaml) and [`src/config/hl_runtime_defaults.py`](../src/config/hl_runtime_defaults.py).

The journal itself records `risk_pct=0.01`. With a 19.8% stop, full 1% stop risk needs approximately 5.05% of equity in notional, so the 3× ceiling does not bind.

The corrected +5.86R therefore corresponds to approximately +5.86% simple return on the $10,000 replay, or roughly **0.8% CAGR over seven years**. The result remains economically unattractive, but not for the reason stated in the memo.

---

## 2. What the evidence actually supports

The evidence supports four narrower conclusions:

1. **There is no demonstrated entry edge.** The completed-trade result is negative, the full result is highly concentrated, and uncertainty is large.
2. **The exit engine can retain part of a large trend.** That is evidence about implementation behavior, not evidence that the entry rule selects positive-expectancy trades.
3. **Fees are no longer universally fatal, but they are not solved.** A small cost per nominal R accumulated into 2.33R of drag and consumed 28.4% of gross P&L.
4. **The current research machinery is not yet capable of the proposed portfolio-level breadth test.** It needs a small correctness repair, not a production-scale expansion.

Calling the range-reversion result a canonical trend/tail edge after observing the winner is post-hoc narrative salvage. A rare runner can demonstrate convex exit geometry while the entry signal remains random or negative.

---

## 3. Answers to the review questions

### 3.1 Is 12bps a fundamental retail-systematic trap?

No. Twelve basis points impose a minimum gross edge per unit of turnover; they do not mathematically force daily trading.

The specific trap here is rare directional signals concentrated in one crypto risk factor. The correct quantity is independent breadth, not raw ticker count. Under an illustrative equal correlation of 0.85:

\[
N_{effective}=\frac{N}{1+(N-1)\rho}
\]

- 40 symbols provide approximately 1.17 independent units;
- 100 symbols provide approximately 1.18 independent units.

The classic time-series-momentum evidence used 58 liquid instruments spanning commodities, currencies, equity indices, and government bonds—not dozens of variants of crypto beta. See [Moskowitz, Ooi and Pedersen, “Time Series Momentum”](https://w4.stern.nyu.edu/facdir/lpederse/papers/TimeSeriesMomentum.pdf).

Non-Hyperliquid gold, silver, equities, and futures can test whether an implementation expresses a transferable mechanism. They cannot validate a deployable Hyperliquid edge: financing, sessions, gaps, contract rolls, costs, and tradability differ. Generality testing and deployability testing must remain separate.

### 3.2 Are 40 symbols one trial or 40 trials?

They form one portfolio hypothesis only when all of the following are fixed before seeing results:

- the point-in-time universe and eligibility rule;
- parameters and timeframe;
- portfolio weights and rebalancing rule;
- the global decision statistic;
- a prohibition on dropping, ranking, or reweighting symbols based on their results.

If individual symbol results influence inclusion or weighting, additional research degrees of freedom have been created. Symbols are neither 40 fully independent trials nor free data.

The repository's current experiment registry is not sufficient for this distinction:

- configuration identity hashes only `params`; code revision is stored but is not part of identity;
- rerunning the same parameters after a material implementation or execution-model fix can return the stale existing row;
- population discipline remains manual, so unlogged human and machine trials leave DSR optimistically biased.

See [`src/research/experiment_registry.py`](../src/research/experiment_registry.py) and [Snag #61](DOC-010-Snag_List.md).

Use two separate concepts:

- a raw run ledger containing every evaluated cell;
- a pre-registered `hypothesis_id` representing the one global portfolio verdict.

The multiple-testing correction must cover every strategy family, timeframe, universe change, abandoned variant, and result-driven decision—not merely the rows that survived into the registry. The [Deflated Sharpe Ratio](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2460551) is useful, but it is a correction rather than forgiveness for adaptive search.

### 3.3 Is per-trade Sharpe the wrong gate?

Yes, because the observation unit is wrong—not because Sharpe inherently penalizes positive skew.

Trades have irregular durations, overlap across symbols, use different capital, and cluster in the same market regimes. The primary series should be **calendar-aligned daily marked-to-market portfolio returns**, net of fees, slippage, and funding.

The decision report should include:

- annual return, volatility, and Sharpe;
- dependence-aware or block-bootstrap confidence intervals;
- max drawdown and expected shortfall;
- leave-one-symbol-cluster and leave-one-trend-episode sensitivity;
- contribution concentration from the largest events;
- DSR or a dependence-aware family test across the full candidate family.

Sortino, Omega, and profit factor may be useful diagnostics, but substituting one because it flatters positive skew does not create missing evidence.

The current ruin simulation uniformly permutes the same observed trades. Every simulated path therefore contains every rare winner exactly once while temporal and regime clustering are destroyed. It assesses sequencing conditional on the observed payout set; it cannot estimate the risk that the tail winners do not recur. See [`src/research/promotion_gate.py`](../src/research/promotion_gate.py).

### 3.4 Should the chart-pattern class continue?

**Retire the seven discretionary-pattern strategies from active R&D.** Preserve their code and evidence, but do not build the POC/value-area replacement. It remains price geometry with additional researcher degrees of freedom and no identified economic mechanism.

Allow one clean trend hypothesis. The existing EWMAC implementation is not a faithful reference trend portfolio:

- it thresholds the normalized crossover into sparse entries;
- it adds an ATR stop;
- it routes positions through a 30/30/40 take-profit ladder.

See [`src/strategy/plugins/ewmac.py`](../src/strategy/plugins/ewmac.py) and [`src/exits/default_management_profiles.py`](../src/exits/default_management_profiles.py). It may work as its own hypothesis, but it cannot borrow the evidence base of continuous, volatility-targeted trend portfolios. Reproduce one published reference without tuning.

Treat funding carry as untested rather than failed, but redesign the hypothesis. The current plugin holds one naked perp side. Directional price risk can dominate the funding collected, so this is not delta-neutral carry. See [`src/strategy/plugins/funding_carry.py`](../src/strategy/plugins/funding_carry.py).

There is also a funding-unit contradiction:

- the live feed describes predicted and realized hourly funding;
- domain comments, the strategy plugin, and backtest code describe the snapshot as a per-eight-hour rate.

Hyperliquid applies an eight-hour formula but pays one-eighth of that rate hourly. See the [official Hyperliquid funding documentation](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding). Resolve the API rate convention before conducting a carry study.

The right first artifact is an opportunity study covering both hedge legs, basis movement, all fees, collateral, borrow, liquidation/ADL, and venue risk. Hourly funding observations are persistent; independent funding episodes, not hourly rows, are the relevant evidence units.

### 3.5 How should breadth be sized?

Do not build or size 1,400 exchange positions. A research configuration is not an independent risk position.

Maintain virtual sleeves keyed by strategy, symbol, and timeframe for attribution. Aggregate their desired exposures into one net target per underlying before execution. Ten BTC strategies remain one BTC risk factor; opposing sleeves cancel economically and should not create hidden gross exposure and turnover at the venue.

If a candidate eventually passes, conservative initial paper guardrails are:

- equal stop-risk or inverse-volatility within a risk cluster;
- approximately 0.10–0.25% equity risk per sleeve;
- no more than 0.50% aggregate risk per underlying;
- no more than 1% across the crypto cluster;
- approximately 1.5–2% total open stop-risk heat;
- roughly 4–8 genuinely independent risk units.

These are starting safety constraints under the 3% daily loss cap and 5% circuit breaker, not learned optimal weights. Do not use Kelly or expected-return optimization until stable expectancy estimates exist.

### 3.6 Is the one-trade dependency disqualifying?

It is not literally zero information, and “effective sample size of one” is not technically correct. A leave-one-out sign flip measures influence and concentration rather than effective sample size.

The result is nevertheless non-promotable. It cannot distinguish repeatable convexity from luck, especially when the corrected completed-trade series is negative and the terminal forced mark is material.

Evidence that would change this conclusion:

- unchanged parameters and a point-in-time universe;
- an untouched temporal and asset-cluster holdout;
- several independent payout episodes;
- a positive result after removing the best episode;
- no single symbol or market event controlling the portfolio's sign.

### 3.7 What is being missed from inside the project?

The project is using engineering sophistication to compensate for a weak hypothesis-development process.

Approximately 4,300 tests demonstrate that specified software behaviors are enforced. They did not prevent:

- the headline audit artifact from using the wrong P&L definition;
- incomplete experiment accounting;
- a terminal mark from being treated like a completed trade;
- synthetic timestamps from undermining concurrent portfolio analysis;
- a naked directional position from being labelled carry.

The Yahoo and HL research sources deliberately replace real bar dates with synthetic one-minute timestamps. That may preserve bar order for a single-symbol strategy replay, but it destroys cross-symbol calendar alignment, holidays, gaps, concurrent exposure, correlation, and portfolio drawdown. The source calls this cosmetic debt; it becomes material as soon as breadth is the research question. See [`src/backtest/yahoo_source.py`](../src/backtest/yahoo_source.py) and [`src/backtest/hl_source.py`](../src/backtest/hl_source.py).

Stale causal framing also remains in configuration comments: the structural target is described as aiming at a “real level instead of an arithmetic multiple price never reaches,” even though the subsequent MFE analysis refuted target placement as the cause. See [`config/defaults.yaml`](../config/defaults.yaml). This primes future reviewers and agents toward the already-refuted diagnosis.

The research substrate needs a minimal correctness repair. That does not justify another infrastructure quarter.

---

## 4. Recommended bounded escape plan

### Step 1 — Repair the truth layer (maximum one weekend)

1. Regenerate all strategy summaries from canonical `net_realized_R` and `net_pnl_usd` fields.
2. Preserve actual exchange/calendar timestamps in a research-only portfolio evaluator.
3. Separate completed exits from `end_of_data` terminal marks.
4. Extend experiment identity with:
   - hypothesis ID;
   - code revision;
   - execution-model version;
   - data snapshot and window;
   - point-in-time universe;
   - portfolio-construction rule.
5. Log a candidate before revealing its result.

Do not modify the production executor for this work.

### Step 2 — Lock two hypotheses

**Hypothesis A: faithful slow trend**

- reproduce a published reference implementation rather than tuning the current hybrid;
- use continuous volatility-targeted exposure and a fixed parameter set;
- evaluate one portfolio at the daily calendar-return level;
- use a survivorship-safe, point-in-time universe;
- treat non-deployable macro data as an implementation/generality check, not Hyperliquid promotion evidence.

**Hypothesis B: delta-neutral funding/basis carry**

- hedge directional delta with spot or a second perp;
- model both legs, basis changes, all costs, collateral usage, and operational risks;
- define independent funding episodes and entry/exit rules before inspecting outcomes;
- perform an opportunity study before building another strategy plugin or live path.

### Step 3 — Apply portfolio-level gates

Before opening the holdout, define both statistical and economic rejection criteria. At minimum require:

- positive net calendar portfolio returns on untouched data;
- dependence-aware uncertainty or block resampling;
- multiple-testing correction across the complete candidate family;
- survival after removing the best symbol and best market episode;
- no single event controlling the sign;
- an annual return/capital-efficiency level high enough to justify venue, operational, and development risk.

No alternative metric can rescue a strategy that lacks enough independent regimes to estimate its tail.

### Step 4 — Enforce the stop rule

- **Neither hypothesis passes:** archive the effort for 90 days.
- **One hypothesis passes:** shadow only that candidate using virtual sleeves and underlying-level netting.
- Use shadowing to validate signal, execution, cost, and attribution concordance—not as quick statistical proof of edge.
- Consider executor changes only after offline evidence and shadow concordance both pass.

---

## 5. Explicitly rejected next steps

Until a locked portfolio hypothesis passes, do not:

- run a 1,400-cell strategy/timeframe/symbol sweep;
- build POC/value-area replacements for the chart-pattern family;
- add entry indicators or ML overlays;
- expand the allocator or enable Kelly sizing;
- build a `(symbol, strategy, timeframe)` exchange-position executor;
- treat more crypto tickers as independent breadth;
- use non-tradeable Yahoo instruments as Hyperliquid promotion evidence;
- reinterpret another isolated large winner as a mechanism after seeing it.

---

## Final recommendation

The way out of no-edge hell is not more configurations. It is a narrow economic hypothesis, a valid observation unit, honest trial accounting, and a precommitted stopping rule.

PolyScalper currently has a substantial research and execution platform, but no strategy has yet earned the right to turn that platform into a larger live system. The next code must be earned by evidence—not used to postpone the edge decision.
