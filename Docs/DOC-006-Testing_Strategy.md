# PolyScalper AI — Testing Strategy

**Purpose:** Define the testing approach, gate types, and phase-by-phase UAT framework for PolyScalper. Gate-specific test scenarios are built and reviewed as each phase is reached.

**Companion:** [DOC-005-Roadmap](./DOC-005-Roadmap.md) (phase order and gates); [SPEC-000](./Architecture_Specs/SPEC-000-architecture-foundation.md) (NFR-08: 100% critical paths, > 80% overall coverage).

---

## 1. Overview & Principles

### Goals

- **Safety first:** Critical paths (Data → TA → Risk → Executor) and execution safety must have 100% test coverage.
- **Gate-driven:** Each phase has a defined gate; we do not proceed until the gate passes.
- **User acceptance at gates:** When reaching a gate, we define and run UAT scenarios to confirm features perform as expected from the operator/user perspective.
- **Traceability:** Every spec acceptance criterion maps to tests; every gate maps to UAT scenarios.

### Scope

- **Unit tests:** Per-component logic; owned by implementer.
- **Integration tests:** Cross-agent flows via Redis; mock external APIs where needed.
- **E2E tests:** Full pipeline with real or testnet data; paper mode for execution path.
- **UAT:** Gate-level validation by operator/trader persona; confirms "what's in place" and "how it performs."

---

## 2. Testing Pyramid

| Layer | Proportion | Focus | Owner |
|-------|------------|-------|-------|
| **Unit** | Largest | Pure logic, config, math, rules | Implementer |
| **Integration** | Medium | Redis flows, agent contracts, mocks | Dev / QA |
| **E2E** | Small | Full pipeline, paper mode, testnet | Dev / QA |
| **UAT** | Per gate | Scenarios by persona; pass/fail checklist | Product / Trader |

**Coverage targets (SPEC-000 NFR-08):**

- Critical paths: 100%
- Overall: > 80%

### Tiered Execution

Tests are split by tier and track. Use the narrowest command that covers what you changed.

| Command | What runs | When |
|---------|-----------|------|
| `make test` | Unit + integration, parallel (`-n auto`), no slow | Polymarket dev loop; HL cross-track check |
| `make test-unit` | Unit only, parallel | Active Polymarket coding |
| `make test-integration` | Integration only, parallel | After infra changes |
| `make test-slow` | Slow e2e only (500-trade sim, docker, heartbeat) | Before Polymarket PR/merge |
| `make test-all` | Full suite, parallel | CI |
| `make test-hl` | `tests/unit/test_hl_*.py` only, fast, no `hl_net` | Active HL development |
| `make test-hl-net` | Tests marked `@pytest.mark.hl_net` (testnet/mainnet calls) | Before HL go-live; never in CI |

**Slow tests** (marked `@pytest.mark.slow`): `test_paper_trading`, `test_reliability`, `test_btc_5min_24h_simulation`, `test_heartbeat_pipeline`, `test_docker`.

**HL network tests** (marked `@pytest.mark.hl_net`): any test requiring real HTTP or WS access to Hyperliquid testnet or mainnet.

---

## 3. Gate Types

| Type | Purpose | When | Pass Criteria |
|------|---------|------|---------------|
| **Technical** | All unit, integration, E2E tests for the phase pass | After implementation | Tests green; no regressions |
| **UAT** | Operator/trader validates feature behavior and outcomes | Before phase sign-off | UAT checklist all ✓ |

**Gate flow:** Technical tests pass → UAT scenarios defined (or reviewed) → UAT run → Gate pass.

When reaching a gate, we:
1. Review this strategy.
2. Build or refine gate-specific UAT scenarios (per phase template below).
3. Run UAT and record outcomes.
4. Proceed only when gate passes.

---

## 4. Phase-by-Phase Gate Framework

Each phase has a gate. The structure below defines what we build at each gate. **Gate-specific UAT scenarios are drafted when the phase is reached.**

### Phase 1 — Foundation & Data

**Gate:** Data pipeline and config available for cost model and playbook.

**Specs:** SPEC-000, SPEC-001, SPEC-007.

| Element | Content |
|---------|---------|
| **Prerequisites** | SPEC-000 config, Redis schema, failure modes; SPEC-001 data pipeline; SPEC-007 OpenRouter wrapper |
| **In place** | Config loader with canonical param names; Redis keys `market:*`, `price:*` populated; OpenRouter reachable and capped |
| **Performance bar** | Data ingestion < 50ms (async); config load < 100ms; OpenRouter fallback on timeout |
| **UAT scenarios** | *Defined when Phase 1 gate is reached* |

**UAT template (to fill at gate review):**

| # | Scenario | Expected outcome | Pass? |
|---|----------|------------------|-------|
| 1 | Load config with defaults; override one param | Canonical names used; override applied | |
| 2 | Connect Data Pipeline to Polygon RPC + WebSocket | `market:*`, `price:*` keys populated within latency budget | |
| 3 | Call OpenRouter with test prompt | Response returned; cost logged; daily cap enforced | |
| 4 | Run Data Pipeline end-to-end | All expected keys present; no crashes; heartbeat written | |

---

### Phase 2 — Strategy Foundations (no execution)

**Gate:** Cost model and liquidity checks can run per market/cycle; no orders yet.

**Specs:** STRAT-001, STRAT-003, STRAT-004.

| Element | Content |
|---------|---------|
| **Prerequisites** | Alpha hypotheses detection rules; edge model (cost, EV, break-even); liquidity rules |
| **In place** | Hypothesis evaluator outputs active/inactive; cost model computes expected_cost_bps; liquidity eligibility per market |
| **Performance bar** | Hypothesis evaluation deterministic; cost computation per STRAT-003 |
| **UAT scenarios** | *Defined when Phase 2 gate is reached* |

**UAT scenarios:** See [UAT/DOC-013-Phase2-UAT.md](UAT/DOC-013-Phase2-UAT.md) for full runbook.

| # | Scenario | Expected outcome | Pass? |
|---|----------|------------------|-------|
| 1 | Hypothesis evaluator deterministic output (STRAT-001 AC-01, AC-06) | 4 hypotheses evaluated; same input → same features/active; all setup_ids in registry | |
| 2 | No hypothesis activates when market_state undefined (STRAT-001 AC-05) | All hypotheses return active=False; no signal emitted | |
| 3 | Hypothesis drop on negative net EV (STRAT-001 AC-04) | Negative net_ev_bps over ≥500 trades → flagged for drop; below sample min → not dropped | |
| 4 | Cost model computes expected_cost_bps (STRAT-003 AC-01) | expected_cost_bps = sum of components; hand-calc verified; maker/taker fees correct | |
| 5 | Cost model edge cases (STRAT-003 §6) | Empty book → rejected; impact over bound → rejected; zero liquidity → rejected | |
| 6 | Break-even and EV validation (STRAT-003 AC-02) | p_break_even increases with cost; ev_ok True only when p > p_break_even | |
| 7 | Liquidity eligibility + position cap (STRAT-004 AC-01, AC-02) | $4k market rejected; $150 position on $10k capped to $100 | |
| 8 | Slippage 25% threshold increase (STRAT-004 AC-03) | 1.2% avg slippage → breach; $5k → $6.25k threshold; previously-OK market rejected | |
| 9 | Impact estimation and rejection (STRAT-004 AC-04) | Impact >0.5% → rejected; boundary 0.5% → passes | |
| 10 | Per-market config stricter settings (STRAT-004 AC-05) | Thin market override applied; global defaults used without override | |

**UAT log:** [UAT/DOC-014-Phase2-UAT-Log.md](UAT/DOC-014-Phase2-UAT-Log.md)

---

### Phase 3 — Agents (pre-Executor)

**Gate:** TA, Risk, Narrative produce inputs; no unified strategy signal or execution.

**Specs:** SPEC-002, SPEC-003, SPEC-005.

| Element | Content |
|---------|---------|
| **Prerequisites** | TA agent writes `signal:ta:*`; Risk writes `risk:portfolio`; Narrative writes `signal:narrative:*` |
| **In place** | TA consumes price data; Risk enforces caps and veto; Narrative runs async; no Executor yet |
| **Performance bar** | TA < 100ms; Risk < 50ms; LLM never on critical path |
| **UAT scenarios** | *Defined when Phase 3 gate is reached* |

**UAT scenarios:** See [UAT/DOC-015-Phase3-UAT.md](UAT/DOC-015-Phase3-UAT.md) for full runbook.

| # | Scenario | Expected outcome | Pass? |
|---|----------|------------------|-------|
| 1 | TA writes Strategy Signal Contract to Redis (SPEC-002 AC-01, AC-05) | signal:ta:{market_id} Hash written with all contract fields; Executor can use expected_cost_bps, expected_fill_prob | |
| 2 | TA respects configured indicators (SPEC-002 AC-02) | Only RSI/EMA/volume computed per config; tags for auditability | |
| 3 | TA < 100ms latency (SPEC-002 AC-01, NFR-01) | Signal generation within 100ms; fallback reduces indicator set if over | |
| 4 | TA contrarian logic on odds divergence (SPEC-002 AC-03) | Contrarian bias when Polymarket odds diverge > threshold; tags include `contrarian` | |
| 5 | TA cost model integration (SPEC-002 AC-05) | expected_cost_bps from cost model; expected_fill_prob from liquidity check | |
| 6 | Risk writes risk:portfolio < 50ms (SPEC-003 AC-01, NFR-01) | risk:portfolio Hash with status/reason within 50ms | |
| 7 | Risk daily loss cap 3% veto (SPEC-003 AC-02) | Daily loss ≥ 3% → status = veto, reason = daily_cap | |
| 8 | Risk consecutive loss + drawdown breaker (SPEC-003 AC-03, AC-04) | 5 losses/15 min → cooldown veto; 24h loss > 5% → safe mode veto | |
| 9 | Risk position size caps (SPEC-003 AC-06) | Size capped to min(0.5% capital, 1% liquidity); veto or reduce with reason | |
| 10 | Narrative async signal < 5000ms (SPEC-005 AC-01) | signal:narrative:{market_id} written async; never blocks critical path | |
| 11 | Narrative weight 0 + fallback neutral (SPEC-005 AC-02, AC-03) | Weight 0 → Executor ignores; fallback → neutral bias, no error | |
| 12 | Narrative never on critical path (SPEC-005 AC-01, AC-04) | Critical path latency unchanged; 30s timer loop; works without scraping | |

**UAT log:** [UAT/DOC-016-Phase3-UAT-Log.md](UAT/DOC-016-Phase3-UAT-Log.md)

---

### Phase 4 — Strategy Signal & Playbook

**Gate:** Pipeline can produce StrategySignals; Executor not yet placing orders.

**Specs:** STRAT-002.

| Element | Content |
|---------|---------|
| **Prerequisites** | Playbook (Wyckoff Spring, Upthrust, BOS+Retest); StrategySignal with all contract fields |
| **In place** | Raw data → playbook → StrategySignal; expected_cost_bps, expected_fill_prob, etc. |
| **Performance bar** | Signal emission deterministic; contract fields populated |
| **UAT scenarios** | *Defined when Phase 4 gate is reached* |

**UAT template (to fill at gate review):**

| # | Scenario | Expected outcome | Pass? |
|---|----------|------------------|-------|
| 1 | | | |
| 2 | | | |
| 3 | | | |

---

### Phase 5 — Backtester & Executor

**Gate:** End-to-end signals → orders → fills → trade log. Run backtest and paper trading to satisfy STRAT-003 go-live gate (500 trades, break-even, Monte Carlo 95th %ile).

**Specs:** SPEC-006, SPEC-004, STRAT-003, STRAT-005.

| Element | Content |
|---------|---------|
| **Prerequisites** | Meta-Learner (CLOB replay, Monte Carlo); Executor (paper + live path); trade log contract |
| **In place** | Full pipeline in paper mode; 500+ paper trades; 100-trade reliability gate (0 errors); Monte Carlo pass |
| **Performance bar** | Critical path < 500ms; Executor fusion < 100ms; paper mode logs only |
| **UAT scenarios** | See [UAT/DOC-018-Phase5-UAT.md](UAT/DOC-018-Phase5-UAT.md) for full runbook. |

**UAT scenarios:**

| # | Scenario | Expected outcome | Pass? |
|---|----------|------------------|-------|
| 1 | End-to-end: signals → orders → fills → trade log (paper mode) | Executor writes trade:log:*; no CLOB submit | |
| 2 | Critical path < 500ms | Executor cycle completes in under 500ms | |
| 3 | 500+ paper trades completed | One cycle produces ≥ 500 trade log entries | |
| 4 | Win rate > break-even (53–54%) over 500 trades | Win rate ≥ 53% with deterministic seed | |
| 5 | Monte Carlo 95th %ile EV > 0 | Gate passes with positive-EV logs; fails when below break-even | |
| 6 | 100-trade reliability: zero unrecoverable errors | No exceptions; ≥ 100 trade logs in one cycle | |
| 7 | CLOB/signing validated (testnet or mock) | All CLOB adapter unit tests pass; idempotency, slippage | |
| 8 | Executor enforces ev_after_costs_bps > min_buffer | Consumption rule rejects when at or below buffer | |
| 9 | Slippage > 1% reject; no trade log from that path | Zero trade log when mock returns slippage > 1% | |
| 10 | Signal fusion: weighted voting and confidence threshold | Fusion uses weights; abstain ≤ 0.58; one decision per market | |
| 11 | Trade log contract for Meta-Learner | Trade log Hash has required fields; round-trip and Redis write | |
| 12 | Meta-Learner reads trade log and writes weights | Learner updates learner:weights:current; integration tests pass | |

**UAT log:** [UAT/DOC-019-Phase5-UAT-Log.md](UAT/DOC-019-Phase5-UAT-Log.md)

---

### Phase 6 — Metrics & Infrastructure

**Gate:** Metrics reportable; system deployable and monitorable.

**Specs:** STRAT-005, SPEC-008.

| Element | Content |
|---------|---------|
| **Prerequisites** | Success metrics (win rate, cost per trade, learning); dashboard; Docker; alerts |
| **In place** | Dashboard shows PnL, agent health, trade log; new dev can run full paper pipeline |
| **Performance bar** | Metrics match manual calculation for subset; onboarding docs work |
| **UAT scenarios** | *Defined when Phase 6 gate is reached* |

**UAT template (to fill at gate review):**

| # | Scenario | Expected outcome | Pass? |
|---|----------|------------------|-------|
| 1 | | | |
| 2 | | | |
| 3 | | | |

---

## 5. Go-Live Gate (Consolidated)

Before enabling live trading, all of the following must pass. This gate is the intersection of STRAT-003, STRAT-005, SPEC-000, and SPEC-004.

| Requirement | Source | Criterion |
|-------------|--------|-----------|
| 500+ simulated trades | STRAT-003, SPEC-000 NFR-09 | Backtest + paper trading |
| Win rate > break-even (53–54%) | STRAT-003 | Over ≥500 trades |
| Monte Carlo 95th %ile EV > 0 | STRAT-003 | Parameterized to deployment capital |
| 100-trade reliability | STRAT-005 FR-05 | Zero unrecoverable errors |
| CLOB/signing validated | SPEC-004 FR-10 | Testnet or mock; no submit in paper mode |
| Walk-forward + OOS backtest | STRAT-005 AC-06, AC-07 | CLOB replay or orderbook fill sim; no resolution-only |

**UAT for go-live:** Run paper mode until all criteria above are satisfied; operator signs off.

---

## 6. Traceability

### Spec AC → Test Plan → Gate UAT

| Spec | Key ACs | Test Plan Section | Gate |
|------|---------|-------------------|------|
| SPEC-000 | AC-01 to AC-05 | §8 Unit/Integration/E2E | Phase 1 |
| SPEC-001 | AC-01 to AC-05 | §8 | Phase 1 |
| SPEC-007 | AC-01 to AC-05 | §8 | Phase 1 |
| STRAT-001 | AC-01 to AC-05 | §8 | Phase 2 |
| STRAT-003 | Break-even, Monte Carlo | §8 | Phase 2, 5 (go-live) |
| STRAT-004 | AC-01 to AC-03 | §8 | Phase 2 |
| SPEC-002 | AC-01 to AC-05 | §8 | Phase 3 |
| SPEC-003 | AC-01 to AC-05 | §8 | Phase 3 |
| SPEC-005 | AC-01 to AC-04 | §8 | Phase 3 |
| STRAT-002 | AC-01 to AC-05 | §8 | Phase 4 |
| SPEC-006 | AC-01 to AC-07 | §8 | Phase 5 |
| SPEC-004 | AC-01 to AC-07 | §8 | Phase 5 |
| STRAT-005 | AC-01 to AC-07 | §8 | Phase 5, 6 |
| SPEC-008 | AC-01 to AC-05 | §8 | Phase 6 |

### Document Updates

- When a phase is reached, update the relevant phase section with concrete UAT scenarios.
- After UAT run, record pass/fail and any deviations.
- Link gate outcomes to Roadmap phase completion.

---

## 7. Gate Review Process

When reaching a phase gate:

1. **Review** this Testing Strategy and the phase's UAT template.
2. **Build** gate-specific UAT scenarios (fill the template).
3. **Run** technical tests (unit, integration, E2E).
4. **Run** UAT; record outcomes.
5. **Sign off** only if all pass; otherwise remediate and re-run.
6. **Update** this document with the finalized UAT scenarios for future reference.

---

## 8. Hyperliquid Sprint Testing

### Overview

The HL track is a parallel workstream sharing `src/domain/`, `src/redis_layer/`, and the `system:data_stale` key with Polymarket, but with its own test conventions, mock patterns, and go-live gate.

**Key differences from Polymarket:**

| | Polymarket | Hyperliquid |
|---|---|---|
| Active dev command | `make test` | `make test-hl` |
| Slow/network marker | `@pytest.mark.slow` | `@pytest.mark.hl_net` |
| Go-live gate | 500-trade sim, Monte Carlo | Feed stability + order round-trip |
| Test file pattern | `tests/unit/test_*.py` | `tests/unit/test_hl_*.py` |

### Test Naming Convention

All HL unit tests live in `tests/unit/` with the `test_hl_` prefix:

| File | Content |
|---|---|
| `tests/unit/test_hl_clock.py` | `SystemClock` |
| `tests/unit/test_hl_domain_events.py` | Domain event dataclasses |
| `tests/unit/test_hl_feed_parser.py` | `FeedParser` (raw payload → domain event) |
| `tests/unit/test_hl_ws_client.py` | `WsClient` reconnect logic (future) |
| `tests/unit/test_hl_stream_writer.py` | `StreamWriter` Redis writes (future) |

### Pytest Marker: `hl_net`

Tests requiring real testnet or mainnet access must be marked:

```python
@pytest.mark.hl_net
def test_live_mid_prices():
    ...
```

`make test-hl` excludes `hl_net` tests. `make test-hl-net` runs them explicitly and is never called in CI.

### HTTP Mocking Pattern (HLInfoClient)

Use `responses` or `unittest.mock.patch` to mock `requests.get`. Never hit real endpoints in unit tests.

```python
import responses as resp

@resp.activate
def test_get_meta_parses_assets():
    resp.add(resp.GET, "https://api.hyperliquid-testnet.xyz/info",
             json={"universe": [{"name": "BTC", "szDecimals": 3, "maxLeverage": 50}]},
             status=200)
    client = HLInfoClient(config)
    meta = client.get_meta()
    assert meta.assets["BTC"].sz_decimals == 3
```

### WS Mocking Pattern (future — WsClient / FeedParser)

When `WsClient` is implemented, use `pytest-asyncio` with a mock WS connection:

```python
import pytest
from unittest.mock import AsyncMock, patch

@pytest.mark.asyncio
async def test_feed_parser_emits_trade_event():
    raw = '{"channel":"trades","data":[{"coin":"BTC","px":"65000.0","sz":"0.1"}]}'
    with patch("venues.hyperliquid.ws_client.websockets.connect") as mock_ws:
        mock_ws.return_value.__aenter__.return_value.recv = AsyncMock(return_value=raw)
        # assert domain Trade event emitted
```

Use `fakeredis` (already in `tests/conftest.py`) for all Redis assertions in HL tests.

### HL Go-Live Gate

Before enabling live HL order placement — replaces the Polymarket 500-trade sim gate for this track:

| Criterion | Threshold |
|---|---|
| Stable WS connection | 24h testnet uptime; reconnect tested |
| Feed latency P95 | `SystemClock.now_ms() − exchange_ts` < 50ms |
| Zero data gaps | No gap > 5s over any 1h window |
| Order round-trip | Place + ack + cancel on testnet; all fields validated |
| Clock skew gate | `SystemClock.skew_ok(threshold_ms=100)` passes consistently |
| `system:data_stale` gate | Never stuck at `"1"` in normal operation |
| `make test-hl` green | All HL unit tests pass |
| Track boundary | `grep -r "from contracts" src/venues/` returns nothing |
