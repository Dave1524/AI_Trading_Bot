# PolyScalper AI — Strategy Specs

Technical specifications derived from the [DOC-003 PolyScalper Strategy PRD](../DOC-003-PolyScalper_Strategy_PRD.md). For system architecture, data pipeline, and agents see the [DOC-002 Architecture PRD](../DOC-002-PolyScalper_Architecture_PRD.md) and [Architecture Specs](../Architecture_Specs/README.md).

## Spec Index

| Doc | Description |
|-----|-------------|
| **[PA-SCALPING-GAP-ANALYSIS-AND-UPDATES.md](PA-SCALPING-GAP-ANALYSIS-AND-UPDATES.md)** | Gap analysis vs Price Action & Scalping Master Checklist; authoritative Signal Contract; backtest/kill-switch requirements |

| Spec | Title |
| [STRAT-001](STRAT-001-alpha-hypotheses-validation.md) | Alpha Hypotheses and Validation |
| [STRAT-002](STRAT-002-strategy-signal-contract-playbook.md) | Strategy Signal Contract and PA/Wyckoff Playbook |
| [STRAT-003](STRAT-003-edge-model-economics.md) | Edge Model and Economics |
| [STRAT-004](STRAT-004-liquidity-specification.md) | Liquidity Specification |
| [STRAT-005](STRAT-005-success-metrics.md) | Success Metrics (Edge-Dependent) |

### Hyperliquid — Net-Edge Reset Phase C (story 259, DRAFT — awaiting Dave's sign-off)

| Spec | Title |
| [STRAT-006](STRAT-006-hl-15m-1h-book.md) | HL 15m/1h Middle Book — book-level design (why, regime split, combined frequency) |
| [STRAT-007](STRAT-007-hl-sr-range-reversion-15m-1h.md) | HL S/R Range Reversion — 15m/1h (RANGE candidate) |
| [STRAT-008](STRAT-008-hl-trend-pullback-continuation-1h.md) | HL Trend Pullback-Continuation — 1h (TRENDING candidate) |

## Dependency Summary

```
STRAT-001 (Alpha Hypotheses)
  → STRAT-002 (Signal Contract & Playbook) — playbook implements hypotheses
  → STRAT-003 (Edge Model) — validation uses cost & break-even

STRAT-003 (Edge Model)
  → STRAT-002 — provides expected_cost_bps, expected_fill_prob
  → STRAT-004 — impact/slippage bounds
  → STRAT-005 — break-even and cost targets

STRAT-004 (Liquidity)
  → STRAT-002 — eligibility and fill probability
  → STRAT-003 — impact_bps, slippage alignment

STRAT-005 (Success Metrics)
  → STRAT-003 — break-even rate, cost definitions
  → STRAT-002 — trade log from signals
```

- **STRAT-001** defines the three MVP alpha hypotheses and validation rules; STRAT-002 implements them as playbook patterns.
- **STRAT-002** defines the strategy signal contract and MVP playbook; it depends on STRAT-001 (hypotheses) and STRAT-003 (cost/fill inputs).
- **STRAT-003** defines the cost model, EV, break-even gate, and LLM cost; consumed by STRAT-002 and STRAT-005.
- **STRAT-004** defines liquidity and impact rules; feeds STRAT-002/STRAT-003 and is enforced before execution.
- **STRAT-005** defines edge-dependent success metrics; uses STRAT-003 break-even and cost, and trade outcomes from execution (Architecture).

**Cross-PRD:** Strategy specs reference Architecture PRD §4 Feature 4 (Executor) and §4 Feature 6 (Meta-Learner / Backtester) for execution and learning; Architecture specs do not duplicate strategy signal contract or cost model detail.

## Recommended Implementation Order

1. **STRAT-001** — Alpha hypotheses and validation criteria  
2. **STRAT-003** — Edge model and economics (cost model, break-even, Monte Carlo gate)  
3. **STRAT-004** — Liquidity specification (thresholds, caps, slippage monitoring)  
4. **STRAT-002** — Strategy signal contract and PA/Wyckoff playbook (depends on 001, 003, 004)  
5. **STRAT-005** — Success metrics and reporting (depends on 003 and trade log)
