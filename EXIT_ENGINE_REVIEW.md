# Review of Exit Engine Specification — Quantitative Trading & Risk Management Feedback

## Executive Summary

The specification is significantly stronger than most trading-system designs because it treats exit logic as a research problem before treating it as an engineering problem.

The overall structure is sound:

- Research before implementation
- Principle-driven design
- Fixed risk framework
- Integration between sizing and exits
- Failure-safe mindset

However, several critical institutional-grade risk-management concepts are currently missing or underdeveloped.

The primary recommendation is:

> Every stop, target, trailing rule, and scale-out rule should justify its existence through measurable expectancy improvement rather than trading folklore or convention.

---

# 1. Challenge the Core Assumption

The specification currently assumes:

> Every trade should have a stop and a target before it is placed.

This is excellent engineering discipline but not necessarily optimal trading logic.

Many profitable systematic strategies operate using:

- Hard stop without a target
- Volatility exits only
- Time exits only
- Signal-based exits only
- Portfolio-level risk controls without trade-level targets

The correct question is:

> Which exit structure maximizes expectancy for this specific entry signal?

Not:

> Which stop-loss methodology sounds most logical?

## Recommendation

Add a new research section:

### Research Question #0

For every strategy archetype evaluate:

- Momentum
- Breakout
- Trend following
- Mean reversion
- Liquidity sweep
- Funding-arbitrage

Measure the impact of:

- Stop-losses
- Take-profits
- Trailing exits
- Time exits

on expectancy.

The exit engine should be informed by empirical evidence rather than imported trading wisdom.

---

# 2. Missing: MAE / MFE Framework

This is the most important omission.

Before optimizing exits, the system should collect:

## Maximum Adverse Excursion (MAE)

Worst unrealized loss experienced during the trade.

## Maximum Favorable Excursion (MFE)

Best unrealized gain experienced during the trade.

Example:

Trade exits at:

+1.5R

but experienced:

- MAE = -0.2R
- MFE = +4R

Implications:

- Stop may be too wide
- Target may be too conservative

Over hundreds or thousands of trades this becomes the primary dataset for exit optimization.

## Recommendation

Mandatory post-trade metrics:

- MAE
- MFE
- Realized R
- Exit reason
- Time in trade

---

# 3. Missing: Market Regime Awareness

ATR-based stops are useful but insufficient.

A 2 ATR stop means very different things in:

- Trending markets
- Range-bound markets
- High-volatility liquidation events
- Funding-driven mania phases

## Recommendation

Introduce a regime classification layer.

### Trend Regime

- Wider stop
- Trailing target

### Mean-Reversion Regime

- Tighter stop
- Fixed target

### High Volatility Regime

- Reduced size
- Wider stop

Exit logic should adapt to the regime rather than treating all environments equally.

---

# 4. Missing: Portfolio Heat & Correlation Risk

Crypto assets are highly correlated.

Example:

- BTC risk = 1R
- ETH risk = 1R
- SOL risk = 1R
- ENA risk = 1R

Nominal risk appears to be:

4R

Actual portfolio risk may be much higher because all positions are effectively long the same underlying risk factor.

## Recommendation

Track:

### Portfolio Heat

Current open risk:

Portfolio Heat = Σ Open R

Example:

- BTC = 1R
- ETH = 1R
- SOL = 1R

Portfolio Heat = 3R

### Limits

Example:

- Maximum Portfolio Heat = 5R
- Maximum Sector Heat = 3R

This prevents excessive concentration.

---

# 5. Missing: Stop Failure & Exchange Failure Logic

The specification correctly mentions:

> If a protective stop cannot be placed, do not hold the position.

This needs to be expanded into explicit failure-state handling.

## Scenarios

- Stop rejected
- Stop cancelled
- Exchange outage
- WebSocket disconnect
- Trigger order missing
- Reduce-only rejected
- Position exists without stop

These are not edge cases.

They are inevitable.

## Recommendation

Risk Rule:

> If an open position exists and a valid protective stop cannot be verified within X seconds, immediately flatten the position using a market order.

No exceptions.

---

# 6. Missing: Slippage Modelling

Most systems overestimate expectancy because they assume ideal fills.

Example:

Actual target:

+2R

Realized target after slippage:

+1.7R

Actual stop:

-1R

Realized stop after slippage:

-1.2R

The difference is often enough to destroy profitability.

## Recommendation

Expectancy calculations must include:

- Entry slippage
- Stop slippage
- Target slippage
- Fees
- Funding

All performance metrics should be reported net of execution costs.

---

# 7. Missing: Risk of Ruin Analysis

The specification discusses Kelly sizing but does not address Risk of Ruin.

This is backwards.

Professional risk management begins with survival.

## Questions To Answer

Given:

- Win rate
- Average win
- Average loss
- Risk per trade

What is the probability of:

- 10% drawdown
- 20% drawdown
- 30% drawdown
- Account ruin

## Recommendation

Include Monte Carlo simulation of:

- Drawdown distributions
- Losing streak distributions
- Risk of ruin

before selecting risk-per-trade parameters.

---

# 8. Missing: Dynamic Risk Allocation

Fixed fractional sizing is a good starting point.

However, institutional systems often allocate risk based on volatility.

## Volatility Targeting

Position size should decrease as volatility rises.

Conceptually:

Position Size ∝ Target Portfolio Volatility / Asset Volatility

This prevents excessive exposure to highly volatile assets while maintaining consistent portfolio risk.

## Recommendation

Keep fixed-fractional sizing for v1 but leave a clear extension path for volatility-targeted allocation.

---

# 9. Missing: Trade Lifecycle State Machine

The specification discusses components but not the complete trade lifecycle.

This creates implementation risk.

## Recommendation

Explicitly define:

SIGNAL
→ PRE-TRADE VALIDATION
→ SIZE CALCULATED
→ STOP CALCULATED
→ TARGET CALCULATED
→ ENTRY SUBMITTED
→ ENTRY FILLED
→ STOP VERIFIED
→ TARGET VERIFIED
→ ACTIVE
→ TRAILING
→ PARTIAL EXIT
→ FULL EXIT
→ POST-TRADE ANALYSIS

This becomes the canonical execution flow for all future implementations.

---

# 10. Remove Reward:Risk ≥ 2:1 as a Design Requirement

The specification currently references:

> Reward:Risk ≥ ~2:1

This should not be treated as a universal design principle.

Different strategy classes have different expectancy profiles.

Examples:

| Strategy | Win Rate | Avg Win | Avg Loss |
|-----------|-----------|-----------|-----------|
| Trend Following | 35% | 3R | 1R |
| Mean Reversion | 70% | 0.7R | 1R |
| Market Making | 85% | 0.2R | 1R |

All can be profitable.

The objective is not maximizing Reward:Risk.

The objective is maximizing expectancy.

## Recommendation

Replace:

> Minimum 2:1 Reward:Risk

With:

> Every exit framework must demonstrate positive net expectancy after fees, slippage, and funding costs.

---

# Additional Phase 1 Deliverables

## 1. MAE/MFE Research Framework

Collect and analyze:

- MAE
- MFE
- Realized R

for every completed trade.

## 2. Portfolio Heat Model

Track:

- Open R
- Correlated exposure
- Sector exposure

and define hard limits.

## 3. Regime Classification Framework

Classify:

- Trend
- Mean reversion
- High volatility
- Low volatility

and map exits accordingly.

## 4. Risk of Ruin Analysis

Perform:

- Monte Carlo simulation
- Drawdown analysis
- Losing streak analysis

before selecting risk parameters.

## 5. Trade Lifecycle State Machine

Create the canonical execution state diagram for all trade management.

---

# Final Assessment

The strongest principle in the specification is:

> The stop defines the trade and the size.

The second principle that should be elevated to equal importance is:

> Every exit rule must justify itself through measurable expectancy improvement, not trading folklore.

If adopted, this principle will create a framework that is significantly closer to institutional quantitative trading practice than most retail-inspired risk-management systems.
