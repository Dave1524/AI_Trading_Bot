# Development Plan: Technical Analyst Agent (TA)

**Spec:** SPEC-002
**Phase:** 3 (Agents - pre-Executor)
**Task Order:** 7
**Status:** Implemented (2026-02-16)
**Date:** 2026-02-16

---

## 1. Overview

Implement the Technical Analyst (TA) agent that consumes price and market data from the Data Pipeline and produces trading signals conforming to the Strategy Signal Contract (Strategy PRD §2).

**Critical path:** Data → TA → Risk → Executor
**Latency budget:** < 100ms (NFR-01)
**Output:** `signal:ta:{market_id}` (Redis Hash)

---

## 2. Scope

### In Scope
- Lightweight indicators (RSI, EMA, volume) via TA-Lib within 100ms
- Configurable indicator set per strategy profile (config-driven)
- **Polymarket crowd odds as contrarian features** (AC-03, FR-03 Must)
- StrategySignal contract compliance (all required fields)
- Redis integration (read price/odds, write signal)
- Cost model integration for `expected_cost_bps`
- Latency guard with fallback indicator set

### Out of Scope (Deferred)
- OpenRouter regime detection (AC-04, FR-07 Should) → Phase 4+
- Micro ML gradient-boosted trees (FR-06 Should) → Phase 4+
- LSTM models → Future

---

## 3. Prerequisites (Available)

| Component | Status | Location |
|-----------|--------|----------|
| BaseAgent | ✅ Ready | `src/agents/base.py` |
| StrategySignal contract | ✅ Ready | `src/contracts/signal.py` |
| Cost model | ✅ Ready | `src/edge_model/cost.py` |
| Liquidity checker | ✅ Ready | `src/liquidity/checker.py` |
| Redis layer | ✅ Ready | `src/redis_layer/` |
| Data Pipeline | ✅ Ready | Writes `price:*`, `market:{id}:odds` |
| Config loader | ✅ Ready | `src/config/` |

---

## 4. Implementation Tasks

### Task 4.1: TA Agent Class (`src/agents/ta_agent.py`)

**Extends:** `BaseAgent`

**Key Methods:**
```python
class TechnicalAnalystAgent(BaseAgent):
    def _initialize(self) -> None:
        """Load TA config, validate indicator parameters."""

    def run_cycle(self) -> None:
        """
        1. Read price data from Redis (price:btc:1m, etc.)
        2. Read market odds from Redis (market:{id}:odds)
        3. Compute indicators (RSI, EMA, volume)
        4. Apply contrarian logic (odds divergence)
        5. Call cost model for expected_cost_bps
        6. Build StrategySignal
        7. Write to Redis (signal:ta:{market_id})
        """

    def _cleanup(self) -> None:
        """Clean shutdown (no persistent state)."""
```

**Dependencies:**
- `talib` (TA-Lib Python wrapper)
- `pandas` for series manipulation
- Cost model: `from edge_model.cost import compute_cost`
- Liquidity checker: `from liquidity.checker import check_eligibility` (for fill prob estimation)

**Effort:** 2 days

---

### Task 4.2: Indicator Computation Module (`src/agents/ta_indicators.py`)

**Functions:**
- `compute_rsi(prices: pd.Series, period: int) -> float`
- `compute_ema(prices: pd.Series, period: int) -> float`
- `compute_volume_profile(volumes: pd.Series, lookback: int) -> dict`
- `compute_all_indicators(prices: pd.Series, volumes: pd.Series, config: dict) -> dict`

**Latency optimization:**
- Compute only configured indicators
- Use vectorized operations (pandas/TA-Lib)
- Fallback: Drop volume → EMA → keep RSI only (per SPEC-002 Q3 resolution)

**Effort:** 1 day

---

### Task 4.3: Contrarian Logic Module (`src/agents/ta_contrarian.py`)

**Purpose:** Implement AC-03/FR-03 - use Polymarket odds as features

**Key Function:**
```python
def apply_contrarian_logic(
    ta_probability: float,
    market_odds: float,
    divergence_threshold_pct: float,
    contrarian_enabled: bool,
) -> tuple[float, float]:
    """
    Compare TA probability vs market odds.
    If divergence > threshold and contrarian enabled, adjust signal.

    Returns: (adjusted_probability, confidence_adjustment)
    """
```

**Logic:**
- If `|ta_probability - market_odds| > divergence_threshold_pct`:
  - Contrarian signal: lean against market (fade the crowd)
  - Increase confidence if TA + contrarian align
  - Decrease confidence if they conflict
- Tag signal with `contrarian_divergence` for audit

**Effort:** 0.5 days

---

### Task 4.4: Signal Builder (`src/agents/ta_signal_builder.py`)

**Purpose:** Assemble StrategySignal from TA components

**Key Function:**
```python
def build_ta_signal(
    market_id: str,
    indicators: dict,
    market_odds: float,
    cost_output: CostModelOutput,
    fill_prob: float,
    config: dict,
) -> StrategySignal:
    """
    Build complete StrategySignal with all contract fields:
    - direction (YES/NO from indicators + contrarian)
    - probability (from indicators + contrarian adjustment)
    - confidence (indicator alignment + divergence)
    - expected_edge_bps (computed from probability vs market)
    - expected_cost_bps (from cost model)
    - ev_after_costs_bps (edge - cost)
    - expected_fill_prob (from liquidity checker)
    - time_horizon_sec (from config)
    - invalidations (price/time rules)
    - order_intent (MAKER_LIMIT default)
    - tags (rsi, ema, contrarian, etc.)
    """
```

**Effort:** 1 day

---

### Task 4.5: Configuration (`config/defaults.yaml`)

Add `ta_agent` section:

```yaml
ta_agent:
  # Indicators
  rsi_period: 14
  ema_fast_period: 9
  ema_slow_period: 21
  volume_lookback_bars: 20

  # Contrarian logic
  contrarian_enabled: true
  divergence_threshold_pct: 0.05  # 5% divergence triggers contrarian

  # Latency fallback
  max_latency_ms: 100
  fallback_indicators:
    - rsi  # Keep RSI always
    # Drop volume, EMA if over budget

  # Signal defaults
  default_time_horizon_sec: 300  # 5 minutes
  default_order_intent: MAKER_LIMIT
  min_confidence_threshold: 0.58  # From SPEC-000
```

**Effort:** 0.5 days

---

### Task 4.6: Unit Tests (`tests/unit/test_ta_agent.py`)

**Test Coverage:**
- Indicator computation matches TA-Lib reference
- Contrarian logic adjusts probability correctly
- Output schema validates against StrategySignal contract
- Latency guard triggers fallback when >100ms
- All contract fields present and correct types

**Key Tests:**
```python
def test_compute_rsi_matches_talib():
    """RSI computation matches TA-Lib reference."""

def test_contrarian_logic_divergence():
    """5% divergence triggers contrarian adjustment."""

def test_signal_contract_compliance():
    """All StrategySignal fields present and valid."""

def test_latency_fallback():
    """Drops volume/EMA when over 100ms budget."""
```

**Effort:** 1.5 days

---

### Task 4.7: Integration Tests (`tests/integration/test_ta_agent.py`)

**Test Coverage:**
- TA reads from Redis (mock price/odds)
- TA writes `signal:ta:{market_id}` with correct schema
- Signal conforms to StrategySignal contract
- Latency <100ms for configured indicator set
- Cost model integration works end-to-end

**Key Tests:**
```python
def test_ta_reads_redis_writes_signal(fakeredis):
    """TA reads price/odds, writes signal to Redis."""

def test_ta_latency_budget(fakeredis):
    """TA completes cycle within 100ms."""

def test_ta_cost_model_integration(fakeredis):
    """expected_cost_bps populated from cost model."""
```

**Effort:** 1 day

---

## 5. Acceptance Criteria (SPEC-002 §7)

| AC | Description | Status |
|----|-------------|--------|
| AC-01 | Signal written to Redis with all Strategy PRD §2 fields within 100ms | ✅ In scope |
| AC-02 | Only configured indicators computed; tags for audit trail | ✅ In scope |
| AC-03 | Contrarian logic when odds diverge from TA probability | ✅ In scope |
| AC-04 | OpenRouter regime async fallback | ⏸️ Deferred (Should priority) |
| AC-05 | Executor can consume signal fields (contract compliance) | ✅ In scope |

**Phase 3 Gate:** "TA produces inputs" ✅ (AC-01, AC-02, AC-03, AC-05 sufficient)

---

## 6. Data Flow

```
Redis: price:btc:1m (sorted set) ──┐
Redis: market:{id}:odds (hash)   ──┼──> TA Agent ──> Indicators (RSI, EMA, vol)
Config: ta_agent.* (yaml)        ──┘                      ↓
                                                   Contrarian Logic
                                                           ↓
                                                   Cost Model Integration
                                                           ↓
                                                   StrategySignal Builder
                                                           ↓
                                              Redis: signal:ta:{market_id} (hash)
```

---

## 7. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| TA-Lib latency >100ms | High | Fallback indicator set; measure on real data |
| Contrarian logic untested on live odds | Medium | Unit tests with mock divergence scenarios |
| Cost model missing book data | High | Integration test with realistic book snapshots |
| Redis read latency spikes | Medium | Use BaseAgent latency guard (skip cycle if over) |

---

## 8. Timeline & Effort

| Task | Effort | Dependencies |
|------|--------|--------------|
| 4.1 TA Agent Class | 2 days | BaseAgent, contracts |
| 4.2 Indicator Module | 1 day | TA-Lib install |
| 4.3 Contrarian Module | 0.5 days | - |
| 4.4 Signal Builder | 1 day | Cost model, contracts |
| 4.5 Configuration | 0.5 days | - |
| 4.6 Unit Tests | 1.5 days | Indicators, contrarian |
| 4.7 Integration Tests | 1 day | fakeredis, full pipeline |

**Total Effort:** ~7.5 days (1.5 weeks)

---

## 9. Success Criteria

**Technical:**
- ✅ All unit tests pass (>80% coverage per SPEC-000 NFR-08)
- ✅ All integration tests pass
- ✅ Latency <100ms for RSI+EMA+volume on realistic data
- ✅ Signal contract validation (all fields, correct types)

**Functional:**
- ✅ TA agent runs on 5-minute cycle without errors
- ✅ Contrarian logic triggers on 5%+ divergence
- ✅ expected_cost_bps matches cost model output
- ✅ Executor can read and parse signal (validated in Phase 4)

**Gate Pass:**
- ✅ Phase 3 Gate: "TA produces inputs" (signal written to Redis)

---

## 10. Next Steps After Completion

1. **Update documentation:**
   - Mark SPEC-002 as ✅ in roadmap
   - Add TA agent to snag list if issues found
   - Update lessons learned with TA-specific notes

2. **Proceed to Task 8:**
   - Risk Management Agent (SPEC-003)
   - Integrates with TA output + STRAT-004 liquidity checks

3. **Phase 3 UAT:**
   - After all 3 agents complete (TA, Risk, Narrative)
   - Create Phase 3 UAT plan
   - Run gate tests

---

## 11. Open Questions

| # | Question | Owner | Resolution |
|---|----------|-------|------------|
| 1 | Which price feed to use (btc:1m, eth:1m, or market-specific)? | TA Dev | Use btc:1m as primary; add market-specific later |
| 2 | How to estimate expected_fill_prob from liquidity? | TA + Risk | Use liquidity checker's eligibility as proxy (100% if eligible, 0% if not); refine in Phase 4 |
| 3 | Contrarian divergence threshold (5% too high/low)? | Strategy | Start with 5%; tune based on backtest in Phase 5 |

---

**Ready to implement.** ✅
