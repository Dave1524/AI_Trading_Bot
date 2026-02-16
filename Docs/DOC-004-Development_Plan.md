# PolyScalper AI — Development Plan

**Status:** Living document — updated after each Claude Code session.
**Created:** 2026-02-14
**Last updated:** 2026-02-16

---

## 1. Cross-Spec Contracts Registry

These 5 data contracts flow between specs and will be implemented as a shared `src/contracts/` Python package during SPEC-000. Every later spec imports from this single source of truth.

### 1.1 Redis Key Schema (Defined by SPEC-000, consumed by all specs)

| Key Pattern | Type | Writer | Reader(s) |
|-------------|------|--------|-----------|
| `market:{id}:odds` | Hash | Data Pipeline | TA, Executor |
| `market:{id}:liquidity` | String (JSON) | Data Pipeline | Risk, Cost Model |
| `price:btc:1m` | Sorted Set | Data Pipeline | TA |
| `system:data_stale` | String | Data Pipeline | Risk, Executor, Monitor |
| `signal:ta:{market_id}` | Hash | TA Agent | Executor |
| `signal:narrative:{market_id}` | Hash | Narrative Agent | Executor (optional) |
| `risk:portfolio` | Hash | Risk Manager | Executor |
| `trade:log:{trade_id}` | Hash | Executor | Risk, Meta-Learner |
| `learner:weights:current` | Hash | Meta-Learner | Executor |
| `system:health:{agent}` | String (TTL) | All agents | Monitor |

### 1.2 CostModelOutput (Defined by STRAT-003 §5, consumed by STRAT-002, SPEC-004, SPEC-006)

```python
@dataclass
class CostModelInput:
    book_depth_bps: float
    book_imbalance: float          # [0.0, 1.0] bid_vol / (bid_vol + ask_vol)
    order_size: float
    order_intent: OrderIntent      # MAKER_LIMIT | TAKER_MARKET | TAKER_LIMIT

@dataclass
class CostModelOutput:
    spread_bps: float              # best_ask - best_bid
    fee_bps: float                 # platform + maker/taker from config
    slippage_bps: float            # order size vs book depth
    impact_bps: float              # liquidity + historical slippage
    gas_usd: float                 # estimated gas for lifecycle
    gas_bps: float                 # gas_usd converted to bps vs position size
    expected_cost_bps: float       # sum of all bps components
```

### 1.3 LiquiditySnapshot (Defined by STRAT-004 §5, consumed by SPEC-003, STRAT-003)

```python
@dataclass
class LiquiditySnapshot:
    mid_price: float
    available_liquidity_usd: float # liquidity within 2% of mid
    depth_bps: float               # aggregate depth in bps from mid
    imbalance: float               # [0.0, 1.0] bid_vol / (bid_vol + ask_vol)
    depth_l2_breakdown: dict | None  # optional L2 breakdown

@dataclass
class LiquidityConfig:
    min_liquidity_usd: float = 5000.0
    max_position_pct_of_liquidity: float = 0.01
    max_impact_pct: float = 0.005
    slippage_rolling_window_trades: int = 50
    slippage_alert_pct: float = 0.01
    liquidity_increase_on_breach_multiplier: float = 1.25
```

### 1.4 StrategySignal (Defined by STRAT-002 §5, consumed by SPEC-004)

```python
class MarketState(str, Enum):
    RANGE = "RANGE"
    TREND_UP = "TREND_UP"
    TREND_DOWN = "TREND_DOWN"
    VOLATILITY_EXPANSION = "VOLATILITY_EXPANSION"
    VOLATILITY_COMPRESSION = "VOLATILITY_COMPRESSION"

class OrderIntent(str, Enum):
    MAKER_LIMIT = "MAKER_LIMIT"
    TAKER_MARKET = "TAKER_MARKET"
    TAKER_LIMIT = "TAKER_LIMIT"

@dataclass
class InvalidationRules:
    price_below: float | None = None
    price_above: float | None = None
    time_expiry_sec: int = 0
    time_in_trade_exit_sec: int = 0
    volatility_exceeds_atr_mult: float | None = None

@dataclass
class StrategySignal:
    market_state: MarketState                # REQUIRED
    setup_id: str                            # REQUIRED (wyckoff_spring, upthrust, bos_retest)
    direction: str                           # YES | NO
    probability: float                       # [0.0, 1.0] predicted win prob
    confidence: float                        # [0.0, 1.0] confidence in estimate
    expected_edge_bps: float                 # edge before costs
    expected_cost_bps: float                 # total cost per STRAT-003
    ev_after_costs_bps: float                # expected_edge_bps - expected_cost_bps
    expected_fill_prob: float                # [0.0, 1.0] fill probability
    time_horizon_sec: int                    # intended holding horizon
    invalidations: InvalidationRules
    order_intent: OrderIntent
    tags: list[str]                          # MUST include setup_id
```

### 1.5 TradeLog (Defined by SPEC-000 §5 + SPEC-004 §5, consumed by SPEC-006, STRAT-005, STRAT-003)

```python
@dataclass
class TradeLog:
    market_id: str
    direction: str                           # YES | NO
    size: float
    outcome: str                             # win | loss | abstain
    pnl_pct: float
    timestamp_placed: float                  # epoch
    expected_cost_bps: float
    realized_cost_bps: float
    order_intent: OrderIntent                # MAKER_LIMIT | TAKER_MARKET | TAKER_LIMIT
    filled: bool
    timestamp_fill: float | None             # epoch, when applicable
```

---

## 2. Implementation Order

14 tasks across 6 phases. Order matches [DOC-005-Roadmap.md](./DOC-005-Roadmap.md).

| # | Phase | Spec | Task | Dependencies |
|---|-------|------|------|-------------|
| 1 | 1 - Foundation | **SPEC-000** | Architecture foundation: protocol, Redis schema, failure modes, config, orchestration, `src/contracts/` package | None |
| 2 | 1 - Foundation | **SPEC-001** | Data pipeline: Polymarket odds/liquidity, WebSocket price feeds, Redis keys, market universe | SPEC-000 |
| 3 | 1 - Foundation | **SPEC-007** | OpenRouter integration: LLM routing, cost caps, fallback | SPEC-000 |
| 4 | 2 - Strategy Foundations | **STRAT-001** | Alpha hypotheses: odds-lag, Wyckoff spring/upthrust, BOS+retest detection rules | SPEC-001 |
| 5 | 2 - Strategy Foundations | **STRAT-003** | Edge model: cost computation (spread, fees, slippage, impact, gas), EV/break-even, Monte Carlo gate, LLM cost cap | SPEC-001, STRAT-004 |
| 6 | 2 - Strategy Foundations | **STRAT-004** | Liquidity rules: min $5k, 1% position cap, slippage monitoring, impact rejection, per-market config | SPEC-001 |
| 7 | 3 - Agents | **SPEC-002** | Technical Analyst agent: Wyckoff patterns, TA signals via pandas/TA-Lib | SPEC-001, STRAT-001 |
| 8 | 3 - Agents | **SPEC-003** | Risk Manager agent: position sizing, loss caps, STRAT-004 liquidity/impact integration | STRAT-004 |
| 9 | 3 - Agents | **SPEC-005** | Narrative Detection agent: Haiku-tier LLM, async, STRAT-003 cost cap | SPEC-007, STRAT-003 |
| 10 | 4 - Signal Playbook | **STRAT-002** | Strategy signal contract + PA/Wyckoff playbook: Spring, Upthrust, BOS+Retest → normalized StrategySignal | SPEC-002, STRAT-003, STRAT-004 |
| 11 | 5 - Backtester & Executor | **SPEC-006** | Meta-Learner & Backtester: CLOB replay, trade log, Monte Carlo, calibration | STRAT-002, STRAT-003 |
| 12 | 5 - Backtester & Executor | **SPEC-004** | Trader/Executor: consume StrategySignal, enforce edge-cost buffer, place/cancel/monitor orders, log realized cost | STRAT-002, STRAT-003, SPEC-003 |
| 13 | 6 - Metrics & Infra | **STRAT-005** | Success metrics: win rate, 30-day profitability, cost per trade, learning improvement, pre-live reliability gate | SPEC-006, SPEC-004 |
| 14 | 6 - Metrics & Infra | **SPEC-008** | Infrastructure & deployment: Docker, dashboard (expose STRAT-005 metrics), alerts | All prior specs |

---

## 3. Phase Gate Checklists

### Phase 1 — Foundation & Data

**Gate:** Data flows into Redis, config loads, OpenRouter responds.

| # | Check | Test Command | Pass? |
|---|-------|-------------|-------|
| 1 | Config loads with canonical param names, overrides work | `pytest tests/unit/test_config.py` | YES |
| 2 | Redis keys `market:*`, `price:*` populated from data pipeline | `pytest tests/integration/test_data_pipeline.py` | YES |
| 3 | Data ingestion latency < 50ms | `pytest tests/integration/test_data_pipeline_latency.py` | YES |
| 4 | OpenRouter responds, cost logged, daily cap enforced | `pytest tests/integration/test_openrouter.py` | YES |
| 5 | All agents publish heartbeats to `system:health:{agent}` | `pytest tests/e2e/test_heartbeat_pipeline.py` | YES |
| 6 | Failure mode: data staleness > 30s triggers HALT | `pytest tests/integration/test_data_pipeline.py -k stale` | YES (system:data_stale) |

### Phase 2 — Strategy Foundations

**Gate:** Cost model + liquidity checks runnable per market/cycle (no execution).

| # | Check | Test Command | Pass? |
|---|-------|-------------|-------|
| 1 | Hypothesis evaluator outputs active/inactive per alpha | `pytest tests/unit/test_hypotheses.py tests/integration/test_hypotheses_evaluator.py` | YES |
| 2 | CostModelOutput computes expected_cost_bps correctly | `pytest tests/unit/test_cost_model.py` | YES |
| 3 | LiquiditySnapshot populated, eligibility per market | `pytest tests/unit/test_liquidity.py` | YES |
| 4 | Markets below $5k liquidity rejected | `pytest tests/unit/test_liquidity.py -k min_liquidity` | YES |
| 5 | Impact > 0.5% triggers rejection | `pytest tests/unit/test_liquidity.py -k impact_rejection` | YES |

### Phase 3 — Agents

**Gate:** TA, Risk, Narrative write signals to Redis.

| # | Check | Test Command | Pass? |
|---|-------|-------------|-------|
| 1 | TA writes `signal:ta:{market_id}` from price data (< 100ms) | `pytest tests/integration/test_ta_agent.py` | |
| 2 | Risk writes `risk:portfolio` with approve/veto (< 50ms) | `pytest tests/integration/test_risk_agent.py` | |
| 3 | Narrative writes `signal:narrative:{market_id}` async | `pytest tests/integration/test_narrative_agent.py` | |
| 4 | LLM never on critical path (TA→Risk→Executor) | `pytest tests/integration/test_critical_path.py` | |
| 5 | Risk enforces daily loss cap and drawdown circuit breaker | `pytest tests/unit/test_risk_rules.py` | |

### Phase 4 — Signal Playbook

**Gate:** StrategySignals emitted from price data.

| # | Check | Test Command | Pass? |
|---|-------|-------------|-------|
| 1 | StrategySignal contract fields all populated | `pytest tests/unit/test_strategy_signal.py` | |
| 2 | Wyckoff Spring playbook produces valid signals | `pytest tests/unit/test_playbook.py -k spring` | |
| 3 | Upthrust playbook produces valid signals | `pytest tests/unit/test_playbook.py -k upthrust` | |
| 4 | BOS+Retest playbook produces valid signals | `pytest tests/unit/test_playbook.py -k bos_retest` | |
| 5 | ev_after_costs_bps = expected_edge_bps - expected_cost_bps | `pytest tests/unit/test_strategy_signal.py -k ev` | |

### Phase 5 — Backtester & Executor

**Gate:** 500+ paper trades, go-live criteria met.

| # | Check | Test Command | Pass? |
|---|-------|-------------|-------|
| 1 | End-to-end: signals → orders → fills → trade log | `pytest tests/e2e/test_full_pipeline.py` | |
| 2 | Critical path < 500ms | `pytest tests/e2e/test_full_pipeline.py -k latency` | |
| 3 | 500+ paper trades completed | `pytest tests/e2e/test_paper_trading.py -k trade_count` | |
| 4 | Win rate > break-even (53-54%) over 500 trades | `pytest tests/e2e/test_paper_trading.py -k win_rate` | |
| 5 | Monte Carlo 95th %ile EV > 0 | `pytest tests/e2e/test_monte_carlo.py` | |
| 6 | 100-trade reliability: zero unrecoverable errors | `pytest tests/e2e/test_reliability.py` | |
| 7 | CLOB/signing validated (testnet or mock) | `pytest tests/integration/test_clob_signing.py` | |
| 8 | Executor enforces `ev_after_costs_bps > min_buffer` | `pytest tests/unit/test_executor_rules.py` | |

### Phase 6 — Metrics & Infrastructure

**Gate:** Dashboard live, Docker deployment works.

| # | Check | Test Command | Pass? |
|---|-------|-------------|-------|
| 1 | Dashboard shows PnL, agent health, trade log | `pytest tests/e2e/test_dashboard.py` | |
| 2 | Metrics match manual calculation for subset | `pytest tests/unit/test_metrics.py` | |
| 3 | Docker compose up runs full paper pipeline | `docker compose up -d && pytest tests/e2e/test_docker.py` | |
| 4 | Cost per trade < $0.005 verified | `pytest tests/unit/test_metrics.py -k cost_per_trade` | |
| 5 | New dev can run pipeline from docs alone | Manual walkthrough | |

---

## 4. Shared Infrastructure Inventory

Tracks reusable modules created during implementation. Updated after each session.

| Module | Created In | Location | Used By |
|--------|-----------|----------|---------|
| Contracts package | SPEC-000 | `src/contracts/` | All specs |
| Config loader | SPEC-000 | `src/config/` | All specs |
| Redis helpers | SPEC-000 | `src/redis_layer/` | All specs |
| Utils (time, logging) | SPEC-000 | `src/utils/` | All specs |
| Base agent class | SPEC-000 | `src/agents/base.py` | SPEC-001–005 |
| Test fixtures (Redis mock, config) | SPEC-000 | `tests/conftest.py` | All tests |
| Data pipeline (Polymarket, price feed) | SPEC-001 | `src/data_pipeline/` | SPEC-002–006 |
| OpenRouter wrapper (LLM routing, cost cap, fallback) | SPEC-007 | `src/openrouter/` | SPEC-002, SPEC-005, SPEC-006 |
| Hypothesis evaluator (odds-lag, Wyckoff, BOS+retest), setup registry | STRAT-001 | `src/hypotheses/` | STRAT-002, SPEC-006 |
| Edge model (cost, break-even, Monte Carlo gate) | STRAT-003 | `src/edge_model/` | STRAT-002, SPEC-004, SPEC-006 |
| Liquidity checker (eligibility, cap, impact, per-market), slippage tracker | STRAT-004 | `src/liquidity/` | SPEC-003, STRAT-002, SPEC-004 |

*More entries will be added as implementation progresses.*

---

## 5. Implementation Log

Updated after each Claude Code session.

| Date | Session | Spec(s) | What Was Built | Files Created/Modified | Deviations | Decisions |
|------|---------|---------|----------------|----------------------|------------|-----------|
| 2026-02-14 | 0 | — | Created DOC-004-Development_Plan.md, updated CLAUDE.md | `Docs/DOC-004-Development_Plan.md`, `CLAUDE.md` | None | Per-spec plans created JIT, not pre-written |
| 2026-02-14 | 1 | SPEC-000 | Architecture foundation: contracts, config, redis_layer, base agent, utils, tests (106 tests, 84% coverage) | `.gitignore`, `.env.example`, `requirements.txt`, `requirements-dev.txt`, `setup.py`, `config/defaults.yaml`, `src/contracts/`, `src/config/`, `src/redis_layer/`, `src/agents/base.py`, `src/utils/`, `tests/` | Renamed `src/redis/` to `src/redis_layer/` to avoid collision with `redis` pip package; used absolute imports within `src/` | Dataclasses for contracts, fakeredis for unit tests, background thread for heartbeat |
| 2026-02-14 | 2 | SPEC-001 | Data acquisition pipeline: Polymarket Gamma client, Binance WebSocket price feed, PipelineAgent, staleness handling, config extensions | `config/defaults.yaml`, `src/config/`, `src/redis_layer/keys.py`, `src/data_pipeline/`, `requirements.txt`, `pyproject.toml`, `tests/unit/test_*.py`, `tests/integration/test_data_pipeline*.py` | Gamma API used (TheGraph deferred); Binance primary price feed | 141 tests pass; system:data_stale key for halt signal |
| 2026-02-14 | 3 | SPEC-007 | OpenRouter integration: API wrapper, task-type routing (regime/sentiment/reflection), daily spend cap, timeout/fallback, exponential backoff, alert >5 min unreachable | `config/defaults.yaml`, `src/config/schema.py`, `src/openrouter/`, `tests/unit/test_openrouter_*.py`, `tests/integration/test_openrouter.py` | In-memory daily spend (Redis optional later); alert via log for now | 164 tests pass; Phase 1 gate 4 YES |
| 2026-02-15 | 4 | STRAT-001 | Alpha hypotheses validation: Hypothesis/HypothesisResult/ValidationRecord/SetupRegistry contracts, HypothesisEvaluatorInput, evaluator (odds_lag, wyckoff_spring, upthrust, bos_retest), config thresholds, deterministic feature computation | `src/contracts/hypothesis.py`, `src/contracts/__init__.py`, `src/config/schema.py`, `src/config/loader.py`, `config/defaults.yaml`, `src/hypotheses/`, `tests/unit/test_hypotheses.py`, `tests/integration/test_hypotheses_evaluator.py` | Added odds_lag to setup registry (4 setups) so odds-lag hypothesis has valid setup_id | 187 tests pass; Phase 2 gate 1 YES |
| 2026-02-16 | 5 | STRAT-003 | Edge model: CostModelConfig, compute_cost (spread/fee/slippage/impact/gas), p_break_even, ev_ok, monte_carlo_gate_passed; config cost_model section; unit tests for cost, break-even, gate | `src/config/schema.py`, `src/config/loader.py`, `config/defaults.yaml`, `src/edge_model/`, `tests/unit/test_cost_model.py`, `tests/unit/test_break_even.py`, `tests/unit/test_monte_carlo_gate.py`, `tests/unit/test_config.py` | Implemented without STRAT-004 (uses pipeline liquidity + config); LLM cap remains in SPEC-007; Monte Carlo runner deferred to SPEC-006 | 205 tests pass; Phase 2 gate 2 YES |
| 2026-02-16 | 6 | STRAT-004 | Liquidity awareness: SlippageRecord + LiquidityCheckResult contracts, LiquidityChecker (eligibility, position cap, impact rejection, per-market config), SlippageTracker (rolling window, breach detection, adaptive thresholds) | `src/contracts/liquidity.py`, `src/contracts/__init__.py`, `src/liquidity/__init__.py`, `src/liquidity/checker.py`, `src/liquidity/slippage_tracker.py`, `tests/unit/test_liquidity.py` | Impact checked on capped size (cap then impact); breach fires once per threshold crossing (not per record); min_sample=20 before breach | 233 tests pass; Phase 2 gates 3, 4, 5 YES |

---

## 6. Session Workflow Template

Standard steps for each spec implementation session:

### Before Coding

1. **Read target spec** — from `Docs/Architecture_Specs/` (SPEC-000–008) or `Docs/Strategy_Specs/` (STRAT-001–005) for the current task
2. **Read CLAUDE.md** — for project conventions and critical parameters
3. **Read this DOC-004-Development_Plan.md** — for contracts, dependencies, and prior session context
4. **Read existing `src/contracts/`** — to use established data shapes
5. **Create session plan** — identify acceptance criteria, files to create/modify, test approach

### During Coding

6. **Build against acceptance criteria** — implement per spec §7 (or equivalent AC section)
7. **Use contracts from `src/contracts/`** — never redefine data shapes locally
8. **Write tests alongside code** — unit tests first, integration tests for Redis flows
9. **Run pytest** — all tests green before considering the task done

### After Coding

10. **Update `src/contracts/`** — if new shared types were needed
11. **Run full test suite** — `pytest tests/` to catch regressions
12. **Update this DOC-004-Development_Plan.md** — add entry to Implementation Log (§5), update Shared Infrastructure (§4), mark Phase Gate checks (§3)
13. **Update `Docs/DOC-009-Lessons_Learned.md`** — add entry for this spec (what worked, avoid next time, context/token tips, for next spec)
14. **Update CLAUDE.md** — add new source paths if modules were created
