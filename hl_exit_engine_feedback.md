# Expert Review: Hyperliquid Exit Engine & Risk Management Spec

**Reviewer Profile**: 15-year veteran quantitative trader and risk manager from the Medallion Fund under James Simons. Specialized in systematic trading, volatility-normalized risk, portfolio construction, and execution in high-leverage environments.

## Overall Assessment

This is a **strong, professional-grade spec**. It correctly identifies the core gap—no per-trade protective stops or targets on Hyperliquid perps, leaving leveraged 24/7 exposure naked except for a blunt session drawdown guard—and proposes the right cure: ground everything in documented principles before writing code. 

Starting with Phase 1 research synthesis and insisting on citations + formulas is exactly how a serious quant shop operates. The design tenets (HL-first, 100% rule-based/explainable, integrate with sizing, failure-safe) are sound and will close Snag #36 cleanly while making the system tradable with real capital.

The provided Phase 1 synthesis is **mostly accurate and well-ranked**. Minor verified corrections and expansions are included below.

## Strengths

- Prioritizes **HL perps** correctly (highest leverage + gap/funding risk).
- Failure-safe rule ("if protective stop can't be placed/confirmed, don't hold") is non-negotiable.
- Integrates sizing + stops (the single biggest lever).
- Explicitly defers ML tuning until rule-based foundation exists.
- Success criteria are measurable and close real gaps.
- Polymarket adaptation path is sketched thoughtfully.

## Key Improvements & Things Missed

### 1. Portfolio-level risk aggregation (critical addition)
- Add correlation-aware sizing / marginal VaR.
- Portfolio stress tests and expected shortfall checks.
- Extend `hl_limits.py` with a `portfolio_risk_engine`.

### 2. Volatility forecasting & regime adaptation
- Enhance ATR with EWMA/GARCH or regime detection (vol percentile, ADX, etc.).
- Dynamically adjust ATR multiplier `k` and stop style by regime (trend vs mean-reversion).

### 3. Execution reality & order management
- Leverage HL's `normalTpsl` / `positionTpsl` for atomic entry+exits.
- Plan for active management of trailing/breakeven/scale-outs (state machine).
- Always prioritize protective stop placement; fallback to market reduce_only on failure.

### 4. Deeper funding, costs & net expectancy math
- Model expected net R including funding (hourly on HL), fees, and slippage.
- Use in target setting and backtesting.

### 5. Rigorous statistical validation
- Walk-forward backtesting with realistic slippage/funding.
- Monte Carlo simulations for ruin risk and expectancy distribution.
- Paper trading calibration before live gate.

### 6. Risk parameter reconciliation
- Introduce `risk_per_trade_pct` (suggest 0.5–1.0% default for crypto perps) orthogonal to `max_position_pct`.
- Use fixed-fractional as safety floor; fractional Kelly as optional cap only with sufficient data.

### 7. Polymarket adaptation
- Stop: odds/invalidation level (vol-scaled or probability threshold).
- Target: favorable move or hold-to-resolution.
- Unified R-multiple tracking across venues.

### 8. Additional robustness
- Hybrid structure + volatility stops.
- Tunable breakeven and partial scale-outs.
- Circuit breakers on anomalous stop hits.
- Full explainability: every formula cites its principle.

## Phase 1 Corrections & Verifications

- **Turtles**: N = 20-period EMA of True Range. Stop = 2N. Risk ~2% per unit at 1N move.
- **Chandelier**: Highest high − 3 × ATR(22) confirmed.
- **HL Mechanics**: Funding paid hourly (8h rate). Liquidation uses mark price + maintenance margin formula.
- **Stop efficacy**: Mixed by regime—match stop style to strategy edge type.

## Recommended Next Steps

1. Finalize Phase 1 with exact formulas.
2. Expand Phase 2 gap analysis with portfolio/execution dimensions.
3. Produce detailed Phase 3 ADR/SPEC including data models, sequence diagrams, and validation plan.
4. Implement in prioritized stories: static SL/TP first, then dynamic management.

This enhanced framework will turn exits from a vulnerability into a core strength. Ready for real-capital HL trading once validated.

---

*Generated from expert review on 2026-06-08. Original spec reviewed in full.*