# Phase 3 UAT Runbook — Agents (TA, Risk, Narrative)

**Gate:** TA, Risk, Narrative produce inputs; no unified strategy signal or execution yet.
**Specs:** SPEC-002, SPEC-003, SPEC-005.
**Reference:** [DOC-006-Testing_Strategy.md](../DOC-006-Testing_Strategy.md) §4 Phase 3.

---

## Prerequisites

- Redis running (or use fakeredis in automated tests).
- Environment: `PYTHONPATH=src` when running Python (handled by `make test`).
- Phase 2 gate **passed** (see [DOC-014-Phase2-UAT-Log.md](DOC-014-Phase2-UAT-Log.md)).
- Config at `config/defaults.yaml` with ta_agent, risk, and narrative sections present.
- Data pipeline operational (`market:*`, `price:*` keys populated).

---

## UAT Scenarios

### UAT-P3-1 — TA writes Strategy Signal Contract to Redis (SPEC-002)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-002 AC-01, AC-05; FR-04, FR-05 |
| **Preconditions** | Data Pipeline running; `price:btc:1m` and `market:{id}:odds` populated; TA agent configured. |
| **Steps** | 1. Run `python -m pytest tests/integration/test_ta_agent.py::test_ta_writes_signal -v`. |
| **Expected outcome** | TA writes `signal:ta:{market_id}` Hash to Redis with all Strategy Signal Contract fields: direction, probability, confidence, expected_edge_bps, expected_cost_bps, expected_fill_prob, time_horizon_sec, invalidations, order_intent, tags; Executor can read and use expected_cost_bps and expected_fill_prob. |
| **Pass criteria** | All TA signal write tests pass; contract schema validated. |

---

### UAT-P3-2 — TA respects configured indicators RSI/EMA/volume (SPEC-002)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-002 AC-02; FR-02 |
| **Preconditions** | Config specifies `indicators: [rsi, ema, volume]` with parameters (e.g., RSI(14), EMA(9)). |
| **Steps** | 1. Run `python -m pytest tests/unit/test_ta_agent.py::TestTAIndicators -v`. |
| **Expected outcome** | TA computes only configured indicators (RSI, EMA, volume); signal includes tags/labels for auditability; no unconfigured indicators computed. |
| **Pass criteria** | All indicator configuration tests pass. |

---

### UAT-P3-3 — TA completes signal generation < 100ms (SPEC-002)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-002 AC-01, NFR-01 |
| **Preconditions** | Fresh price data in Redis; configured indicator set (RSI, EMA, volume). |
| **Steps** | 1. Run `python -m pytest tests/integration/test_ta_agent.py::test_ta_latency -v`. |
| **Expected outcome** | TA signal generation completes within 100ms from cycle start; latency logged; if over 100ms, fallback reduces indicator set (volume → EMA → RSI). |
| **Pass criteria** | All latency tests pass; < 100ms under normal load. |

---

### UAT-P3-4 — TA contrarian logic on odds divergence (SPEC-002)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-002 AC-03; FR-03 |
| **Preconditions** | Polymarket odds available in `market:{id}:odds`; contrarian logic enabled in config. |
| **Steps** | 1. Run `python -m pytest tests/unit/test_ta_agent.py::TestTAContrarian -v`. |
| **Expected outcome** | When Polymarket crowd odds diverge from TA probability by > configured threshold (e.g., 10%), signal reflects contrarian bias per playbook; tags include `contrarian` for auditability. |
| **Pass criteria** | All contrarian logic tests pass. |

---

### UAT-P3-5 — TA cost model integration for Executor (SPEC-002)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-002 AC-05; FR-04 |
| **Preconditions** | Cost model (STRAT-003) integrated; liquidity data available. |
| **Steps** | 1. Run `python -m pytest tests/integration/test_ta_agent.py::test_ta_cost_integration -v`. |
| **Expected outcome** | TA signal includes `expected_cost_bps` from cost model (spread + fee + slippage + impact + gas); `expected_fill_prob` from liquidity eligibility check; Executor mock validates and uses these fields in decision. |
| **Pass criteria** | All cost integration tests pass; fields populated correctly. |

---

### UAT-P3-6 — Risk writes risk:portfolio < 50ms (SPEC-003)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-003 AC-01, NFR-01 |
| **Preconditions** | TA signal available; daily loss < 3%; no circuit breaker triggered. |
| **Steps** | 1. Run `python -m pytest tests/integration/test_risk_agent.py::test_risk_latency -v`. |
| **Expected outcome** | Risk evaluates TA signal and writes `risk:portfolio` Hash with status (approved | veto), max_size_pct, reason, timestamp within 50ms; Executor can read for approval decision. |
| **Pass criteria** | All risk latency tests pass; < 50ms under normal load. |

---

### UAT-P3-7 — Risk daily loss cap 3% veto (SPEC-003)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-003 AC-02; FR-02 |
| **Preconditions** | Trade log (`trade:log:*`) shows daily loss ≥ 3% (config `daily_loss_cap_pct`). |
| **Steps** | 1. Run `python -m pytest tests/unit/test_risk_agent.py::TestDailyLossCap -v`. |
| **Expected outcome** | Risk writes `risk:portfolio` with status = veto, reason = daily_cap; Executor does not place new orders; veto persists until daily reset (24h). |
| **Pass criteria** | All daily loss cap tests pass. |

---

### UAT-P3-8 — Risk consecutive loss cooldown + drawdown breaker (SPEC-003)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-003 AC-03, AC-04; FR-03, FR-05 |
| **Preconditions** | Trade log shows 5 consecutive losses in last 15 min OR 24h rolling loss > 5% (config `drawdown_circuit_breaker`). |
| **Steps** | 1. Run `python -m pytest tests/unit/test_risk_agent.py::TestConsecutiveLoss tests/unit/test_risk_agent.py::TestDrawdownCircuitBreaker -v`. |
| **Expected outcome** | Consecutive loss: status = veto, reason = cooldown; no new trades until 15 min elapsed. Drawdown breaker: status = veto, reason = drawdown_circuit_breaker; safe mode until manual review. |
| **Pass criteria** | All consecutive loss and drawdown tests pass. |

---

### UAT-P3-9 — Risk position size caps 0.5% capital, 1% liquidity (SPEC-003)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-003 AC-06; FR-01 |
| **Preconditions** | Liquidity data in `market:{id}:liquidity`; Kelly sizing enabled; hard caps configured. |
| **Steps** | 1. Run `python -m pytest tests/unit/test_risk_agent.py::TestPositionSizeCaps -v`. |
| **Expected outcome** | Proposed size computed via Kelly + edge; capped to min(0.5% capital, 1% market liquidity); if exceeds, Risk reduces to cap or vetoes with reason = size_cap. |
| **Pass criteria** | All position size cap tests pass. |

---

### UAT-P3-10 — Narrative async signal write < 5000ms (SPEC-005)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-005 AC-01; FR-02, FR-04, NFR-01 |
| **Preconditions** | OpenRouter available; Narrative agent running async 30s timer loop. |
| **Steps** | 1. Run `python -m pytest tests/integration/test_narrative_agent.py::test_narrative_latency -v`. |
| **Expected outcome** | Narrative writes `signal:narrative:{market_id}` Hash (bias, confidence, timestamp, source) within 5000ms; does not block critical path (Data → TA → Risk → Executor); runs independently on timer. |
| **Pass criteria** | All narrative latency tests pass; never blocks sync pipeline. |

---

### UAT-P3-11 — Narrative weight 0 + fallback neutral (SPEC-005)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-005 AC-02, AC-03; FR-03, FR-05 |
| **Preconditions** | Fusion weight for narrative = 0 (default); OpenRouter mock returns fallback. |
| **Steps** | 1. Run `python -m pytest tests/unit/test_narrative_agent.py::TestNarrativeWeight tests/unit/test_narrative_agent.py::TestNarrativeFallback -v`. |
| **Expected outcome** | Weight 0: Executor ignores narrative signal; decision based on TA/Risk only. Fallback: Narrative writes neutral bias or no update; no error; LLM weight not set. |
| **Pass criteria** | All narrative weight and fallback tests pass. |

---

### UAT-P3-12 — Narrative never on critical path, self-timed (SPEC-005)

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-005 AC-01, AC-04; FR-04, NFR-03 |
| **Preconditions** | Critical path pipeline (Data → TA → Risk) running; Narrative agent running async. |
| **Steps** | 1. Run `python -m pytest tests/integration/test_narrative_agent.py::test_narrative_no_critical_path -v`. |
| **Expected outcome** | Critical path latency unchanged when Narrative runs; Narrative uses own 30s timer loop, not 5-min system cycle; works without active scraping (MVP interface ready). |
| **Pass criteria** | All critical path isolation tests pass. |

---

## Running full Phase 3 UAT (automated)

From project root:

```bash
make test
```

Or run only Phase 3–relevant tests:

```bash
python -m pytest \
  tests/unit/test_ta_agent.py \
  tests/integration/test_ta_agent.py \
  tests/unit/test_risk_agent.py \
  tests/integration/test_risk_agent.py \
  tests/unit/test_narrative_agent.py \
  tests/integration/test_narrative_agent.py \
  -v
```

---

## Execution checklist (record in Testing Log)

Record each run in [DOC-016-Phase3-UAT-Log.md](DOC-016-Phase3-UAT-Log.md).

| Scenario ID | Pass? | Date | Tester | Notes |
|-------------|-------|------|--------|-------|
| UAT-P3-1 | | | | |
| UAT-P3-2 | | | | |
| UAT-P3-3 | | | | |
| UAT-P3-4 | | | | |
| UAT-P3-5 | | | | |
| UAT-P3-6 | | | | |
| UAT-P3-7 | | | | |
| UAT-P3-8 | | | | |
| UAT-P3-9 | | | | |
| UAT-P3-10 | | | | |
| UAT-P3-11 | | | | |
| UAT-P3-12 | | | | |

---

## After running UAT

1. **Testing log** — Record all scenario outcomes (pass/fail, date, tester, notes) in [DOC-016-Phase3-UAT-Log.md](DOC-016-Phase3-UAT-Log.md).
2. **Snag list** — Add any failures, blockers, or deviations to [../DOC-010-Snag_List.md](../DOC-010-Snag_List.md) (severity, spec, item, notes).
3. **Lessons learned** — Add a Phase 3 UAT entry to [../DOC-009-Lessons_Learned.md](../DOC-009-Lessons_Learned.md): what worked, what to avoid, tips for Phase 4+ UAT.
4. **DOC-006 update** — Fill in the Phase 3 UAT template in [../DOC-006-Testing_Strategy.md](../DOC-006-Testing_Strategy.md) with the finalized scenarios.
