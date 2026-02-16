# Phase 2 UAT Runbook — Strategy Foundations (no execution)

**Gate:** Cost model and liquidity checks can run per market/cycle; no orders yet.
**Specs:** STRAT-001, STRAT-003, STRAT-004.
**Reference:** [DOC-006-Testing_Strategy.md](../DOC-006-Testing_Strategy.md) §4 Phase 2.

---

## Prerequisites

- Redis running (or use fakeredis in automated tests).
- Environment: `PYTHONPATH=src` when running Python (handled by `make test`).
- Phase 1 gate **passed** (see [DOC-012-Phase1-UAT-Log.md](DOC-012-Phase1-UAT-Log.md)).
- Config at `config/defaults.yaml` with hypothesis, cost model, and liquidity sections present.

---

## UAT Scenarios

### UAT-P2-1 — Hypothesis evaluator: deterministic active/inactive output (STRAT-001)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | STRAT-001 AC-01, AC-06, NFR-01 (determinism); FR-04, FR-10, FR-11 |
| **Preconditions** | `src/hypotheses/` module available; `src/contracts/hypothesis.py` contracts defined. |
| **Steps** | 1. Run `python -m pytest tests/unit/test_hypotheses.py tests/integration/test_hypotheses_evaluator.py -v`. |
| **Expected outcome** | All four hypotheses (odds_lag, wyckoff_spring, upthrust, bos_retest) evaluated; same input produces identical features and active/inactive result on repeated calls; every result has a valid `setup_id` in the setup registry. |
| **Pass criteria** | All hypothesis unit and integration tests pass. |

---

### UAT-P2-2 — No hypothesis activates when market_state is undefined (STRAT-001)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | STRAT-001 AC-05; FR-08 |
| **Preconditions** | Same as UAT-P2-1. |
| **Steps** | 1. Run `python -m pytest tests/unit/test_hypotheses.py::TestEvaluatorMarketStateNone -v`. |
| **Expected outcome** | When `market_state=None`, all 4 hypotheses return `active=False`; no signal emitted. |
| **Pass criteria** | `TestEvaluatorMarketStateNone` tests pass. |

---

### UAT-P2-3 — Hypothesis drop decision on negative net EV (STRAT-001)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | STRAT-001 AC-04; FR-06 |
| **Preconditions** | `ValidationRecord` and `should_drop_hypothesis` available in contracts. |
| **Steps** | 1. Run `python -m pytest tests/unit/test_hypotheses.py::TestValidationRecord -v`. |
| **Expected outcome** | Hypothesis with negative `net_ev_bps` over ≥500 trades is flagged for drop (`should_drop_hypothesis=True`); hypothesis below sample minimum is **not** dropped regardless of net EV. |
| **Pass criteria** | All `TestValidationRecord` tests pass. |

---

### UAT-P2-4 — Cost model computes expected_cost_bps per market (STRAT-003)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | STRAT-003 AC-01; FR-01, FR-02, FR-03, FR-04, FR-05, FR-06, FR-07, FR-15 |
| **Preconditions** | `src/edge_model/cost.py` module; `CostModelInput`/`CostModelOutput` contracts. |
| **Steps** | 1. Run `python -m pytest tests/unit/test_cost_model.py -v`. |
| **Expected outcome** | Given known book + config, `expected_cost_bps = spread_bps + fee_bps + slippage_bps + impact_bps + gas_bps`; hand-calculated values match; maker/taker fees applied correctly per `order_intent`. |
| **Pass criteria** | All cost model unit tests pass, including hand-calculation verification. |

---

### UAT-P2-5 — Cost model edge cases: empty book, impact rejection (STRAT-003)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | STRAT-003 §6 edge cases 1, 2; FR-05 |
| **Preconditions** | Same as UAT-P2-4. |
| **Steps** | 1. Run `python -m pytest tests/unit/test_cost_model.py -k "empty_book or bid_above_ask or impact_over_bound or zero_liquidity" -v`. |
| **Expected outcome** | Empty/invalid book → returns `INVALID_BOOK_OR_IMPACT` (no cost computed); impact exceeding configured bound → rejected; zero liquidity → rejected. |
| **Pass criteria** | All edge case cost model tests pass. |

---

### UAT-P2-6 — Break-even and EV validation gate (STRAT-003)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | STRAT-003 AC-02; FR-09, FR-08 |
| **Preconditions** | `src/edge_model/break_even.py` module. |
| **Steps** | 1. Run `python -m pytest tests/unit/test_break_even.py -v`. |
| **Expected outcome** | `p_break_even(c_bps)` increases with cost; `ev_ok` returns `True` only when `p > p_break_even(c_bps)`; at exactly break-even → `False` (conservative); formula tested with `payoff_fraction=0.9` yielding ~53–54% for typical costs. |
| **Pass criteria** | All break-even unit tests pass. |

---

### UAT-P2-7 — Liquidity eligibility: min liquidity and position cap (STRAT-004)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | STRAT-004 AC-01, AC-02; FR-01, FR-02 |
| **Preconditions** | `src/liquidity/checker.py` module; `LiquiditySnapshot` contract. |
| **Steps** | 1. Run `python -m pytest tests/unit/test_liquidity.py::TestMinLiquidity tests/unit/test_liquidity.py::TestPositionCap -v`. |
| **Expected outcome** | Market with $4,000 liquidity → rejected ("insufficient liquidity"); exactly $5,000 → passes; position of $150 on $10k market capped to $100 (1% of liquidity); position within cap unchanged. |
| **Pass criteria** | All min-liquidity and position-cap tests pass. |

---

### UAT-P2-8 — Slippage tracking and 25% threshold increase (STRAT-004)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | STRAT-004 AC-03; FR-03, FR-04 |
| **Preconditions** | `src/liquidity/slippage_tracker.py` module; `SlippageRecord` contract. |
| **Steps** | 1. Run `python -m pytest tests/unit/test_liquidity.py::TestSlippageTracker tests/unit/test_liquidity.py::TestSlippageCheckerIntegration -v`. |
| **Expected outcome** | Average slippage 1.2% over rolling 50-trade window → breach triggered; min liquidity threshold increases by 25% ($5,000 → $6,250); breach fires once per crossing (not per record); previously-passing market rejected after threshold increase. |
| **Pass criteria** | All slippage tracker and integration tests pass. |

---

### UAT-P2-9 — Impact estimation and rejection (STRAT-004)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | STRAT-004 AC-04; FR-05 |
| **Preconditions** | Same as UAT-P2-7. |
| **Steps** | 1. Run `python -m pytest tests/unit/test_liquidity.py::TestImpactRejection -v`. |
| **Expected outcome** | Estimated impact >0.5% → trade rejected with "impact" in reason; impact at exactly 0.5% boundary → passes; small order on liquid market → passes. |
| **Pass criteria** | All impact rejection tests pass. |

---

### UAT-P2-10 — Per-market config: thinner markets use stricter settings (STRAT-004)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | STRAT-004 AC-05; FR-06 |
| **Preconditions** | Per-market override mechanism in `check_eligibility`. |
| **Steps** | 1. Run `python -m pytest tests/unit/test_liquidity.py::TestPerMarketConfig -v`. |
| **Expected outcome** | Thin market with `min_liquidity_usd=10,000` override → $8k market rejected; per-market position cap override applied correctly; markets without overrides use global defaults. |
| **Pass criteria** | All per-market config tests pass. |

---

## Running full Phase 2 UAT (automated)

From project root:

```bash
make test
```

Or run only Phase 2–relevant tests:

```bash
python -m pytest \
  tests/unit/test_hypotheses.py \
  tests/integration/test_hypotheses_evaluator.py \
  tests/unit/test_cost_model.py \
  tests/unit/test_break_even.py \
  tests/unit/test_liquidity.py \
  -v
```

---

## Execution checklist (record in Testing Log)

Record each run in [DOC-014-Phase2-UAT-Log.md](DOC-014-Phase2-UAT-Log.md).

| Scenario ID | Pass? | Date | Tester | Notes |
|-------------|-------|------|--------|-------|
| UAT-P2-1 | | | | |
| UAT-P2-2 | | | | |
| UAT-P2-3 | | | | |
| UAT-P2-4 | | | | |
| UAT-P2-5 | | | | |
| UAT-P2-6 | | | | |
| UAT-P2-7 | | | | |
| UAT-P2-8 | | | | |
| UAT-P2-9 | | | | |
| UAT-P2-10 | | | | |

---

## After running UAT

1. **Testing log** — Record all scenario outcomes (pass/fail, date, tester, notes) in [DOC-014-Phase2-UAT-Log.md](DOC-014-Phase2-UAT-Log.md).
2. **Snag list** — Add any failures, blockers, or deviations to [../DOC-010-Snag_List.md](../DOC-010-Snag_List.md) (severity, spec, item, notes).
3. **Lessons learned** — Add a Phase 2 UAT entry to [../DOC-009-Lessons_Learned.md](../DOC-009-Lessons_Learned.md): what worked, what to avoid, tips for Phase 3+ UAT.
4. **DOC-006 update** — Fill in the Phase 2 UAT template in [../DOC-006-Testing_Strategy.md](../DOC-006-Testing_Strategy.md) with the finalized scenarios.
