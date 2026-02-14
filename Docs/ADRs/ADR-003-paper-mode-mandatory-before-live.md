# ADR-003: Paper mode mandatory before live

**Status:** Accepted  
**Date:** 2026-02-14  
**Deciders:** PolyScalper Team

---

## Context

Trading with real money carries financial and operational risk. The system must be validated before live execution. Options:

- **Direct to live:** Risky; bugs or miscalibrated strategies could lose capital immediately.
- **Backtest only:** Historical simulation; useful but can overfit; does not validate real-time execution path (signing, CLOB, fills).
- **Paper + backtest gate:** Full pipeline runs with live market data; Executor logs only, no CLOB submit; validates execution path and learning loop; must pass quantitative gate (500+ trades, break-even, Monte Carlo) before enabling live.

---

## Decision

**Paper mode is mandatory before live.** The system must:
1. Run the full pipeline (Data → TA → Risk → Executor) in paper mode.
2. Log order intent and would-be execution; do **not** submit to CLOB.
3. Pass the go-live gate: 500+ simulated trades, win rate above break-even (53–54%), Monte Carlo positive EV at 95th percentile, 100-trade reliability (zero unrecoverable errors).
4. Validate CLOB/signing end-to-end on testnet or mock before enabling live.
5. If CLOB or signing validation fails, **remain in paper mode**; do not enable live.

---

## Consequences

**Positive:**
- Capital protection: no real money at risk until system is validated.
- Realistic validation: paper mode exercises the full critical path, Risk, and Meta-Learner with live data.
- Clear gate: quantitative and qualitative criteria prevent premature go-live.
- Operator control: live is a deliberate switch after gates pass.

**Negative:**
- Paper mode does not capture real fill/slippage (simulated); CLOB replay backtester (SPEC-006) supplements this.
- Time to go-live: 500+ paper trades take real time (days/weeks depending on cycle frequency).
- Implementation must support paper vs live toggle cleanly; Executor must never submit in paper mode.
