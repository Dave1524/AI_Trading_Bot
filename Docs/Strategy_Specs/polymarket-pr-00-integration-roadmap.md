# Polymarket Strategy PRs — Integration Roadmap

## Overview

Five strategy modules to be merged in sequence. Each builds on shared infrastructure from previous phases.

**Full portfolio target (steady state, ~Week 10+):**

| PR | Strategy | Est. Monthly Alpha | Sharpe | Max Drawdown | Risk Budget |
|---|---|---|---|---|---|
| 01 | Arbitrage | 2–4% | 5.0+ | 0.5% | 5% of portfolio |
| 03 | Positive EV Grinding | 2–3% | 3.5–4.5 | 1.5% | 25% of portfolio |
| 04 | Whale Copying | 2–4% | 2.5–3.5 | 2.5% | 8% of portfolio |
| 05 | News Scalping + Bayesian Arb | 5–10% | 2.0–3.0 | 4% | 5% of portfolio |
| 02 | Contrarian Fade-the-Chaos | 3–5% | 2.0–2.5 | 3% | 7% of portfolio |
| **—** | **Combined (diversified)** | **10–18%** | **3.5–5.0** | **6%** | **~50% deployed** |

*Note: All estimates are gross before gas fees, slippage, and Polymarket trading fees (~0.5% per trade). Net returns will be 15–30% lower depending on trade frequency.*

---

## Merge Order

### Phase 1 — Weeks 1–2: PR 01 Arbitrage

Lowest risk, most orthogonal to existing bot. Directionally neutral; generates returns from market structure rather than forecasting. Stress-tests the execution infrastructure (API client, position manager, risk manager) under real conditions.

- Enable sub-strategies: cross-platform arb + Dutch book first
- Enable after 5 days: liquidity absorption + spread farming
- Expected return from Week 2 forward: 1–2% monthly with near-zero drawdown risk

**Prerequisite PRs:** #22 (external feed adapters), #31 (atomic fill support)

---

### Phase 2 — Weeks 3–4: PR 03 Positive EV Grinding

Requires building out the probability calibration pipeline (CME futures, Metaculus) and extending the position manager to handle 20–30 concurrent small positions. Low variance and high win rate make it ideal for validating the expanded position manager.

**Prerequisite PRs:** #35 (calibration data pipeline)

**Expected incremental alpha:** +2–3% monthly.

---

### Phase 3 — Week 5: PR 04 Whale Copying

After calibration and position management infrastructure is stable. Requires the Alchemy webhook integration and on-chain scanner — non-trivial infrastructure pieces. **Run in paper-trade mode for the full first week before going live.**

**Prerequisite PRs:** #41 (Alchemy webhook + Polygon indexer)

**Expected incremental alpha:** +2–4% monthly.

---

### Phase 4 — Week 6: PR 05 News Scalping + Bayesian Event Arb

Enable Mode 2 (Bayesian Event Arb) first — operates on a 1-second update cycle rather than millisecond latency and is more forgiving of infrastructure gaps. After 7 days of stable Mode 2, enable Mode 1 (News Scalping).

**Prerequisite PRs:** #28 (Bayesian updater streaming upgrade), #44 (NewsAPI Enterprise)

**Expected incremental alpha:** +4–7% monthly once both modes live.

---

### Phase 5 — Week 7: PR 02 Contrarian Fade-the-Chaos

Last because it requires the most subjective tuning: the narrative classifier needs domain-specific calibration, and the base rate database needs to be validated against current active market categories. By Week 7, the team will have real trading data from all other strategies, making it much easier to cross-validate contrarian signals.

- Enable initially at **25% of full Kelly sizing**
- Ramp up over two weeks after validating signal quality

**Prerequisite PRs:** #28 (news sentiment scoring), #35 (LLM model registry)

**Expected incremental alpha:** +3–5% monthly.

---

## Shared Infrastructure PRs (must precede strategy PRs)

| PR # | Name | Required by |
|---|---|---|
| #22 | External feed adapters (Kalshi, Manifold) | PR 01 |
| #28 | Bayesian updater streaming mode + sentiment scoring | PR 02, PR 05 |
| #31 | Position manager atomic fill support | PR 01 |
| #35 | Probability calibration data pipeline (CME + Metaculus) + LLM model registry | PR 02, PR 03 |
| #41 | Alchemy webhook + Polygon event indexer | PR 04 |
| #44 | NewsAPI Enterprise integration | PR 05 |

---

## Individual PR Files

- [polymarket-pr-01-arbitrage.md](polymarket-pr-01-arbitrage.md)
- [polymarket-pr-02-contrarian-fade-chaos.md](polymarket-pr-02-contrarian-fade-chaos.md)
- [polymarket-pr-03-positive-ev-grinder.md](polymarket-pr-03-positive-ev-grinder.md)
- [polymarket-pr-04-whale-copy.md](polymarket-pr-04-whale-copy.md)
- [polymarket-pr-05-news-scalping-bayesian-arb.md](polymarket-pr-05-news-scalping-bayesian-arb.md)
