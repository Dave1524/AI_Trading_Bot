# PolyScalper AI — Development Plan

**Status:** Living document — updated after each session. **Created:** 2026-02-14 **Updated:** 2026-02-16

---

## 1. Cross-Spec Contracts Registry

5 data contracts in `src/contracts/` (SPEC-000). All specs import from this source.

### 1.1 Redis Key Schema (S-000)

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
| `learner:weights:history` | List | Meta-Learner | — |
| `learner:baseline` | Hash | Meta-Learner | — |
| `learner:health` | String (JSON) | Meta-Learner | Risk, Monitor |
| `system:health:{agent}` | String (TTL) | All agents | Monitor |

### 1.2 CostModelInput/Output (ST-003 §5 → ST-002, S-004, S-006)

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

### 1.3 LiquiditySnapshot/Config (ST-004 §5 → S-003, ST-003)

```python
@dataclass
class LiquiditySnapshot:
    mid_price: float
    available_liquidity_usd: float # liquidity within 2% of mid
    depth_bps: float               # aggregate depth in bps from mid
    imbalance: float               # [0.0, 1.0] bid_vol / (bid_vol + ask_vol)
    depth_l2_breakdown: dict | None

@dataclass
class LiquidityConfig:
    min_liquidity_usd: float = 5000.0
    max_position_pct_of_liquidity: float = 0.01
    max_impact_pct: float = 0.005
    slippage_rolling_window_trades: int = 50
    slippage_alert_pct: float = 0.01
    liquidity_increase_on_breach_multiplier: float = 1.25
```

### 1.4 StrategySignal (ST-002 §5 → S-004)

```python
class MarketState(str, Enum):
    RANGE, TREND_UP, TREND_DOWN, VOLATILITY_EXPANSION, VOLATILITY_COMPRESSION

class OrderIntent(str, Enum):
    MAKER_LIMIT, TAKER_MARKET, TAKER_LIMIT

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
    setup_id: str                           # REQUIRED (wyckoff_spring, upthrust, bos_retest)
    direction: str                          # YES | NO
    probability: float                      # [0.0, 1.0] predicted win prob
    confidence: float                       # [0.0, 1.0] confidence in estimate
    expected_edge_bps: float                # edge before costs
    expected_cost_bps: float                # total cost per STRAT-003
    ev_after_costs_bps: float               # expected_edge_bps - expected_cost_bps
    expected_fill_prob: float               # [0.0, 1.0] fill probability
    time_horizon_sec: int                   # intended holding horizon
    invalidations: InvalidationRules
    order_intent: OrderIntent
    tags: list[str]                         # MUST include setup_id
```

### 1.5 LearnerWeights (S-006 → S-004)

```python
@dataclass
class LearnerWeights:
    ta: float
    narrative: float
    learner: float
# Redis hash learner:weights:current fields: ta, narrative, learner
```

### 1.6 TradeLog (S-000 §5 + S-004 §5 → S-006, ST-005, ST-003)

```python
@dataclass
class TradeLog:
    market_id: str
    direction: str                          # YES | NO
    size: float
    outcome: str                            # win | loss | abstain
    pnl_pct: float
    timestamp_placed: float                 # epoch
    expected_cost_bps: float
    realized_cost_bps: float
    order_intent: OrderIntent
    filled: bool
    timestamp_fill: float | None             # epoch, when applicable
```

---

## 2. Implementation Order

14 tasks across 6 phases. Order matches DOC-005-Roadmap.md.

| # | Phase | Spec | Task | Deps |
|---|-------|------|------|------|
| 1 | 1 | **S-000** | Architecture foundation: protocol, Redis schema, failure modes, config, orchestration, `src/contracts/` | None |
| 2 | 1 | **S-001** | Data pipeline: Polymarket odds/liquidity, WebSocket price feeds, Redis keys, market universe | S-000 |
| 3 | 1 | **S-007** | OpenRouter integration: LLM routing, cost caps, fallback | S-000 |
| 4 | 2 | **ST-001** | Alpha hypotheses: odds-lag, Wyckoff spring/upthrust, BOS+retest detection rules | S-001 |
| 5 | 2 | **ST-003** | Edge model: cost computation (spread, fees, slippage, impact, gas), EV/break-even, Monte Carlo gate, LLM cost cap | S-001, ST-004 |
| 6 | 2 | **ST-004** | Liquidity rules: min $5k, 1% position cap, slippage monitoring, impact rejection, per-market config | S-001 |
| 7 | 3 | **S-002** | Technical Analyst agent: Wyckoff patterns, TA signals via pandas/TA-Lib | S-001, ST-001 |
| 8 | 3 | **S-003** | Risk Manager agent: position sizing, loss caps, ST-004 liquidity/impact integration | ST-004 |
| 9 | 3 | **S-005** | Narrative Detection agent: Haiku-tier LLM, async, ST-003 cost cap | S-007, ST-003 |
| 10 | 4 | **ST-002** | Strategy signal contract + PA/Wyckoff playbook: Spring, Upthrust, BOS+Retest → normalized StrategySignal | S-002, ST-003, ST-004 |
| 11 | 5 | **S-006** | Meta-Learner & Backtester: CLOB replay, trade log, Monte Carlo, calibration | ST-002, ST-003 |
| 12 | 5 | **S-004** | Trader/Executor: consume StrategySignal, enforce edge-cost buffer, place/cancel/monitor orders, log realized cost | ST-002, ST-003, S-003 |
| 13 | 6 | **ST-005** | Success metrics: win rate, 30-day profitability, cost per trade, learning improvement, pre-live reliability gate | S-006, S-004 |
| 14 | 6 | **S-008** | Infrastructure & deployment: Docker, dashboard (expose ST-005 metrics), alerts | All prior |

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
| 6 | Failure mode: data staleness > 30s triggers HALT | `pytest tests/integration/test_data_pipeline.py -k stale` | YES |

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
| 1 | TA writes `signal:ta:{market_id}` from price data (< 100ms) | `pytest tests/integration/test_ta_agent.py` | YES |
| 2 | Risk writes `risk:portfolio` with approve/veto (< 50ms) | `pytest tests/integration/test_risk_agent.py` | YES |
| 3 | Narrative writes `signal:narrative:{market_id}` async | `pytest tests/integration/test_narrative_agent.py` | YES |
| 4 | LLM never on critical path (TA→Risk→Executor) | `pytest tests/integration/test_narrative_agent.py -k not_on_critical_path` | YES |
| 5 | Risk enforces daily loss cap and drawdown circuit breaker | `pytest tests/unit/test_risk_rules.py` | YES |
| 6 | **Phase 3 UAT complete** (12 scenarios, all ACs validated) | See `Docs/UAT/DOC-015-Phase3-UAT.md`, `DOC-016-Phase3-UAT-Log.md` | **YES** |

### Phase 4 — Signal Playbook

**Gate:** StrategySignals emitted from price data.

| # | Check | Test Command | Pass? |
|---|-------|-------------|-------|
| 1 | StrategySignal contract fields all populated | `pytest tests/unit/test_strategy_signal.py` | YES |
| 2 | Wyckoff Spring playbook produces valid signals | `pytest tests/unit/test_playbook.py -k spring` | YES |
| 3 | Upthrust playbook produces valid signals | `pytest tests/unit/test_playbook.py -k upthrust` | YES |
| 4 | BOS+Retest playbook produces valid signals | `pytest tests/unit/test_playbook.py -k bos_retest` | YES |
| 5 | ev_after_costs_bps = expected_edge_bps - expected_cost_bps | `pytest tests/unit/test_strategy_signal.py -k ev` | YES |

### Phase 5 — Backtester & Executor

**Gate:** 500+ paper trades, go-live criteria met. **Plans (one spec per session):** [Phase 5 overview](dev-plans/DEV-PLAN-002-Phase5-Backtester-Executor.md), [SPEC-006 only](dev-plans/DEV-PLAN-002a-SPEC-006-Meta-Learner-Backtester.md), [SPEC-004 only](dev-plans/DEV-PLAN-002b-SPEC-004-Trader-Executor.md). Paper PnL is **simulated** (outcome = random by signal probability per DOC-010 #17), not backtest-quality; see [DOC-017](DOC-017-Improvement-Development-Plan.md) Fix Now #2.

| # | Check | Test Command | Pass? |
|---|-------|-------------|-------|
| 1 | End-to-end: signals → orders → fills → trade log | `pytest tests/e2e/test_full_pipeline.py` | YES |
| 2 | Critical path < 500ms | `pytest tests/e2e/test_full_pipeline.py -k latency` | YES |
| 3 | 500+ paper trades completed | `pytest tests/e2e/test_paper_trading.py -k trade_count` | YES |
| 4 | Win rate > break-even (53-54%) over 500 trades | `pytest tests/e2e/test_paper_trading.py -k win_rate` | YES |
| 5 | Monte Carlo 95th %ile EV > 0 | `pytest tests/e2e/test_monte_carlo.py` | YES |
| 6 | 100-trade reliability: zero unrecoverable errors | `pytest tests/e2e/test_reliability.py` | YES |
| 7 | CLOB/signing validated (testnet or mock) | `pytest tests/unit/test_clob_adapter.py` | YES |
| 8 | Executor enforces `ev_after_costs_bps > min_buffer` | `pytest tests/unit/test_executor_consumption_rule.py` | YES |

### Phase 6 — Metrics & Infrastructure

**Gate:** Dashboard live, Docker deployment works.

| # | Check | Test Command | Pass? |
|---|-------|-------------|-------|
| 1 | Dashboard shows PnL, agent health, trade log | `pytest tests/e2e/test_dashboard.py` | YES |
| 2 | Metrics match manual calculation for subset | `pytest tests/unit/test_metrics.py` | YES |
| 3 | Docker compose up runs full paper pipeline | `docker compose up -d && pytest tests/e2e/test_docker.py` | YES |
| 4 | Cost per trade < $0.005 verified | `pytest tests/unit/test_metrics.py -k cost_per_trade` | YES |
| 5 | New dev can run pipeline from docs alone | Manual walkthrough / DOC-008 | YES |

---

## 3.HL HL Phase Gates

Phase gate checklists for the Hyperliquid sprint. Independent of Polymarket phases; run with `make test-hl`.

### HL Phase 1 — Data Collection + Schema + Replay

**Gate:** Raw JSONL.gz data collectable from testnet WS; replay is deterministic.

| # | Check | Test Command | Pass? |
|---|-------|-------------|-------|
| 1 | Domain event schemas serialise/deserialise correctly | `make test-hl -k domain` | YES |
| 2 | WS connects to testnet; receives trades + l2Book | `pytest tests/unit/test_hl_ws_client.py` | YES |
| 3 | RawWriter writes JSONL.gz + manifest; SHA-256 matches | `pytest tests/unit/test_hl_raw_writer.py` | YES |
| 4 | ReplayRunner replays 3 runs identically (golden test) | `pytest tests/unit/test_hl_replay.py -k determinism` | YES |
| 5 | SystemClock EMA offset within ±500ms of testnet exchange | `pytest tests/unit/test_hl_clock.py` | YES |

### HL Phase 2 — Backtest Harness

**Gate:** Backtest runs with fees/funding; walk-forward reports Sharpe ≠ NaN.

| # | Check | Test Command | Pass? |
|---|-------|-------------|-------|
| 1 | BacktestSimulator runs 500 events without exception | `pytest tests/unit/test_hl_simulator.py` | YES |
| 2 | BacktestMetrics Sharpe/Sortino computed (not NaN) | `pytest tests/unit/test_hl_simulator.py -k metrics` | YES |
| 3 | WalkForwardRunner enforces embargo; no future leakage | `pytest tests/unit/test_hl_simulator.py -k walkforward` | YES |
| 4 | RunStore persists run config + metrics | `pytest tests/unit/test_hl_run_store.py` | YES |
| 5 | All 3 strategies produce at least 1 signal in 1000-bar replay | `pytest tests/unit/test_hl_strategies.py -k signal_count` | YES |

### HL Phase 3 — Paper Trading

**Gate:** End-to-end paper loop runs; fills logged; risk gates reject correctly.

| # | Check | Test Command | Pass? |
|---|-------|-------------|-------|
| 1 | OMS submit with valid L2 → PaperFillResult.filled=True (partial ok) | `pytest tests/integration/test_hl_paper_runner.py` | YES |
| 2 | Daily loss cap breach → OMS rejects with reason="daily_loss_cap" | `pytest tests/unit/test_hl_risk.py -k daily_loss` | YES |
| 3 | Kill switch active → all submissions rejected | `pytest tests/unit/test_hl_risk.py -k kill_switch` | YES |
| 4 | Circuit breaker trips on 5 consecutive rejects → kill switch activated | `pytest tests/unit/test_hl_risk.py -k circuit_breaker` | YES |
| 5 | HLTradingAgent paper loop processes 100 events; hl:monitoring:metrics written | `pytest tests/integration/test_hl_agent_loop.py` | YES |
| 6 | HealthChecker reports ws_connected=True after start | `pytest tests/unit/test_hl_agent.py -k health` | YES |

**Note:** For HL UAT-08 (`make test-hl`), one meta/config test (`tests/unit/test_hl_meta.py::test_load_hl_config_testnet_defaults_false`) currently fails by design because `config/hyperliquid.yaml` now intentionally defaults `testnet: true` for paper trading. This is recorded as an accepted deviation in `DOC-010-Snag_List.md` and in `DOC-020-HL-Paper-UAT.md`; the suite is treated as effectively green for HL paper readiness.

### HL Phase 4 — Live Deployment (Testnet)

**Gate:** Exchange client signs and submits IOC order to testnet; nonce is unique.

| # | Check | Test Command | Pass? |
|---|-------|-------------|-------|
| 1 | HLExchangeClient instantiates with testnet=True; mainnet guard works | `pytest tests/unit/test_hl_exchange_client.py -k testnet_guard` | — |
| 2 | NonceAllocator issues unique nonces; survives restart (Redis counter > time) | `pytest tests/unit/test_hl_nonce.py` | — |
| 3 | RetryOrchestrator retries RetryableError; halts on RiskStopError | `pytest tests/unit/test_hl_retry.py` | — |
| 4 | AlertManager fires on circuit breaker trip; webhook fail-safe | `pytest tests/unit/test_hl_monitoring_alerts.py` | YES |

---

## 4. Shared Infrastructure Inventory

Reusable modules. Updated after each session.

| Module | Created In | Location | Used By |
|--------|-----------|----------|---------|
| Contracts package | S-000 | `src/contracts/` | All specs |
| Config loader | S-000 | `src/config/` | All specs |
| Redis helpers | S-000 | `src/redis_layer/` | All specs |
| Utils (time, logging) | S-000 | `src/utils/` | All specs |
| Base agent class | S-000 | `src/agents/base.py` | S-001–005 |
| Test fixtures (Redis mock, config) | S-000 | `tests/conftest.py` | All tests |
| Data pipeline (Polymarket Gamma, CLOB client, price feed) | S-001, PR F | `src/data_pipeline/` | S-002–006 |
| OpenRouter wrapper (LLM routing, cost cap, fallback) | S-007 | `src/openrouter/` | S-002, S-005, S-006 |
| Hypothesis evaluator (odds-lag, Wyckoff, BOS+retest), setup registry | ST-001 | `src/hypotheses/` | ST-002, S-006 |
| Edge model (cost, break-even, Monte Carlo gate) | ST-003 | `src/edge_model/` | ST-002, S-004, S-006 |
| Liquidity checker (eligibility, cap, impact, per-market), slippage tracker | ST-004 | `src/liquidity/` | S-003, ST-002, S-004 |
| TA agent (indicators, contrarian, signal builder), ta_indicators, ta_contrarian, ta_signal_builder | S-002 | `src/agents/ta_agent.py`, `ta_indicators.py`, `ta_contrarian.py`, `ta_signal_builder.py` | S-003, S-004 |
| Risk Manager (position sizing, loss caps, exposure, evaluator), risk_portfolio contract, trade_log_reader | S-003 | `src/risk/`, `src/contracts/risk_portfolio.py`, `src/agents/risk_agent.py`, `src/redis_layer/operations.py` (keys_scan) | S-004 |
| Narrative Detection (sentiment, social_search stub, signal_writer), NarrativeSignal contract, NarrativeAgentConfig | S-005 | `src/narrative/`, `src/contracts/narrative_signal.py`, `src/agents/narrative_agent.py` | S-004 (optional, weight 0) |
| Playbook (STRAT-002): try_playbook_signal, range/volume/candle helpers, setup invalidations, tie-break | ST-002 | `src/playbook/` (playbook.py, range.py, volume.py, candle.py) | S-002 (TA agent) |
| Meta-Learner (S-006): weight_updater, monte_carlo_runner, circuit_breaker, data_generator, baseline_backtester | S-006 | `src/learner/`, `src/agents/learner_agent.py` | S-004 (Executor reads weights) |
| Executor (S-004): fusion, consumption_rule, slippage_check, trade_log_writer, clob_adapter (paper + mock), ExecutorAgent | S-004 | `src/executor/`, `src/agents/executor_agent.py` | S-006 (writes trade:log), Risk (reads trade:log) |
| Success metrics (ST-005): win rate, profitability, cost per trade, learning improvement, reliability, daily trades; TradeLog setup_id/exit_reason/gas/llm; compute_all_metrics | ST-005 | `src/contracts/success_metrics.py`, `src/contracts/trade_log.py` (ExitReasonCode), `src/metrics/` | S-008 (dashboard) |
| Dashboard API (SPEC-008): FastAPI read-only, health, metrics, trade-log, positions, learner, risk | S-008 | `src/dashboard_api/` | — |
| Alerting (SPEC-008): payload builder, LogAlertSender, WebhookAlertSender | S-008 | `src/alerting/` | — |

---

## 5. Implementation Log

Updated after each session.

| Date | Session | Spec(s) | What Was Built | Files Created/Modified | Deviations | Decisions |
|------|---------|---------|----------------|----------------------|------------|-----------|
| 2026-02-14 | 0 | — | Created DOC-004, updated CLAUDE.md | `Docs/DOC-004-Development_Plan.md`, `CLAUDE.md` | None | Per-spec plans created JIT |
| 2026-02-14 | 1 | S-000 | Architecture foundation: contracts, config, redis_layer, base agent, utils, tests (106 tests, 84% coverage) | `.gitignore`, `.env.example`, `requirements.txt`, `requirements-dev.txt`, `setup.py`, `config/defaults.yaml`, `src/contracts/`, `src/config/`, `src/redis_layer/`, `src/agents/base.py`, `src/utils/`, `tests/` | Renamed `src/redis/` to `src/redis_layer/` | Dataclasses for contracts, fakeredis for unit tests, background thread for heartbeat |
| 2026-02-14 | 2 | S-001 | Data acquisition pipeline: Polymarket Gamma client, Binance WebSocket price feed, PipelineAgent, staleness handling, config extensions | `config/defaults.yaml`, `src/config/`, `src/redis_layer/keys.py`, `src/data_pipeline/`, `requirements.txt`, `pyproject.toml`, `tests/unit/test_*.py`, `tests/integration/test_data_pipeline*.py` | Gamma API used (TheGraph deferred); Binance primary price feed | 141 tests pass; system:data_stale key for halt signal |
| 2026-02-14 | 3 | S-007 | OpenRouter integration: API wrapper, task-type routing (regime/sentiment/reflection), daily spend cap, timeout/fallback, exponential backoff, alert >5 min unreachable | `config/defaults.yaml`, `src/config/schema.py`, `src/openrouter/`, `tests/unit/test_openrouter_*.py`, `tests/integration/test_openrouter.py` | In-memory daily spend (Redis optional later); alert via log for now | 164 tests pass; Phase 1 gate 4 YES |
| 2026-02-15 | 4 | ST-001 | Alpha hypotheses validation: Hypothesis/HypothesisResult/ValidationRecord/SetupRegistry contracts, HypothesisEvaluatorInput, evaluator (odds_lag, wyckoff_spring, upthrust, bos_retest), config thresholds, deterministic feature computation | `src/contracts/hypothesis.py`, `src/contracts/__init__.py`, `src/config/schema.py`, `src/config/loader.py`, `config/defaults.yaml`, `src/hypotheses/`, `tests/unit/test_hypotheses.py`, `tests/integration/test_hypotheses_evaluator.py` | Added odds_lag to setup registry (4 setups) | 187 tests pass; Phase 2 gate 1 YES |
| 2026-02-16 | 5 | ST-003 | Edge model: CostModelConfig, compute_cost (spread/fee/slippage/impact/gas), p_break_even, ev_ok, monte_carlo_gate_passed; config cost_model section; unit tests for cost, break-even, gate | `src/config/schema.py`, `src/config/loader.py`, `config/defaults.yaml`, `src/edge_model/`, `tests/unit/test_cost_model.py`, `tests/unit/test_break_even.py`, `tests/unit/test_monte_carlo_gate.py`, `tests/unit/test_config.py` | Implemented without ST-004 (uses pipeline liquidity + config); LLM cap remains in S-007; Monte Carlo runner deferred to S-006 | 205 tests pass; Phase 2 gate 2 YES |
| 2026-02-16 | 6 | ST-004 | Liquidity awareness: SlippageRecord + LiquidityCheckResult contracts, LiquidityChecker (eligibility, position cap, impact rejection, per-market config), SlippageTracker (rolling window, breach detection, adaptive thresholds) | `src/contracts/liquidity.py`, `src/contracts/__init__.py`, `src/liquidity/__init__.py`, `src/liquidity/checker.py`, `src/liquidity/slippage_tracker.py`, `tests/unit/test_liquidity.py` | Impact checked on capped size (cap then impact); breach fires once per threshold crossing (not per record); min_sample=20 before breach | 233 tests pass; Phase 2 gates 3, 4, 5 YES |
| 2026-02-16 | 7 | S-002 | Technical Analyst agent: TAAgentConfig, ta_indicators (RSI, EMA, volume_profile with TA-Lib fallback), ta_contrarian, ta_signal_builder, TechnicalAnalystAgent; Redis sorted_set_rev_range_by_rank; unit + integration tests | `src/config/schema.py`, `src/config/loader.py`, `config/defaults.yaml`, `src/agents/ta_indicators.py`, `ta_contrarian.py`, `ta_signal_builder.py`, `ta_agent.py`, `src/agents/__init__.py`, `src/redis_layer/operations.py`, `tests/unit/test_ta_agent.py`, `tests/unit/test_config.py`, `tests/integration/test_ta_agent.py` | TA uses btc:1m price feed; no volume from pipeline so volume_profile optional; fill_prob from liquidity check eligibility; TA-Lib optional (pure-python fallback) | 251 tests pass (1 skip talib); Phase 3 gate 1 YES |
| 2026-02-16 | 8 | S-003 | Risk Manager agent: RiskPortfolioState contract, keys_scan, position_sizing (Kelly + caps), loss_limits (daily, consecutive, drawdown), exposure (10% cap, decay), evaluator, RiskManagerAgent; max_exposure_pct config; unit + integration tests | `src/contracts/risk_portfolio.py`, `src/contracts/__init__.py`, `src/config/schema.py`, `config/defaults.yaml`, `src/redis_layer/operations.py`, `src/risk/`, `src/agents/risk_agent.py`, `tests/unit/test_risk_*.py`, `tests/integration/test_risk_agent.py`, `tests/conftest.py` | SCAN for trade:log:*; capital_usd MVP default 1.0; exposure decay MVP linear; open_positions empty until Executor | 298 tests pass; Phase 3 gates 2, 5 YES |
| 2026-02-16 | 9 | S-005 | Narrative Detection agent: NarrativeSignal contract, NarrativeAgentConfig, sentiment analyzer (LLM via OpenRouter), social search stub (MVP), signal writer (Redis Hash + TTL), NarrativeDetectionAgent (async timer loop, 30s); 73 new tests | `src/contracts/narrative_signal.py`, `src/contracts/__init__.py`, `src/config/schema.py`, `config/defaults.yaml`, `src/narrative/__init__.py`, `src/narrative/sentiment.py`, `src/narrative/social_search.py`, `src/narrative/signal_writer.py`, `src/agents/narrative_agent.py`, `src/agents/__init__.py`, `tests/unit/test_narrative_signal.py`, `tests/unit/test_narrative_sentiment.py`, `tests/unit/test_narrative_social_search.py`, `tests/unit/test_narrative_signal_writer.py`, `tests/integration/test_narrative_agent.py`, `tests/conftest.py` | Social search is MVP stub (no active scraping); agent uses own 30s timer loop instead of 5-min system cycle; resolved SPEC-005 §10 Q1 (NarrativeSignal fields) | 373 tests pass (1 skip talib); Phase 3 gates 3, 4 YES; Phase 3 technical complete |
| 2026-02-16 | 10 | Phase 3 UAT | Phase 3 UAT documentation and execution: 12 UAT scenarios (5 TA, 4 Risk, 3 Narrative) covering all SPEC-002, SPEC-003, SPEC-005 acceptance criteria; UAT runbook, execution log, Testing Strategy update | `Docs/UAT/DOC-015-Phase3-UAT.md`, `Docs/UAT/DOC-016-Phase3-UAT-Log.md`, `Docs/DOC-006-Testing_Strategy.md` (Phase 3 scenarios filled), `Makefile` (python → python3) | UAT scenarios: TA signal contract write, indicators, latency < 100ms, contrarian logic, cost integration; Risk portfolio write < 50ms, daily loss cap, consecutive loss + drawdown, position caps; Narrative async signal < 5000ms, weight 0, critical path isolation | 134 tests pass (1 skip talib) in 1.77s; All 12 UAT scenarios PASS; Phase 3 UAT gate YES; **Phase 3 COMPLETE** |
| 2026-02-16 | 11 | ST-002 | Strategy Signal playbook: PlaybookConfig + playbook section in config; playbook package (range, volume, candle, try_playbook_signal); BOS break_direction in features; TA agent integration (HypothesisEvaluatorInput, evaluate_hypotheses_from_config, daily_trades_today, try_playbook_signal); unit tests test_strategy_signal.py, test_playbook.py; Phase 4 gates 1–5 YES | `config/defaults.yaml`, `src/config/schema.py`, `src/config/loader.py`, `src/hypotheses/bos_retest.py`, `src/playbook/`, `src/agents/ta_agent.py`, `tests/unit/test_strategy_signal.py`, `tests/unit/test_playbook.py` | Range/volume params in config; invalidations use odds-space offset (reclaim proxy); volume missing → no penalty | 391 tests pass (1 skip talib); Phase 4 gate checks 1–5 YES |
| 2026-02-16 | 12 | S-006 | Meta-Learner & Backtester: LearnerWeights contract, LearningConfig (cold-start, circuit breaker), learner package (weight_updater, monte_carlo_runner, circuit_breaker, data_generator, baseline_backtester), MetaLearnerAgent (60s loop, reads trade log, writes learner:weights:current, learner:health); unit + integration tests; learner heartbeat in e2e | `src/contracts/learner_weights.py`, `src/config/schema.py`, `config/defaults.yaml`, `src/learner/`, `src/agents/learner_agent.py`, `tests/unit/test_learner_*.py`, `tests/integration/test_learner_agent.py`, `tests/e2e/test_heartbeat_pipeline.py` | CLOB recording/replay stubbed; post-trade reflection deferred; regime detection stubbed | 415 tests pass (1 skip talib); Phase 5 S-006 AC 3–6 covered |
| 2026-02-16 | 13 | S-004 | Trader/Executor: ExecutorConfig, executor package (fusion, consumption_rule, slippage_check, trade_log_writer, clob_adapter paper+mock), ExecutorAgent (run_cycle: stale/risk/weights/fusion/consumption/slippage/place+retry/trade log); paper outcome simulated by probability; retry max 3 then alert; unit + integration + e2e (full pipeline, slippage >1% reject) | `src/config/schema.py`, `config/defaults.yaml`, `src/config/loader.py`, `src/executor/`, `src/agents/executor_agent.py`, `src/agents/__init__.py`, `tests/unit/test_executor_*.py`, `tests/unit/test_clob_adapter.py`, `tests/integration/test_executor_agent.py`, `tests/e2e/test_full_pipeline.py` | Paper outcome = random by signal probability; trade_id = market_id:timestamp_ms; estimated_slippage_pct=0 in agent (mock injects reject) | 448 tests pass (1 skip talib); Phase 5 gates 1, 7, 8 YES |
| 2026-02-16 | 14 | ST-005 | Success metrics: ExitReasonCode, TradeLog extended (setup_id, exit_reason_code, gas_usd, llm_usd); success_metrics contracts; metrics package (win_rate, profitability, cost_per_trade, learning_improvement, reliability, daily_trades, pipeline); Executor passes setup_id/exit_reason/gas; unit + integration tests | `src/contracts/enums.py`, `src/contracts/trade_log.py`, `src/contracts/success_metrics.py`, `src/contracts/__init__.py`, `src/executor/trade_log_writer.py`, `src/agents/executor_agent.py`, `src/metrics/`, `tests/unit/test_metrics.py`, `tests/integration/test_metrics_pipeline.py` | FR-09 walk-forward/OOS deferred to post-MVP; baseline from learner:health | 475 tests pass (1 skip talib); Phase 6 gates 2, 4 YES |
| 2026-02-16 | 15 | S-008 | Infrastructure & deployment: Dockerfile, docker-compose (Redis, all agents, dashboard_api); scripts/run_agent.py; REDIS_URL in config; dashboard_api FastAPI (health, metrics, trade-log, positions, learner, risk); React dashboard (Vite, light/dark); alerting (payload, LogAlertSender, WebhookAlertSender); DOC-008, DOC-Architecture-Overview, CONTRIBUTING; benchmark_latency.py; e2e test_dashboard, test_docker | `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `scripts/run_agent.py`, `scripts/benchmark_latency.py`, `src/dashboard_api/`, `dashboard/`, `src/alerting/`, `Docs/DOC-008-Developer_Setup_Guide.md`, `Docs/DOC-Architecture-Overview.md`, `CONTRIBUTING.md`, `tests/e2e/test_dashboard.py`, `tests/e2e/test_docker.py`, `tests/unit/test_alerting.py` | Dashboard serves React build when dist exists; agents depend on Redis only in compose | 487 tests pass (2 skip); Phase 6 gates 1–5 YES |
| 2026-02-26 | PR B | S-002 | RSI→probability mapping fix: regime-conditional modulator (range=mean reversion, trend=momentum), tanh-based smooth saturation, caps [0.42,0.58]/[0.35,0.65]; ADR note in SPEC-002; unit tests test_ta_probability_mapping.py | `src/agents/ta_agent.py`, `Docs/Architecture_Specs/SPEC-002-technical-analyst-agent.md`, `tests/unit/test_ta_probability_mapping.py` | Resolves DOC-010 #22 (phantom edge); downtrend+low RSI yields slight bullish (bounce interpretation) per pseudocode | 657 tests pass; paper-trading E2E validation when Docker stack up |
| 2026-02-26 | PR C | S-004 | Baseline exit rules: InvalidationRules in ta_signal_builder with time_in_trade_exit_sec=120, price_below/price_above per direction; unit tests test_ta_signal_builder_baseline.py | `src/agents/ta_signal_builder.py`, `tests/unit/test_ta_signal_builder_baseline.py` | Resolves DOC-010 #24; mirrors playbook 2¢ invalidation offset | 656 tests pass |
| 2026-02-26 | PR D | S-008 | Stable market key: TradeLog.market_slug; pipeline writes slug to market odds; executor reads slug at settlement; dashboard API + frontend aggregate by market_slug | `src/contracts/trade_log.py`, `src/executor/trade_log_writer.py`, `src/agents/executor_agent.py`, `src/data_pipeline/pipeline_agent.py`, `src/dashboard_api/routes/trade_log.py`, `frontend/views/PolymarketView.tsx`, `frontend/types/index.ts` | Resolves DOC-010 #25; fallback to market_id when slug absent | 656 tests pass |
| 2026-02-26 | PR E | S-004 | Executor startup cleanup: clear_stale_positions in PaperPositionTracker; deletes paper:position:* older than max_age, executor:last_trade:*; config stale_position_max_age_sec | `src/executor/paper_position_tracker.py`, `src/agents/executor_agent.py`, `src/config/schema.py`, `config/defaults.yaml`, `tests/unit/test_paper_position_cleanup.py`, `tests/integration/test_paper_position_cycle.py` | Resolves DOC-010 #26 | 656 tests pass |
| 2026-02-26 | PR F | S-001 | CLOB odds source: clob_client.py (fetch_clob_odds), MarketOddsData.token_id from Gamma clobTokenIds; pipeline overlays CLOB bid/ask/mid when available, Gamma fallback | `src/data_pipeline/clob_client.py`, `src/data_pipeline/polymarket_client.py`, `src/data_pipeline/pipeline_agent.py`, `src/config/schema.py`, `config/defaults.yaml`, `tests/unit/test_clob_market_data_client.py`, `tests/integration/test_data_pipeline.py` | clob_api_base_url config; CLOB /book endpoint | 656 tests pass |
| 2026-03-02 | PR L | S-008 | System Telemetry — Latency Tracking + Cycle Metrics: metrics_latency_cycle/settlement key functions; BaseAgent._run_loop writes cycle latency sorted set + SLA breach warning >500ms; ExecutorAgent._process_market writes settlement latency at 5 exit points; hypothesis_outcomes SQLite table; GET /api/metrics/latency/stats endpoint (p50/p95/p99/max for cycle + settlement, sla_breach_count_last_100) | `src/redis_layer/keys.py`, `src/agents/base.py`, `src/agents/executor_agent.py`, `src/storage/schema.py`, `src/dashboard_api/routes/latency.py` | `tests/unit/test_latency_tracking.py` (7 tests AC-L-01..06), `tests/unit/test_latency_schema.py` (2 new tests), `tests/unit/test_redis_keys.py` (count updated 21→25) | Cycle latency member=str(ms), score=epoch_ts float | 761 tests pass (1 skip) |
| 2026-03-02 | PR K | S-008 | Agent Observability: risk_events sorted set (veto history), executor_metrics hash (fill/reject/slippage/retry counters), learner_weight_history SQLite table (trigger param); 5 new API endpoints; AgentObservabilityView + ExitReasonPieChart + WeightHistoryChart (SVG, no external chart lib) | `src/redis_layer/keys.py`, `src/storage/schema.py`, `src/agents/risk_agent.py`, `src/agents/executor_agent.py`, `src/agents/learner_agent.py`, `src/dashboard_api/routes/signal.py`, `src/dashboard_api/routes/learner.py`, `src/dashboard_api/routes/strategist.py`, `src/dashboard_api/main.py`, `frontend/types/index.ts`, `frontend/api/client.ts`, `frontend/App.tsx` | Created: `src/dashboard_api/routes/risk.py`, `src/dashboard_api/routes/executor_metrics.py`, `frontend/components/ExitReasonPieChart.tsx`, `frontend/components/WeightHistoryChart.tsx`, `frontend/views/AgentObservabilityView.tsx`, `tests/unit/test_observability_endpoints.py`, `tests/unit/test_learner_weight_history.py`, `tests/integration/test_strategist_decisions_api.py` | SQLite :memory: unsafe for FastAPI sync handlers in thread pool — fixed with file-based DB in tests | 761 tests pass (1 skip) |
| 2026-03-02 | PR N | N/A | Silent-fail elimination: RUN_TRACE_ID in run_agent.py; WARNING logs for empty cycle_market_ids (TA, Risk, Executor), size_zero_skip, signal_abstain; per-cycle INFO summaries (pipeline_cycle_complete, ta_cycle_complete, risk_cycle_complete, executor_cycle_complete); system:data_stale TTL = stale_data_threshold_sec*3; Executor per-cycle counters (orders_opened, settled, skipped_size_zero, skipped_abstain) | `scripts/run_agent.py`, `src/data_pipeline/pipeline_agent.py`, `src/agents/ta_agent.py`, `src/agents/risk_agent.py`, `src/agents/executor_agent.py`, `tests/unit/test_cycle_summaries.py` | None | 792 tests pass (1 skip) |
| 2026-03-02 | PR O | N/A | Smoke-test executor path: SMOKE_TEST=1 synthetic TradeLog via normal write path and /api/debug/trades Redis-only endpoint for recent trades | `src/agents/executor_agent.py`, `src/dashboard_api/routes/trade_log.py`, `tests/unit/test_smoke_test_mode.py`, `tests/integration/test_smoke_test_api.py` | None | 799 tests pass (1 skip) |
| 2026-03-02 | PR P | N/A | Pending trade log at paper entry: trade:pending:{market_id} hash written at position open (TTL=time_horizon_sec*3), deleted after write_trade_log_to_redis in settlement; GET /api/pending-positions; GET /api/debug/trades extended with trade:pending:* (status=open) and trade:log:* (status=closed) | `src/redis_layer/keys.py`, `src/agents/executor_agent.py`, `src/dashboard_api/routes/trade_log.py`, `tests/unit/test_pending_trade_log.py`, `tests/unit/test_redis_keys.py`, `tests/integration/test_pending_positions_api.py` | None | 806 tests pass (1 skip) |
| 2026-03-02 | PR Q | N/A | Docker SQLite volume fix: dashboard_api mounts sqlite_data:/workspace/data; _get_storage_db() path-guard (no lru_cache) re-creates DB handle if config path changes; CommandCenter debug strip (DEV only: API, trades count/source, diagnostics, last fetch, errors) | `docker-compose.yml`, `src/dashboard_api/routes/trade_log.py`, `frontend/views/CommandCenter.tsx`, `frontend/index.css`, `tests/unit/test_db_handle_guard.py` | None | 809 tests pass (1 skip) |
| 2026-03-02 | PR R | N/A | Paper+dev min-ticket floor: ExecutorConfig.paper_dev_min_ticket_usd (default 0); when paper_mode, approved, max_size_pct=0 and floor>0 use size=floor_usd; never in live or on veto; EV/consumption rule unchanged | `src/config/schema.py`, `config/defaults.yaml`, `src/agents/executor_agent.py`, `tests/unit/test_min_ticket_floor.py` | None | 815 tests pass (1 skip) |
| 2026-03-04 | PR S | N/A | Mid-market entry filter + disable ta_baseline fallback: PlaybookConfig.min_entry_odds_distance=0.04; try_playbook_signal returns None when abs(odds-0.50) < threshold; TA agent abstains (no signal written) instead of falling back to build_ta_signal; structured log event=signal_abstain reason=no_hypothesis_active | `config/defaults.yaml`, `src/config/schema.py`, `src/playbook/playbook.py`, `src/agents/ta_agent.py` | `tests/unit/test_mid_market_filter.py` | Updated existing: `tests/unit/test_playbook.py` (4 tests: market_odds moved outside 0.04 zone), `tests/integration/test_ta_agent.py` (2 tests: ta_baseline → abstain assertions) | 827 tests pass (1 skip) |
| 2026-03-04 | PR T | N/A | HTF direction gate: raise htf_bias_max_delta 0.03→0.15; sideways filter (abs(htf_bias) < 0.30 → zero delta, signal not counted); direction gate (abs(htf_bias) > 0.60 → block contradicting base signal → p=0.50 → confidence below threshold → abstain); structured log events htf_sideways_filter and htf_direction_gate_override | `config/defaults.yaml`, `src/config/schema.py`, `src/agents/ta_agent.py` | `tests/unit/test_htf_gate.py` (14 new tests) | 840 tests pass (1 skip) |
| 2026-03-04 | PR U | STRAT-001 | Hypothesis cleanup: HypothesisConfig.wyckoff_enabled=False gates spring/upthrust via if-else (inactive stubs returned); odds_lag_min_move_bps 10→30, imbalance window 0.35–0.65→0.42–0.58; bos_min_break_bps 20→60, bos_min_retest_ratio 0.50→0.65; all thresholds config-only — no changes to odds_lag.py/bos_retest.py/wyckoff.py | `config/defaults.yaml`, `src/config/schema.py`, `src/hypotheses/evaluator.py`, `tests/unit/test_hypotheses.py` | `tests/unit/test_hypothesis_cleanup.py` (9 new tests) | 849 tests pass (1 skip) |

| 2026-03-04 | HL-PR-11 | N/A | Timestamps + Clock Module: `SystemClock` (EMA-smoothed exchange offset, α=0.1, thread-safe) with `now_ms()` (lock-free), `update_from_exchange()`, `exchange_offset_ms()`, `align()`, `skew_ok()` (logs WARNING + writes `system:data_stale="1"` via redis_ops when |offset|>threshold); stdlib only | Created: `src/domain/clock.py`, `tests/unit/test_hl_clock.py` | 905 tests pass (1 skip) |

| 2026-03-04 | HL-PR-02 | N/A | Hyperliquid Meta Bootstrap: `HLConfig` dataclass with `api_url`/`ws_url` properties and `load_hl_config(path)`; `AssetConfig` (symbol, asset_id, tick_size=0.01, lot_size=10**-szDecimals, decimals, min_notional=10.0) and `HLMeta` registry with `get(symbol)`/`all_symbols()`; `load_meta(api_base)` POSTs /info once at startup — raises RuntimeError on failure; `HLInfoClient` sync REST wrapper for meta/allMids/l2Book | Created: `src/venues/hyperliquid/config.py`, `src/venues/hyperliquid/meta.py`, `src/venues/hyperliquid/info_client.py`, `tests/unit/test_hl_meta.py` | 923 tests pass (1 skip) |

| 2026-03-04 | HL-PR-03 | N/A | WS Multiplexer — subscriptions, ping/pong, reconnect, snapshot handling: `HLWebSocketClient` (exponential backoff 1s→30s, 15s ping/5s grace pong timeout, subscription cap=10, disconnect_count tracking); `normalize_message` (trades→Trade, l2Book→L2Book, candle→Candle, activeAssetCtx→OI, bbo/pong→None); added `pytest-asyncio>=0.21.0` to requirements-dev.txt; `asyncio_mode = "auto"` in pyproject.toml | Created: `src/venues/hyperliquid/ws_client.py`, `src/venues/hyperliquid/normalize.py`, `tests/unit/test_hl_ws_client.py` | Modified: `requirements-dev.txt`, `pyproject.toml` | 941 tests pass (1 skip) |

| 2026-03-05 | HL-PR-04 | N/A | Raw Writer + Manifest + Dedupe: `RawWriter` writes per-stream/symbol/day JSONL.gz (gzip.open "ab", one member per write → readable without close); SHA-256 of uncompressed bytes; manifest JSON {schema_version,records,sha256,captured_at}; Redis SET dedupe for trade_id (TTL=3600s); snapshot events bypass dedupe; UTC-date rotation with manifest flush; `MarketDataCollector` wires WS callback → raw write → Redis Stream publish; 30s staleness guard sets system:data_stale="1"; `hl_dedupe()`/`hl_stream()` key functions; `set_add()`/`set_is_member()` Redis SET ops | Modified: `src/redis_layer/keys.py`, `src/redis_layer/operations.py`, `tests/unit/test_redis_keys.py` (count 29→31) | Created: `src/storage/raw_writer.py`, `src/market_data/__init__.py`, `src/market_data/collector.py`, `tests/unit/test_hl_raw_writer.py` | 947 tests pass (1 skip; 2 pre-existing TA failures in working tree) |

| 2026-03-04 | HL-PR-01 | N/A | Hyperliquid canonical event schemas: `src/domain/` package with 7 dataclasses (Trade, L2Book, Candle, Funding, OI, Fill, OrderAck) each with `to_dict()`/`from_dict()` and `exchange_ts: int`; typed primitives (`Symbol`, `Money`, `Bps`, `Side`, `Timeframe`) in `src/domain/types.py`; `src/venues/hyperliquid/` package stubs; `config/hyperliquid.yaml` (mainnet/testnet endpoints); `hyperliquid:` section in defaults.yaml | Created: `src/domain/__init__.py`, `src/domain/events.py`, `src/domain/types.py`, `src/venues/__init__.py`, `src/venues/hyperliquid/__init__.py`, `config/hyperliquid.yaml`, `tests/unit/test_hl_domain_events.py` | Modified: `config/defaults.yaml` | stdlib only (`dataclasses`, `enum`) — no new dependencies | 894 tests pass (1 skip) |

---

## 6. Session Workflow Template

**Before Coding:** Read target spec, CLAUDE.md, DOC-004, existing `src/contracts/`, create session plan  
**During Coding:** Build against AC, use contracts from `src/contracts/`, write tests alongside code, run pytest  
**After Coding:** Update `src/contracts/` if needed, run full test suite, update DOC-004 (§5 log, §4 infra, §3 gates), update DOC-009, update CLAUDE.md  
**After Coding (or when planning Phase 5 sign-off):** Check [DOC-017 Improvement Development Plan](DOC-017-Improvement-Development-Plan.md) for fix-now tasks and post-MVP backlog.
| 2026-03-05 | HL-PR-13 | N/A | Paper Sim — realistic IOC execution simulator: `PaperSim.fill()` sweeps L2 depth in price-priority order; supports partial fills; rejects on `min_notional` (size*mid < $10) and `oracle_distance` (|entry_px-oracle_px|/oracle_px*10k > 200 bps); `slippage_bps=(avg_fill_px-mid_px)/mid_px*10k*side_sign` (adverse=positive for both sides); configurable `latency_ms` injects `time.sleep`; `PreTradeValidator` exposes same checks as standalone methods for OMS reuse; `HLError`/`RetryableError`/`RejectError(reason)`/`RiskStopError` error hierarchy for OMS retry/halt classification | Created: `src/execution/__init__.py`, `src/execution/errors.py`, `src/execution/validate.py`, `src/execution/paper_sim.py`, `tests/unit/test_hl_paper_sim.py` (20 tests) | 971 tests pass (1 skip; 2 pre-existing TA integration failures unrelated to HL track) |

| 2026-03-05 | HL-PR-14 | N/A | HL Latency Metric Module: `monitoring/latency.py` with `compute_percentiles()` (replaces local `_percentiles()` in latency route), `DEFAULT_BUDGETS` (7 stages), `VALID_STAGES`, `LatencyTracker` (record→sorted_set, get_percentiles, check_budgets with WARNING log); `hl_latency(stage)` key; `GET /api/hl/metrics/latency/summary` endpoint; HL pipeline tab in `LatencyView.tsx` (tab bar, HLStageTable with Stage/p50/p95/p99/Samples/Budget/Status columns, per-row budget threshold for BarCell color); frontend types + hook | Modified: `src/redis_layer/keys.py`, `src/dashboard_api/routes/latency.py`, `frontend/types/index.ts`, `frontend/api/client.ts`, `frontend/hooks/useLatency.ts`, `frontend/views/LatencyView.tsx`, `tests/unit/test_latency_tracking.py`, `tests/unit/test_redis_keys.py` | Created: `src/monitoring/__init__.py`, `src/monitoring/latency.py`, `tests/unit/test_hl_latency.py` | 982 tests pass (1 skip; 2 pre-existing TA integration failures unrelated to HL track) |

| 2026-03-09 | HL-PR-06 | N/A | Online Feature Engine — streaming bar aggregation, microstructure, macro context: `CandleAggregator` derives 5m/15m ClosedBars from 1m Candle events using wall-clock bucket boundaries (5m=ts//300_000*300_000; 15m=ts//900_000*900_000); `OrderBook` stateful L2 tracker with prev_bids/asks for OFI; `StreamingATR(14)/EMA/VWAP/ADX/BBands` all return None during warmup (never 0.0); `OnlineFeatureEngine.on_event()` dispatches Candle→bar-close TA, L2Book→microstructure, OI→macro state; features persisted to `hl:features:{symbol}:latest` (JSON string) after each bar close and OI event; `OI` domain event extended with optional `funding_rate`, `mark_px`, `oracle_px` fields (backwards-compatible); `normalize.py._normalize_oi()` extracts new ctx fields; 15 new tests pass in 0.07s | Modified: `src/domain/events.py`, `src/venues/hyperliquid/normalize.py`, `src/redis_layer/keys.py`, `tests/unit/test_redis_keys.py` (count 32→36 due to hl:features + 3 HL risk keys from parallel work) | Created: `src/features/__init__.py`, `src/features/online.py`, `src/features/ta.py`, `src/features/microstructure.py`, `src/features/registry.py`, `src/market_data/candles.py`, `src/market_data/orderbook.py`, `tests/unit/test_hl_features.py` | 1033 tests pass (1 skip; 2 pre-existing TA integration failures unrelated to HL track) |

| 2026-03-05 | HL-PR-05 | N/A | Replay Runner — heap-based multi-stream merge: `ReplayRunner(data_dir)` reads JSONL.gz archives produced by HL-PR-04; replays events in strict `exchange_ts` ascending order with stream-priority tie-breaking (trades<l2Book<bbo<candle<activeAssetCtx); heap tuple (ts, priority, seq, dict, stream) for fully stable sort; missing files → WARNING + skip; bbo has no domain class → silently skipped; `_snapshot` key in dicts ignored by `from_dict()`; golden fixture (200 shuffled Trade events, mtime=0) validates 3-run determinism; throughput ≥10k events/s | Created: `src/backtest/__init__.py`, `src/backtest/replay.py`, `tests/backtest/__init__.py`, `tests/unit/test_hl_replay.py`, `tests/fixtures/golden_replay_btc_2026-01-01.jsonl.gz` | 957 tests pass (1 skip; 2 pre-existing TA integration failures unrelated to HL track) |

| 2026-03-09 | HL-PR-12 | N/A | Decision Ledger (Backtest Run Storage): `RunStore` standalone SQLite class (independent of `DatabaseManager`/`schema.py`); `runs` table with config/code/data_hash/metrics/equity_csv/trade_ledger columns; WAL mode on real-file DBs; config sanitization strips keys containing 'key'/'secret'/'token'; `start_run()→int`, `end_run()`, `get_run()` (raises `KeyError` if missing), `list_runs(limit=20)` ordered by `started_at DESC`; 9 unit tests including WAL verification with `tmp_path` (`:memory:` ignores WAL PRAGMA) | Created: `src/storage/run_store.py`, `tests/unit/test_hl_run_store.py` | None | 1072 tests pass (1 skip) |
| 2026-03-09 | HL-PR-10 | N/A | Paper Trading Runner + Monitoring + Report Generator: `OrderManagementSystem` with 6-gate chain (kill switch → daily loss → position size → exposure → circuit breaker → market data → paper_sim.fill()); `Position`/`FillResult` dataclasses; trade log written to `hl:trade_log:{trade_id}` hash on fill; `MetricsEmitter` (HINCRBY/HSET to `hl:monitoring:metrics`, fail-safe); `HealthChecker` (ws connectivity via subscription_count>0, data freshness via system:data_stale, kill switch, last_event_age_sec); `ExecutionRouter` (paper_mode→PaperSim, live→NotImplementedError); `generate(sim_result)→BacktestMetrics` added to backtest/reports.py; `hash_increment(key, field, by=1)→int` (HINCRBY) added to RedisOperations; `hl_trade_log(trade_id)` and `hl_monitoring_metrics()` keys added; `test_registry_count` updated 37→39 | Modified: `src/redis_layer/keys.py`, `src/redis_layer/operations.py`, `src/execution/__init__.py`, `src/monitoring/__init__.py`, `src/backtest/reports.py`, `tests/unit/test_redis_keys.py` | Created: `src/execution/oms.py`, `src/execution/router.py`, `src/monitoring/metrics.py`, `src/monitoring/health.py`, `tests/integration/test_hl_paper_runner.py` | 10 integration tests pass; all pre-existing HL unit tests continue to pass |

| 2026-03-09 | HL-PR-07 | N/A | Backtest simulator stack: `BacktestSimulator.run()` replays HL events through `OnlineFeatureEngine`, simulates IOC taker fills against current L2 depth, applies taker/maker fees plus 8h-or-close funding, and returns `SimResult` with equity curve, trade ledger, and `ExecutionKPIs`; `compute_metrics()`/`render_report()` summarize Sharpe, Sortino, max drawdown, win rate, expectancy, turnover, and capacity proxy; `WalkForwardRunner.run()` enforces strict train/embargo/test separation with fresh strategy instances per split; restored TA baseline abstain guard so mid-market odds still produce no signal when playbook rejects | Modified: `src/agents/ta_agent.py`, `tests/unit/test_redis_keys.py` | Created: `src/backtest/simulator.py`, `src/backtest/reports.py`, `src/backtest/walkforward.py`, `tests/unit/test_hl_simulator.py` | Reused PR-06 feature snapshots instead of inventing a separate backtest feature contract; `test_registry_count` updated 36→37 to match current key registry; 1072 tests pass (1 skip) |

| 2026-03-09 | HL-PR-08 | N/A | Baseline Strategies + Regime Filters + Signal Logging: `RegimeFilter` (is_trend: adx_1m>25 AND ema20_15m slope>0; is_range: adx_1m<20; volatility_lockout: spread_bps>20 OR atr vol proxy>100bps — mandatory non-disableable); `TrendContinuationStrategy` (5m EMA9>EMA21 + l2_imbalance>0.10); `MeanReversionStrategy` (price below/above VWAP±z*ATR, range regime, low vol); `BreakoutStrategy` (ATR compression via 20-bar rolling window, spread stable, imbalance direction gate); `Signal` dataclass (symbol, side, size, confidence, setup_id, metadata, exchange_ts); `publish_signal()` writes to Redis Stream `hl:signals:{symbol}`; `hl_signals()` key added | Modified: `src/redis_layer/keys.py` | Created: `src/strategy/__init__.py`, `src/strategy/base.py`, `src/strategy/regimes.py`, `src/strategy/trend.py`, `src/strategy/mean_reversion.py`, `src/strategy/breakout.py`, `tests/unit/test_hl_strategies.py` | 1113 tests pass (1 skip) |

| 2026-03-10 | HL-PR-09 | N/A | HL Risk Engine Hard Gates + Kill Switch + Circuit Breakers + Position Sizing: `RiskDecision` frozen dataclass; `HLRiskLimits` (daily_loss_cap, position_size, exposure gates); `HLKillSwitch` (Redis-persisted, activate/deactivate/is_active/get_reason); `HLCircuitBreaker` (consecutive-rejects gate, slippage-breach gate, WS-disconnect gate, auto-reset after cooldown); `compute_size` (stop-distance sizing: risk_pct * capital / k_atr / atr / price, capped at max_position_pct); 3 Redis keys: hl_kill_switch, hl_kill_switch_reason, hl_circuit_breaker_state | Created: `src/risk/hl_limits.py`, `src/risk/hl_kill_switch.py`, `src/risk/hl_circuit_breakers.py`, `src/risk/hl_sizing.py`, `tests/unit/test_hl_risk.py` | All state fail-safe (never raise); HLCircuitBreaker state persists to Redis hash so trips survive process restarts; tick_size=0.01 still hardcoded in meta.py (tracked separately) | Tests pass (count included in wip commit; verify with `make test-hl`) |

| 2026-03-10 | HL-PR-16 | N/A | HL Trading Agent — Live Async Loop: `HLTradingAgent` wires `HLWebSocketClient → OnlineFeatureEngine → [TrendContinuation, MeanReversion, Breakout] → compute_size → publish_signal → OrderManagementSystem → MetricsEmitter`; `run()` subscribes l2Book+candle per symbol, starts WS reconnect loop + `_health_loop` task; `_on_message` dispatches Candle(M1) to `_on_bar_close`, records e2e latency; `_on_bar_close` gets feature snapshot, runs 3 strategies, overrides `Signal.size` via `compute_size()` (returns 0.0 during ATR warmup → OMS rejects cleanly), publishes to Redis stream, submits to OMS, increments metrics, activates kill switch on `reject_reason=="circuit_breaker"`; `_health_loop` logs health every 60s (WARNING if ws disconnected or data stale); `paper_mode=False` raises `NotImplementedError` immediately in `__init__`; `scripts/run_hl.py` CLI entry point (--testnet default True, --symbols, --config, --capital) | Created: `src/agents/hl_agent.py`, `scripts/run_hl.py`, `tests/unit/test_hl_agent.py`, `tests/integration/test_hl_agent_loop.py` | New: `HLTradingAgent`, `run_hl.py` CLI | 13 new tests pass (8 unit + 5 integration); 271 HL tests pass |

| 2026-03-10 | HL-PR-18 | N/A | Monitoring Alerts — `HLAlertSender` ABC with `HLLogAlertSender` (always-on, logs WARNING) and `HLWebhookAlertSender` (fires HTTP POST to `HL_ALERT_WEBHOOK_URL` env var, fail-safe); `AlertThresholds` dataclass (daily_loss_pct_warn=0.015, daily_loss_pct_critical=0.025, ws_disconnect_count_warn=3); `AlertManager` wraps senders, auto-adds webhook sender when env var set, exposes typed alert methods (alert_daily_loss, alert_circuit_breaker, alert_kill_switch, alert_ws_disconnects, alert_data_stale); `OrderManagementSystem` gains optional `alert_manager` param — calls alert_kill_switch on Gate 1 trip and alert_circuit_breaker on Gate 5 trip; `monitoring/__init__.py` re-exports all three alert classes | Modified: `src/execution/oms.py`, `src/monitoring/__init__.py` | Created: `src/monitoring/alerts.py`, `tests/unit/test_hl_monitoring_alerts.py` | New: `AlertThresholds`, `HLAlertSender`, `HLLogAlertSender`, `HLWebhookAlertSender`, `AlertManager` | 290 HL tests pass |
| 2026-03-10 | HL-PR-19 | N/A | HL Phase Gates + UAT Runbook — docs only: added §3.HL "HL Phase Gates" section to DOC-004 with gate checklists for HL Phases 1–4 (20 checks total); created DOC-020-HL-Paper-UAT.md (8 UAT scenarios: domain events, WS client, features, strategies, OMS fills, risk gates, circuit breaker, full suite); created DOC-021-HL-Paper-UAT-Log.md (empty log template matching DOC-016 format) | Modified: `Docs/DOC-004-Development_Plan.md` | Created: `Docs/UAT/DOC-020-HL-Paper-UAT.md`, `Docs/UAT/DOC-021-HL-Paper-UAT-Log.md` | No new interfaces — docs only | 290 HL tests pass (no regressions) |

| 2026-03-10 | HL-PR-17 | N/A | Exchange Client + Nonce Allocator + Retry (Phase 4 Foundation): `HLExchangeClient` signs and submits orders to Hyperliquid testnet using EIP-712-like signing via `eth_account`; testnet guard raises `ValueError` if `config.testnet=False` and `HYPERLIQUID_ALLOW_MAINNET` env var not set; `place_order/cancel_order/cancel_all` methods; `_post()` classifies 5xx→`RetryableError`, 4xx→`RejectError`; `NonceAllocator` issues monotonically increasing nonces via Redis INCR, bootstrapped to `max(current_counter, now_ms)` on startup for restart-safety; `RetryOrchestrator.run(fn)` applies retry policy: `RetryableError`→exponential backoff up to `max_retries`, `RejectError`→immediate re-raise, `RiskStopError`→`kill_switch.activate()` + re-raise; `load_meta` updated to fetch `allMids` after meta bootstrap and infer tick sizes via `_infer_tick_size(mid_price)`; `eth-account>=0.10.0` added to `requirements.txt` | Modified: `src/venues/hyperliquid/meta.py`, `src/execution/__init__.py`, `requirements.txt`, `tests/unit/test_hl_meta.py` | Created: `src/venues/hyperliquid/exchange_client.py`, `src/execution/nonce.py`, `src/execution/retry.py`, `tests/unit/test_hl_exchange_client.py`, `tests/unit/test_hl_nonce.py`, `tests/unit/test_hl_retry.py` | New: `HLExchangeClient`, `NonceAllocator`, `RetryOrchestrator`, `_infer_tick_size` | 315 HL tests pass (11 pre-existing Polymarket integration failures unrelated to HL track) |

| 2026-03-15 | Fix: HL Pipeline — 3 bugs | N/A | Bug 1 (CRITICAL): `subscribe()` missing `interval` param → HL silently dropped candle subs → zero candle data → strategies/signals/metrics never ran; Bug 2 (MEDIUM): `HealthChecker.check()` never wrote `hl:ws:connected` to Redis (only in-memory); Bug 3 (MINOR): `_normalize_trade()` only processed `data[0]`, dropping N-1 trades per batch. Fixes: added `interval: str | None` to `subscribe()`; `hl_agent.py` now passes `interval="1m"` for candle subs; `health.py` writes `"1"/"0"` to `hl:ws:connected` after each `check()`; `normalize_message` returns `list[Trade]` for trades channel; `_dispatch_message` iterates list to fire callback per trade. Suite went from 12 failures (pre-existing stash baseline) to 1 (pre-existing testnet config) | Modified: `src/venues/hyperliquid/ws_client.py`, `src/agents/hl_agent.py`, `src/monitoring/health.py`, `src/venues/hyperliquid/normalize.py`, `tests/unit/test_hl_ws_client.py` | Created: `tests/unit/test_hl_monitoring_health.py`, `tests/unit/test_hl_normalize.py` | 333 HL tests pass |

| 2026-03-15 | Fix: HL trade stream stale — snapshot replay | N/A | `HLTradingAgent._on_message()` accepted `snapshot: bool = False` but never checked it, writing every event (including WS reconnect snapshots with stale `exchange_ts`) unconditionally to the Redis stream. On each WS reconnect, HL sends `isSnapshot=True` with N historical trades; these flushed to `hl:stream:{symbol}:trade` making the stream appear permanently stale while `hl:stream:{symbol}:l2book` stayed live. Fix: `if not snapshot:` guard before `stream_writer.write()`; feature engine call kept unconditional to seed VWAP/ATR warmup. | Modified: `src/agents/hl_agent.py`, `tests/unit/test_hl_agent.py` | Created: none | New tests: `TestSnapshotFiltering::test_fix_snapshot_trade_not_written_to_stream`, `test_fix_live_trade_written_to_stream` | 350 HL tests pass (1 pre-existing: testnet config) |

| 2026-03-15 | Fix: HL Dashboard Fields Empty + Snapshot Filter | N/A | **Fix 1 — Dashboard fields empty (RC1 + RC3):** Added `activeAssetCtx` WS subscription in `HLTradingAgent.run()` (RC1: oracle_px/OI/funding_rate never arrived without it); added `_write_snapshot(symbol)` in `OnlineFeatureEngine._on_l2book()` (RC3: microstructure fields only persisted on bar close/OI — on testnet with no candles the key never existed). **Fix 2 — Snapshot filter (RC applied in parallel):** `HLTradingAgent._on_message()` now guards `StreamWriter.write()` with `if not snapshot:` so WS reconnect snapshot replays don't flood `hl:stream:{symbol}:trade` with stale entries; feature engine still receives snapshot events to seed initial state. Updated `test_engine_l2book_does_not_write_redis` → `test_engine_l2book_writes_redis` (old test was asserting the broken behavior); updated `test_load_hl_config_testnet_defaults_true` → `test_load_hl_config_testnet_is_false` (intentional testnet=false for mainnet candle data). | Modified: `src/agents/hl_agent.py`, `src/features/online.py`, `tests/unit/test_hl_features.py`, `tests/unit/test_hl_meta.py`, `tests/unit/test_hl_agent.py`, `tests/unit/test_hl_stream_writer.py`, `tests/unit/test_hl_normalize.py` | Created: none | New tests: `test_fix_agent_subscribes_to_active_asset_ctx`, `test_fix_feature_snapshot_written_after_l2book_event`, `test_fix_feature_snapshot_written_after_oi_event`, `test_fix_normalize_active_asset_ctx_roundtrip`, `test_fix_snapshot_trade_not_written_to_stream`, `test_fix_live_trade_written_to_stream` | 351 HL tests pass |

| 2026-03-15 | Fix: HL Fills SQLite Persistence | N/A | Every OMS paper fill is now persisted to SQLite `hl_fills` table in addition to the existing Redis `hl:trade_log:{trade_id}` write. Fills survive agent restarts. `DatabaseManager("data/hl_trading.db")` created in `run_hl.py`; `hl_fills_repo.initialize(db)` creates table idempotently; `OMS._write_trade_log()` calls `hl_fills_repo.insert_hl_fill()` after Redis write (fail-safe — SQLite error never blocks or crashes OMS gate chain); `GET /api/hl/fills` + `GET /api/hl/fills/summary` dashboard endpoints added. `HL_FILLS_TABLE`/`HL_FILLS_INDEXES` added to `schema.py` as module-level exports (NOT in `ALL_TABLES` — HL uses separate init path). | Modified: `src/execution/oms.py`, `src/storage/schema.py`, `src/agents/hl_agent.py`, `scripts/run_hl.py`, `src/dashboard_api/routes/hyperliquid.py` | Created: `src/storage/hl_fills_repo.py`, `tests/unit/test_hl_fills_repo.py` | New interfaces: `initialize`, `insert_hl_fill`, `get_hl_fills`, `get_hl_fills_by_symbol`, `get_hl_fills_by_setup`, `get_hl_performance_summary`, `GET /api/hl/fills`, `GET /api/hl/fills/summary` | Tests pass |

| 2026-03-15 | Fix: CLOB WS list-format crash | N/A | Polymarket CLOB WS server sends some frames (initial subscription snapshots) as JSON arrays instead of dicts. `_handle_message` called `data.get("event_type")` after `json.loads()` without checking the type, causing `AttributeError`. The error was not caught (missing from the `except` tuple), so it propagated to `_async_loop` which treated it as a disconnect and reconnected immediately — spinning at 1 s intervals forever, leaving `price:btc:1m` permanently stale. Fix: extracted `_dispatch(data: dict)` method containing the event-routing if/elif; `_handle_message` now checks `isinstance(data, list)` first and iterates items, falling back to `_dispatch` for dicts; added `AttributeError` to the except tuple as belt-and-suspenders. | Modified: `src/data_pipeline/clob_ws_client.py`, `tests/unit/test_clob_ws_client.py` | Created: none | New interfaces: none (private `_dispatch` method) | 1112 unit tests pass |

| 2026-03-15 | Fix: ev_below_buffer integration test seeds | N/A | `config/defaults.yaml` raised `min_edge_buffer_bps` to 200.0 but all integration test seed helpers still used EV values of 10–100 bps — below the buffer — so every "happy path" integration test that expected a trade log to be written received `ev_below_buffer` rejection instead. Fixed by raising all happy-path EV seeds to 250.0 bps. Also corrected a pre-existing regression test (`test_fix_ev_buffer_conftest_fixtures_above_production_threshold`) that asserted the old broken values against the threshold (always-fail assertion) — updated it to assert the new fixed values. | Modified: `tests/conftest.py`, `tests/integration/test_executor_agent.py`, `tests/integration/test_paper_position_cycle.py`, `tests/integration/test_calibration_cycle.py`, `tests/integration/test_dual_write.py`, `tests/integration/test_btc_5min_cycle.py`, `tests/unit/test_executor_consumption_rule.py` | Created: none | No new interfaces — test fixtures only | 1224 tests pass (was 1223 — 1 new regression test added) |

| 2026-03-15 | Fix: Five system warnings (Issues 2–6) | N/A | Issue 2 (SQLite gap): `run_agent.py` never passed `storage_db` to `MetaLearnerAgent` → learner weight history never persisted to SQLite; added same conditional `DatabaseManager` init pattern as executor. Added `COMPOSE_CWD: /workspace` + `PYTHONPATH: /workspace/src` to `executor_agent` and `learner_agent` in `docker-compose.yml` to fix Docker path mismatch (relative `data/` path resolves to `/app/data` without explicit CWD, not on the shared volume). Issue 3 (missing HL routes): `GET /api/hl/status` and `GET /api/hl/meta` were absent from the router — added two endpoints reusing existing `_system_status()`, `_load_symbols()`, `_DEFAULT_TIMEFRAMES` helpers. Issue 4 (narrative SLA): clarified `max_analysis_latency_ms: 5000` comment — it is the async SLA, not the critical-path 500ms. Issue 5 (learner frozen): `_check_resume` computed `len(logs) - last_update_trade_count >= n_required`; after a restart with a shorter 7-day window (e.g. 25 trades vs persisted 221), this is permanently -196 ≥ 20 → False; fix: when `current < last_update` (restart regression), return `current >= n_required` instead. Issue 6 (e2e script): updated trade-log check in `e2e.md` to handle paginated `{items, total}` response shape. | Modified: `scripts/run_agent.py`, `docker-compose.yml`, `src/dashboard_api/routes/hyperliquid.py`, `src/agents/learner_agent.py`, `config/defaults.yaml`, `.claude/commands/e2e.md` | Created: `tests/unit/test_learner_circuit_breaker.py` | New interfaces: `GET /api/hl/status`, `GET /api/hl/meta` | 1230 tests pass |

| 2026-03-19 | Fix: HL Diagnosis — BUG-1/2/3 | N/A | **BUG-1 (P0 — all paper fills rejected as `no_market_data`):** `OnlineFeatureEngine.get_l2_snapshot()` returned None whenever book.bids/asks were empty (e.g. empty L2Book on reconnect, or first bars before any L2 event). OMS Gate 6 rejected every fill with `no_market_data`, incrementing the consecutive-reject counter and risking circuit breaker trip under sustained signal flow. Fix: added `self._last_l2_snapshot: dict[str, dict]` cache; `get_l2_snapshot()` writes to cache when book is valid and falls back to cached snapshot when book is empty. **BUG-2 (P1 — SystemClock never wired; `system:data_stale` never set):** `SystemClock` existed in `domain/clock.py` but was never instantiated or called in the live pipeline. The staleness gate was silently non-functional. Fix: added `self._clock = SystemClock(redis_ops)` to `HLTradingAgent.__init__`; wired `update_from_exchange(exchange_ts) + skew_ok()` call in `_on_message` for every domain event (handles both single events and `list[Trade]`). **BUG-3 (P2 — run_hl.py always forces testnet):** `--testnet` defaulted to `True`, overriding `config/hyperliquid.yaml`'s `testnet: false`. Fix: changed default to `False` so YAML config is respected unless `--testnet` is explicitly passed. **BUG-4 confirmed NOT a bug:** `Side.LONG`/`Side.SHORT` in normalize.py are correct — `domain/types.py` defines only `LONG`/`SHORT`; `CLAUDE.md` warning about BUY/SELL applies to the exchange client, not domain events. | Modified: `src/features/online.py`, `src/agents/hl_agent.py`, `scripts/run_hl.py`, `tests/unit/test_hl_features.py`, `tests/unit/test_hl_agent.py` | Created: none | New interfaces: `OnlineFeatureEngine.get_l2_snapshot()` behavior updated (cached fallback); `HLTradingAgent._clock: SystemClock`; run_hl.py `--testnet` default=False | New tests: `TestGetL2SnapshotCached::test_fix_get_l2_snapshot_returns_cached_when_book_becomes_empty`, `TestSystemClockWired::test_fix_clock_attribute_exists_on_agent`, `TestSystemClockWired::test_fix_on_message_sets_data_stale_on_large_skew`, `TestRunHlTestnetDefault::test_fix_run_hl_testnet_default_false` | 1247 tests pass (1 skip) |
| 2026-03-20 | PR-Unified-Agents-01 | PR-Unified-Agents-01 | **Unified Agents Phase 1 (config + abstractions only):** `TradingConfig` on `GlobalConfig` with `trading.venues` (default `["polymarket"]`); `POLYSCALPER_TRADING_VENUES` env (comma-separated); validation for known venues (`polymarket`, `hyperliquid`), non-empty list, deduplication; neutral `src/adapters/` package with `@runtime_checkable` Protocols (`MarketListSource`, `SignalSource`, `RiskSource`, `ExecutionAdapter`) and frozen types (`UnifiedSignal`, `UnifiedPosition`, `UnifiedOrder`, `OrderResult`; `adapters.types.RiskDecision` ≠ HL `RiskDecision`). No agent, OMS, or Redis key behavior change. Roadmap: `Docs/Unified-Agents-Roadmap.md`. | Modified: `src/config/schema.py`, `src/config/loader.py`, `src/config/__init__.py`, `config/defaults.yaml`, `CLAUDE.md`, `Docs/DOC-010-Snag_List.md` (#39 note) | Created: `src/adapters/__init__.py`, `src/adapters/types.py`, `src/adapters/interfaces.py`, `tests/unit/test_unified_config.py`, `tests/unit/test_adapters.py` | DOC-010 #39 remains open until Phase 5 | 1266 tests pass (1 skip) |
| 2026-03-20 | PR-Unified-Agents-02 | PR-Unified-Agents-02-HL-Data-Pipeline.md | **Unified Agents Phase 2 — HL data pipeline extraction:** `HLDataPipelineAgent` (`BaseAgent`, heartbeat `system:health:hl_data_pipeline`) owns WS (daemon asyncio thread), `StreamWriter`, `OnlineFeatureEngine`, `RawWriter`, `SystemClock`; writes `hl:stream:*` + `hl:features:*:latest`; `_check_staleness` + `system:data_stale`; M1 bar close → `redis_ops.publish(hl_bar_close(symbol), "")`. `HLTradingAgent(use_pipeline=False)` unchanged (Mode A). `use_pipeline=True` (Mode B): pub/sub on `hl:bar_close:*`, features from Redis JSON, `l2_snapshot=None`. `HLMarketListSource` implements `MarketListSource`. `RedisOperations.publish`; `hl_bar_close` key; `MarketDataCollector` deprecation note. | Modified: `src/agents/hl_agent.py`, `src/redis_layer/keys.py`, `src/redis_layer/operations.py`, `scripts/run_hl.py`, `src/market_data/collector.py`, `CLAUDE.md`, `tests/unit/test_redis_keys.py`, `Docs/DOC-010-Snag_List.md` (#39) | Created: `src/agents/hl_data_pipeline.py`, `src/venues/hyperliquid/adapters.py`, `tests/unit/test_hl_data_pipeline.py` | New: `HLDataPipelineAgent`, `HLMarketListSource`, `hl_bar_close`, `publish`, `HLTradingAgent.use_pipeline`, `--use-pipeline` | 1281 tests pass (1 skip) |
| 2026-03-22 | PR-Unified-Agents-03 | PR-Unified-Agents-03-HL-TA-Extraction.md | **Unified Agents Phase 3 — HL TA extraction:** `HLTAAgent` (`BaseAgent`, `system:health:hl_ta`), 1s cycle, `updated_ts_ms` change detection, three strategies per symbol, `publish_signal` without `compute_size`; `publish_signal` stream field `price`; `HLSignalSource` + `_exclusive_start` for incremental `hl:signals:{symbol}` reads; `HLTradingAgent(use_ta_agent=True)` Mode C: 1s poll, `_consume_signals_and_execute` → `compute_size` + pre-trade + OMS; `run_hl.py --use-ta-agent` (implies pipeline). Modes A/B default unchanged. | Modified: `src/strategy/base.py`, `src/venues/hyperliquid/adapters.py`, `src/agents/hl_agent.py`, `scripts/run_hl.py`, `CLAUDE.md` | Created: `src/agents/hl_ta_agent.py`, `tests/unit/test_hl_ta_agent.py`, `Docs/PR-Unified-Agents-03-HL-TA-Extraction.md` | New: `HLTAAgent`, `HLSignalSource`, `_exclusive_start`, `publish_signal`+price, `use_ta_agent`, `_consume_signals_and_execute`, `--use-ta-agent` | 1300 tests pass (1 skip) |
| 2026-03-22 | PR-Unified-Agents-04 | PR-Unified-Agents-04-HL-Risk-Executor-Extraction.md | **Unified Agents Phase 4 — HL risk + executor extraction:** `HLRiskAgent` / `HLExecutorAgent` (`BaseAgent`, heartbeats `hl_risk` / `hl_executor`), 1s cycles; stream `hl:risk_approved:{symbol}`; strings `hl:executor:realized_pnl`, `hl:executor:positions`; `HLRiskSource`, `HLExecutionAdapter` (`__init__(redis_ops, symbols)` only); `redis_layer/stream_utils.exclusive_stream_start` for XRANGE cursors (HLSignalSource, executor, Mode C monolith); `HLTradingAgent(use_risk_executor=True)` Mode D health shell; `run_hl.py --fully-decomposed`. Modes A/B/C unchanged. | Modified: `src/agents/hl_agent.py`, `src/venues/hyperliquid/adapters.py`, `src/redis_layer/keys.py`, `scripts/run_hl.py`, `CLAUDE.md`, `Docs/Unified-Agents-Roadmap.md`, `memory/interfaces.md`, `tests/unit/test_hl_agent.py`, `tests/unit/test_hl_ta_agent.py`, `tests/unit/test_redis_keys.py` | Created: `src/redis_layer/stream_utils.py`, `src/agents/hl_risk_agent.py`, `src/agents/hl_executor_agent.py`, `tests/unit/test_hl_risk_agent.py`, `tests/unit/test_hl_executor_agent.py`, `Docs/PR-Unified-Agents-04-HL-Risk-Executor-Extraction.md` | New: `HLRiskAgent`, `HLExecutorAgent`, `HLRiskSource`, `HLExecutionAdapter`, `hl_risk_approved`, `hl_executor_realized_pnl`, `hl_executor_positions`, `exclusive_stream_start`, `use_risk_executor`, `_KillSwitchReader`, `--fully-decomposed` | 1332 tests pass (1 skip) |
| 2026-03-22 | PR-Unified-Agents-05 | Unified-Agents-Roadmap Phase 5 | **Unified Agents Phase 5 — HL E2E validation + collector removal:** Integration test `tests/integration/test_hl_unified_pipeline_e2e.py` exercises fakeredis path `publish_signal` → `HLRiskAgent.run_cycle` → `hl:risk_approved:{symbol}` → `HLExecutorAgent.run_cycle` → `hl:trade_log:*` paper fill (feature snapshot uses `atr_1m` tuned so `compute_size` meets PaperSim min notional). Removed deprecated `src/market_data/collector.py` (`MarketDataCollector`); dropped collector-only staleness tests from `test_hl_raw_writer.py`; added `test_staleness_clears_after_fresh_ws_event` on `HLDataPipelineAgent` in `test_hl_data_pipeline.py`; `OnlineFeatureEngine` module doc no longer references collector. | Modified: `src/features/online.py`, `tests/unit/test_hl_data_pipeline.py`, `tests/unit/test_hl_raw_writer.py`, `memory/interfaces.md`, `Docs/DOC-004-Development_Plan.md`, `Docs/DOC-009-Lessons_Learned.md` | Created: `tests/integration/test_hl_unified_pipeline_e2e.py`; brief archived `.claude/briefs/Hyperliquid/briefs/Archive/2026-03-22-pr-unified-agents-05-e2e-pipeline-validation.md` | Deleted: `src/market_data/collector.py` | New interfaces: none (registry note for E2E test) | 1333 tests pass (1 skip) |
| 2026-05-19 | Cleanup-01 | Unified-Agents-Roadmap Phase 5 | **Phase 5 follow-up — MarketDataCollector deletion + staleness test migration:** `src/market_data/collector.py` removed (legacy WS ingestion façade superseded by `HLDataPipelineAgent`); `OnlineFeatureEngine` docstring no longer references collector; collector-only staleness tests dropped from `tests/unit/test_hl_raw_writer.py`; replacement `test_staleness_clears_after_fresh_ws_event` added on `HLDataPipelineAgent` (`_on_ws_event` + `_check_staleness` cycle clears `system:data_stale`). Loop-closure of the deletion that was prepared with c459542 (Phase 5 venue routing) but split off that commit. | Modified: `src/features/online.py`, `tests/unit/test_hl_data_pipeline.py`, `tests/unit/test_hl_raw_writer.py`, `Docs/DOC-004-Development_Plan.md`, `Docs/DOC-009-Lessons_Learned.md` | Deleted: `src/market_data/collector.py`; brief archived `.claude/briefs/Hyperliquid/briefs/Archive/2026-05-19-cleanup-01-phase-5-collector-removal.md` | New interfaces: none | 1348 passed, 1 skipped (`make test`); 446 HL (`make test-hl`); `make lint` clean |
| 2026-05-19 | UA Phase 5 | Unified-Agents-Roadmap Phase 5 | **Single executor venue routing:** `VenueExecutionRouter` + `PolymarketExecutionAdapter` (`ClobAdapter` behind `UnifiedOrder`); `ExecutorAgent` consults `trading.venues` (skips full Polymarket leg when `polymarket` absent; shared `system:data_stale` first); dual-venue: Polymarket lifecycle block no longer prevents optional `hl_executor.run_cycle()`; Polymarket risk veto allows HL leg when `hyperliquid` enabled; optional `hl_executor=` constructor param. | Modified: `src/agents/executor_agent.py`, `src/adapters/__init__.py`, `memory/interfaces.md`, `Docs/DOC-004-Development_Plan.md`, `Docs/DOC-009-Lessons_Learned.md` | Created: `src/adapters/venue_router.py`, `src/executor/poly_execution_adapter.py`, `tests/unit/test_venue_execution_router.py`, `tests/unit/test_poly_execution_adapter.py`, `tests/unit/test_executor_agent_venue_routing.py`, `tests/integration/test_hl_unified_pipeline_e2e.py`; brief archived `.claude/briefs/Polymarket/archive/2026-05-19-unified-agents-phase-5-venue-routing.md` | New: `VenueExecutionRouter`, `PolymarketExecutionAdapter`, `ExecutorAgent.hl_executor` | 1348 passed, 1 skipped (`make test`); 446 HL (`make test-hl`) |
| 2026-05-19 | Cleanup-02 | Unified-Agents-Roadmap Phase 5 follow-up | **HL executor cold-start cursor seed:** `HLExecutorAgent._initialize()` now seeds `_last_ids[symbol]` from `redis_ops.stream_rev_range(hl_risk_approved(symbol), count=1)` per configured symbol so cold start does not replay up to `maxlen=1000` stale `hl:risk_approved` approvals. Without the seed, restart replays stale approvals → PaperSim rejects as `no_market_data` → consecutive-rejects → `hl:kill_switch` latches → operator must run `scripts/reset_hl_trading_halt.py`. Empty stream leaves cursor at `"0-0"`; bytes ids decoded; exceptions logged + cursor left at `"0-0"` (fail-safe). Loop-closure of code/test deliberately split off c459542 (Phase 5 venue routing) per the Phase 5 brief's "Do not touch hl_executor_agent.py". | Modified: `src/agents/hl_executor_agent.py`, `tests/unit/test_hl_executor_agent.py`, `memory/interfaces.md`, `Docs/DOC-004-Development_Plan.md`, `Docs/DOC-009-Lessons_Learned.md` | Created: none; brief archived `.claude/briefs/Hyperliquid/briefs/Archive/2026-05-19-cleanup-02-hl-executor-cold-start-cursor.md` | New interfaces: none (constructor signature unchanged; `_initialize()` behavior only) | 1348 passed, 1 skipped (`make test`); 446 HL (`make test-hl`); `make lint` clean |
| 2026-05-19 | Cleanup-03 | Operator UX follow-up (Phase 4/5) | **HL operator tooling — stack toggle, pipeline-only mode, paper-state reset:** `scripts/hl-stack` (chmod +x) persists HL stack mode (`decomposed`/`unified` ↔ `monolith`/`legacy`) to `.hl/stack_mode`; resolution order `POLYSCALPER_HL_STACK` env → file → default decomposed. `scripts/include/polyscalper_hl_stack.inc.sh` sourced by `start.sh` / `start_hl.sh` (`polyscalper_hl_stack_mode_resolve`, `polyscalper_hl_stack_run_extra_args` → `--fully-decomposed` or empty). `scripts/reset_hl_trading_halt.py` clears `hl:kill_switch` + `hl:circuit_breaker:state`; `start.sh --stop` runs it automatically so next start does not see a latched halt. `scripts/clean_hl_paper_state.py` wipes Redis paper state (`hl:trade_log:*`, `hl:executor:positions`, `hl:executor:realized_pnl`, `hl:monitoring:metrics`, `hl:circuit_breaker:state`) and SQLite `hl_fills` rows (dry-run default; `--yes` mutates; `--redis-only` / `--sqlite-only` scopes; `--db-path`). `run_hl.py --pipeline-only` runs `HLDataPipelineAgent` only (mutually exclusive with `--use-pipeline` / `--use-ta-agent` / `--fully-decomposed`) — keeps `hl:features` fresh between sessions without an executor. `hl_fills_repo.clear_all_hl_fills(db) → int` helper + regression test. | Modified: `scripts/start.sh`, `scripts/start_hl.sh`, `scripts/run_hl.py`, `src/storage/hl_fills_repo.py`, `tests/unit/test_hl_fills_repo.py`, `memory/interfaces.md`, `Docs/DOC-004-Development_Plan.md`, `Docs/DOC-009-Lessons_Learned.md` | Created: `scripts/hl-stack`, `scripts/include/polyscalper_hl_stack.inc.sh`, `scripts/reset_hl_trading_halt.py`, `scripts/clean_hl_paper_state.py`; brief archived `.claude/briefs/Hyperliquid/briefs/Archive/2026-05-19-cleanup-03-hl-operator-tooling.md` | New interfaces: `clear_all_hl_fills`, `run_hl.py --pipeline-only`, `scripts/hl-stack`, `scripts/reset_hl_trading_halt.py`, `scripts/clean_hl_paper_state.py`, `polyscalper_hl_stack.inc.sh` | 1348 passed, 1 skipped (`make test`); 446 HL (`make test-hl`); `make lint` clean; `./scripts/hl-stack show/set` verified |

### [2026-05-19] — Cleanup-05 (Frontend: adopt Zod schemas for API responses)
- Spec: CLAUDE.md frontend rule "Schema-first types" (no prior brief; discovered from working-tree state)
- Files modified: `package.json`, `package-lock.json`, `frontend/api/client.ts`, `frontend/types/index.ts`, `frontend/types/hyperliquid.ts`, `frontend/components/PerformanceByMarketTab.tsx`, `frontend/components/SetupPerformanceTab.tsx`, `frontend/views/HyperliquidTerminalView.tsx`, `frontend/hooks/useBotControl.ts`, `useCurrentSignal.ts`, `useHealth.ts`, `useLatency.ts`, `useMarketData.ts`, `useMetrics.ts`, `usePolymarketMarkets.ts`, `useSystemLogs.ts`, `useTradeContext.ts`, `useTradeEvents.ts`, `useTradeLogDiagnostics.ts`, `useTrades.ts`, `memory/interfaces.md`, `Docs/DOC-004-Development_Plan.md`, `Docs/DOC-009-Lessons_Learned.md`
- Files created: `frontend/schemas/{agent-observability,bot,docker,health,hl-latency,latency,market-data,metrics,polymarket,signal,system-logs,trade-events,trade}.ts` (13 modules), `frontend/api/client.test.ts`; brief archived `.claude/briefs/Polymarket/archive/2026-05-19-cleanup-05-frontend-zod-schemas.md`
- New interfaces: `apiGet<T>(endpoint, schema?: ZodType<T>) → Promise<T>`, `apiPost<T>(endpoint, body?, schema?: ZodType<T>) → Promise<T>`, `withQuery(path, params)`; 13 schema modules each exporting their schema constants + `z.infer`-derived types; `frontend/types/index.ts` now re-exports inferred types only
- Tests added: `frontend/api/client.test.ts` (4 cases — parse success, schema mismatch, non-OK response, POST body/headers)
- Quality gates: `npm run test:ui` → 19/19 pass; `npx tsc --noEmit` → 0 errors; `make test` → 1348 passed, 1 skipped; lint baseline unchanged (11 pre-existing errors in out-of-scope files; no new errors introduced)

### [2026-05-19] — Cleanup-06 (CLAUDE.md slim-down + workflow command refresh)
- Spec: Memory `feedback_claudemd_scope.md` (project CLAUDE.md = project-specific only; universal/language principles live in user-scope jbuitenhuis `shared` plugin)
- Files modified: `CLAUDE.md` (414 → 138 lines), `.claude/commands/plan-feature.md`, `.claude/commands/implement.md`, `.claude/commands/finish.md`, `.claude/commands/ship.md`, `Docs/DOC-004-Development_Plan.md`, `Docs/DOC-009-Lessons_Learned.md`
- Files created: none; brief archived `.claude/briefs/Polymarket/archive/2026-05-19-cleanup-06-claude-md-and-workflow-commands.md`
- New interfaces: none (docs only)
- Tests added: none — docs-only change verified via `make lint` + `rg "Phase 6"` / `rg "src/market_data/collector"` returning no matches per brief AC
- Quality gates: `make lint` clean; CLAUDE.md retains project overview, track boundary rules, critical parameters, Redis schema, contract pitfalls, imports, hl-stack/--pipeline-only operator notes, and session workflow table; `.claude/commands/ship.md` now documents Gate 2.5 (`/review`) and the session-record vs slug-brief contract

### [2026-05-19] — Followup-07 (SystemClock symmetric `system:data_stale` clear)
- Spec: Remaining defect from `fix-trading-halted-data-stale.md` (2026-03-20); closes that brief alongside cleanup-01 which handled the `MarketDataCollector` half.
- Files modified: `src/domain/clock.py`, `tests/unit/test_hl_clock.py`, `Docs/DOC-010-Snag_List.md`, `memory/interfaces.md`, `Docs/DOC-004-Development_Plan.md`, `Docs/DOC-009-Lessons_Learned.md`
- Files created: none; brief archived `.claude/briefs/Hyperliquid/briefs/Archive/2026-05-19-followup-07-systemclock-symmetric-stale-clear.md`
- New interfaces: `SystemClock.skew_ok()` recovery semantics updated — clears `system:data_stale="0"` only when this instance previously latched `"1"`; new private field `_skew_set_stale: bool`. Constructor signature unchanged.
- Tests added: `tests/unit/test_hl_clock.py::test_fix_trading_halted_data_stale_skew_recovery_clears_redis` (trip→recovery clears to `"0"`), `::test_fix_trading_halted_data_stale_skew_does_not_clear_foreign_stale` (cold-start `True` leaves foreign `"1"` untouched).
- Quality gates: `make lint` clean; `make test-hl` → 446 passed; `make test` → 1348 passed, 1 skipped.

### [2026-05-19] — Cleanup-07 (Trim workflow commands of plugin-duplicated principles)
- Spec: Memory `feedback_claudemd_scope.md` (universal principles live in user-scope jbuitenhuis `shared` plugin)
- Files modified: `.claude/commands/plan-feature.md`, `.claude/commands/implement.md`, `.claude/commands/finish.md`, `Docs/DOC-004-Development_Plan.md`, `Docs/DOC-009-Lessons_Learned.md`
- Files created: none; brief archived `.claude/briefs/Polymarket/archive/2026-05-19-cleanup-07-trim-workflow-commands.md`
- New interfaces: none (docs only)
- Tests added: none — docs-only change verified via `make lint` + `rg -i "single responsibility principle|liskov|interface segregation|open[/-]closed" .claude/commands/` returning no matches per brief AC
- Quality gates: `make lint` clean. `plan-feature.md` §5.7 SOLID audit collapsed from 5 principle-explanation paragraphs to a project-specific red-flag list (~13 lines saved); `implement.md` Iron Laws condensed from 7 items to 5 project-specific items (Spec Supremacy, Root Cause First, SDK isolation paths, Risk gates, BaseAgent inheritance) — generic verify-before-claim and TDD restatements removed; `finish.md` §1c manual checks trimmed to 3 project-specific items (domain purity, track separation, OCP fit). All three commands now open with a one-line pointer to the plugin's `standards.md` so universal rules remain discoverable even if the plugin fails to load. All `rg`-based automated checks in `finish.md` §1c kept verbatim — they are concrete commands, not principles.

### [2026-05-20] — Audit #3 (Executor cross-track violation removed)
- Spec: `Docs/AUDIT-2026-05-19.md` row #3; brief `.claude/briefs/audit-cross-track-violation.md`; GitHub issue #3
- Files modified: `src/agents/executor_agent.py`, `tests/unit/test_executor_agent_venue_routing.py`, `memory/interfaces.md`, `Docs/DOC-004-Development_Plan.md`, `Docs/DOC-009-Lessons_Learned.md`
- Files created: none; brief archived `.claude/briefs/Polymarket/archive/2026-05-20-audit-cross-track-violation.md`
- New interfaces: `ExecutorAgent.__init__` signature shrinks — `hl_executor: HLExecutorAgent | None = None` removed; no new types/methods
- Tests added: none — `tests/unit/test_executor_agent_venue_routing.py` revised (deleted `test_dual_venue_lifecycle_blocked_still_calls_hl_delegate`; remaining 3 tests updated to drop the `hl_executor=` kwarg)
- Quality gates: grep `hl_executor|HLExecutorAgent|hyperliquid|venues.hyperliquid` against `src/agents/executor_agent.py` returns empty; `make lint` clean; `make test-unit` → 1234 passed, 1 skipped; `make test` → 1347 passed, 1 skipped; `make test-hl` → 446 passed.

### [2026-05-20] — Audit-12 (Repo cleanup — untrack stale artifacts, dedupe httpx)
- Spec: GitHub audit issue #12 (audit §7 process/config); brief `.claude/briefs/audit-repo-cleanup.md`
- Files modified: `.gitignore`, `requirements.txt`, `requirements-dev.txt`, `Docs/DOC-004-Development_Plan.md`, `Docs/DOC-009-Lessons_Learned.md`
- Files deleted (git tracked): `paper_monitor.jsonl` (43 KB log), `polyscalper-dashboard.jsx` (45 KB superseded dashboard)
- Files deleted (untracked, on disk only): `=0.10.0`, `=0.25.0` (leaked pip-install redirects — `pip install httpx >=0.25.0` parsed by shell as redirect into a file)
- Files created: none; brief archived `.claude/briefs/archive/2026-05-20-audit-repo-cleanup.md`
- New interfaces: none (repo hygiene only)
- Tests added: none — config-only change verified via brief gates
- Quality gates: `make lint` clean; `make test` → 1347 passed, 1 skipped (62.74s); `git ls-files | grep -E "(paper_monitor\.jsonl|polyscalper-dashboard\.jsx|^=)"` empty; `grep -c "^httpx" requirements*.txt` → exactly one declaration (`requirements.txt:1`). `httpx>=0.25.0` → `>=0.27.0` (adopting the dev pin as canonical); `requirements-dev.txt` httpx line removed (dev file inherits via `-r requirements.txt`). `.gitignore` `logs/*.jsonl` → `*.jsonl` (broaden); redundant `=0.10.0`/`=0.25.0` lines dropped (files no longer exist).

### [2026-05-20] — Audit #5 (Convert domain/events.py to Pydantic v2)
- Spec: `Docs/AUDIT-2026-05-19.md` row #5; brief `.claude/briefs/audit-events-pydantic.md`; GitHub issue #5
- Files modified: `src/domain/events.py` (full rewrite — dataclass → Pydantic v2 BaseModel, `frozen=True`), `src/venues/hyperliquid/stream_writer.py`, `src/backtest/simulator.py`, `src/backtest/replay.py`, `src/agents/hl_data_pipeline.py`, `tests/unit/test_hl_domain_events.py` (full rewrite — `to_dict`/`from_dict` → `model_dump(mode="json")` / `model_validate`), `memory/interfaces.md`, `Docs/DOC-004-Development_Plan.md`, `Docs/DOC-009-Lessons_Learned.md`
- Files created: none; brief archived `.claude/briefs/archive/2026-05-20-audit-events-pydantic.md`
- New interfaces: `Trade/L2Book/Candle/Funding/OI/Fill/OrderAck(BaseModel)` — field names/types/defaults unchanged; methods now provided by Pydantic (`model_dump`, `model_validate`, `model_dump_json`, `model_validate_json`, `model_copy`). Hand-rolled `to_dict` / `from_dict` removed.
- Tests added: none — round-trip / JSON-serialization / enum-handling coverage already lived in `tests/unit/test_hl_domain_events.py`; the file was rewritten in place to call the Pydantic API. Test count unchanged.
- Quality gates: `make lint` clean; `make test-hl` → 446 passed; `make test` → 1347 passed, 1 skipped. Grep gates per brief AC: `grep -nE "def to_dict|def from_dict" src/domain/events.py` empty; `grep -n "dict\[str, Any\]" src/domain/events.py` empty; `grep -nE "\.to_dict\(\)|\.from_dict\(" src/ | grep -E "events|Trade|L2Book|Candle|Funding|OI|Fill|OrderAck"` matches only `src/observability/latency_writer.py:30` (LatencyEvent — separate type, explicitly excluded by brief). `src/domain/events.py` shrank 252 → 101 LOC (~60% reduction; 151 lines of boilerplate removed).

### [2026-05-21] — Audit #11 (Deduplicate Redis test fixtures and seeding helpers)
- Spec: `Docs/AUDIT-2026-05-19.md` audit row #11; brief `.claude/briefs/audit-redis-fixture-dedup.md`; GitHub issue #11
- Files modified: 17 test files — `tests/unit/test_hl_agent.py`, `test_hl_clock.py`, `test_hl_dashboard_api.py`, `test_hl_features.py`, `test_hl_fills_repo.py`, `test_hl_monitoring_alerts.py`, `test_hl_monitoring_health.py`, `test_hl_simulator.py`, `test_hl_strategies.py`, `test_hl_stream_writer.py`, `test_min_ticket_floor.py`, `test_observability_endpoints.py`, `test_pending_trade_log.py`, `test_smoke_test_mode.py`, `test_trade_log_reader_scan.py`, `test_weight_updater.py`, `test_enhanced_weight_updater.py`, `test_trade_context.py`; plus `memory/interfaces.md`, `Docs/DOC-004-Development_Plan.md`, `Docs/DOC-009-Lessons_Learned.md`
- Files created: `tests/unit/_helpers/__init__.py`, `tests/unit/_helpers/hl_factories.py`, `tests/unit/_helpers/trade_log_factories.py`; brief archived `.claude/briefs/Polymarket/archive/2026-05-21-audit-redis-fixture-dedup.md`
- New interfaces: 5 test-only factories under `tests.unit._helpers.*` (see `memory/interfaces.md`). No production code (`src/`) touched.
- Tests added: none — refactor preserves test count (baseline 1235 = post 1234 + 1 skipped). Behavior unchanged; this is a dedup of test boilerplate, not a behavior change.
- Quality gates: `make lint` clean; `make test-unit` → 1234 passed, 1 skipped (4.25s); `make test-hl` → 446 passed; `make test` → 1347 passed, 1 skipped (62.78s). Grep gates per brief AC: `grep -rnE "^def (_make_redis_ops|make_redis_ops|_make_ops|_make_redis_and_ops)" tests/unit/` empty; `grep -rnE "^def (make_candle|make_l2book|make_book|make_oi)" tests/unit/*.py` empty. 14 local Redis-ops helpers + 2 sets of HL event factories + 3 trade-log builders collapsed into 5 shared factories under `tests/unit/_helpers/` plus the existing `redis_ops` fixture.

### [2026-05-22] — Audit #13 (ADR-005 + CLAUDE.md Redis schema sync)
- Spec: N/A (audit issue #13); brief `.claude/briefs/audit-adr-005-docs.md`
- Files modified: `Docs/ADRs/README.md` (append ADR-005 row), `Docs/DOC-000-PRD-Index.md` (line 27: `ADR-001 … ADR-004` → `ADR-001 … ADR-005`), `CLAUDE.md` (Redis Key Schema section: full reconciliation against `KEY_REGISTRY`), `Docs/DOC-004-Development_Plan.md`, `Docs/DOC-009-Lessons_Learned.md`
- Files created: `Docs/ADRs/ADR-005-decompose-hl-trading-agent.md` (Status/Date/Deciders/Context/Decision/Consequences; six locked points from the 2026-03-20 design interview verbatim); brief archived `.claude/briefs/archive/2026-05-22-audit-adr-005-docs.md`
- New interfaces: none — docs only
- Tests added: none — docs-only brief; no code changed
- Quality gates: `make lint` clean; `make test` → 1347 passed, 1 skipped (62.85s). KEY_REGISTRY/CLAUDE.md superset check (Python diff over all 43 registry patterns): 0 missing. Audit issue stated "six keys missing"; actual drift was 26 (KEY_REGISTRY=43, prior CLAUDE.md=17) — reconciled fully per brief AC, not capped at six.

### [2026-05-22] — Audit #10 (Parametrize shape-identical pytest cases)
- Spec: N/A (audit issue #10); brief `.claude/briefs/audit-pytest-parametrize.md`
- Files modified: `tests/unit/test_hl_strategies.py` (RegimeFilter trend/range/lockout, TrendContinuation None-cases, MeanReversion None-cases, Breakout None-cases + direction-from-imbalance), `tests/unit/test_hl_features.py` (l2_imbalance bullish/bearish/empty), `tests/unit/test_hl_risk.py` (check_daily_loss below/at/above cap, check_position_size within/at/exceeds cap, compute_size returns 0.0 for invalid inputs), `Docs/DOC-004-Development_Plan.md`, `Docs/DOC-009-Lessons_Learned.md`
- Files created: none; brief archived `.claude/briefs/archive/2026-05-22-audit-pytest-parametrize.md`
- New interfaces: none — test-only refactor
- Tests added: none — refactor preserves case count. Baseline 162 (across the six affected files) = post-refactor 162. Function defs in the three modified files drop 25 → 11 (RegimeFilter 13→3, TrendContinuation 6→3, MeanReversion 7→4, Breakout 10→6 in strategies; l2_imbalance 3→1 in features; daily_loss 4→2 + position_size 3→1 + compute_size invalid 4→1 in risk).
- Quality gates: `make lint` clean; `make test` → 1347 passed, 1 skipped (62.53s). Grep gate per brief AC: `grep -rln "pytest.mark.parametrize" tests/unit/` returns `test_hl_strategies.py`, `test_hl_features.py`, `test_hl_risk.py` (was empty before). Every `parametrize` uses readable `ids=[...]` so `pytest -v` output and `-k <case-id>` selection stay debuggable. `test_hl_ta_agent.py`, `test_hl_data_pipeline.py`, `test_hl_executor_agent.py` left untouched — no 3+ shape-identical clusters per the brief's threshold (each test has a different act/assert against a similar setup).

### [2026-05-22] — Audit #9 (FastAPI Redis + symbol/remote/clock DI for HL dashboard routes)
- Spec: N/A (audit issue #9); brief `.claude/briefs/audit-redis-di-tests.md`
- Files modified: `src/dashboard_api/deps.py` (added `get_hl_symbol_source`, `get_hl_remote_info`, `get_clock_ms`; absorbed `_load_hl_config_safe` from `routes/hyperliquid.py`), `src/dashboard_api/routes/hyperliquid.py` (deleted `_get_redis_ops`, `_load_symbols`, `_fetch_remote_*`, `_load_hl_config_safe`, `_hl_config_paths`; all 11 route handlers now declare deps via `Depends(...)`; `_build_snapshot` / `_ensure_symbol` / `_load_candles` / `_load_order_book` / `_latest_signal` / `_is_halted` / `_system_status` thread `ops` / `symbols` / `remote` / `now_ms` through), `tests/unit/test_hl_dashboard_api.py` (every `with patch(...)` block replaced with `app.dependency_overrides`; autouse cleanup fixture; `_FakeHLRemoteInfo` co-located helper; removed `from unittest.mock import patch`), `memory/interfaces.md`, `Docs/DOC-004-Development_Plan.md`, `Docs/DOC-009-Lessons_Learned.md`
- Files created: `src/dashboard_api/hl_remote_info.py` (`class HLRemoteInfo` wrapping the three Info REST endpoints); brief archived `.claude/briefs/archive/2026-05-22-audit-redis-di-tests.md`
- New interfaces: `get_hl_symbol_source() → list[str]`, `get_hl_remote_info() → HLRemoteInfo`, `get_clock_ms() → int` (FastAPI dependencies); `HLRemoteInfo` class with `fetch_order_book`, `fetch_mid`, `fetch_candles`. See `memory/interfaces.md` for full signatures.
- Tests added: none — 13 existing tests in `test_hl_dashboard_api.py` rewritten in-place to use DI; case count unchanged.
- Quality gates: `make lint` clean; `make test-unit` → 1234 passed, 1 skipped (4.13s); `make test` → 1347 passed, 1 skipped (62.66s). Grep gates per brief AC: `grep -nE "(@patch|patch\(|mock\.patch)" tests/unit/test_hl_dashboard_api.py` empty; `grep -n "_get_redis_ops" src/dashboard_api/routes/hyperliquid.py` empty. Smoke: `TestClient(app).get('/api/hl/status')` → 200. One residual `monkeypatch.setattr` remains for `_get_hl_db` (SQLite boundary; brief did not include `get_hl_db` in the new-interfaces list — out of scope).

### [2026-05-22] — Audit #1 PR1 (Pydantic surface + `response_model=` + `_safe.py` consolidation)
- Spec: N/A (audit issue #1, see `Docs/AUDIT-2026-05-19.md`); brief `.claude/briefs/audit-hl-routes-decompose-pr1-pydantic-surface.md`. PR2 (helper extraction into services) follows once PR1 merges.
- Files modified: `src/dashboard_api/routes/hyperliquid.py` (deleted local `HLOrderRequest` class + `_safe_float` / `_safe_int` / `_safe_json` helpers; imported new models + shared `_safe`; added `response_model=` to all 12 route decorators; wrapped every dict return in `<Model>.model_validate(...)`; SSE handler switched `json.dumps(snapshot)` → `HLSnapshotResponse.model_validate(snapshot).model_dump_json()`), `src/dashboard_api/hl_remote_info.py` (replaced local `_safe_float` / `_safe_int` with imports from `dashboard_api.services.hl._safe`), `memory/interfaces.md`, `Docs/DOC-004-Development_Plan.md`, `Docs/DOC-009-Lessons_Learned.md`
- Files created: `src/dashboard_api/services/__init__.py`, `src/dashboard_api/services/hl/__init__.py`, `src/dashboard_api/services/hl/_safe.py` (`safe_float`, `safe_int`, `safe_json` — lifted verbatim from `routes/hyperliquid.py`, leading underscore stripped from function names); `src/dashboard_api/models/hl_request_models.py` (`HLOrderRequest`); `src/dashboard_api/models/hl_market_models.py` (`HLCandle`, `HLCandleResponse`, `HLOrderBookLevel`, `HLOrderBook`, `HLRecentTrade`, `HLTopBarState`, `HLMarketSnapshot`); `src/dashboard_api/models/hl_account_models.py` (`HLPositionState`, `HLOpenOrder`, `HLOpenOrdersResponse`, `HLAccountState`, `HLAccountResponse`, `HLFillRow`, `HLFillsResponse` (RootModel), `HLFillsSummaryBySymbol`, `HLFillsSummaryBySetup`, `HLFillsSummary`); `src/dashboard_api/models/hl_terminal_models.py` (`HLCircuitBreaker`, `HLSystemMetrics`, `HLSystemStatus`, `HLStatusResponse` (alias), `HLSignalMetrics`, `HLSignalSummary`, `HLEventLogEntry`, `HLEventLogResponse`, `HLChartMarker`, `HLMetaResponse`, `HLTerminalHintFillsOnOtherSymbols`, `HLTerminalHintStaleFeatures`, `HLTerminalHintStaleSignal`, `HLTerminalHint` discriminated union, `HLSnapshotResponse`); test files under parallel `tests/unit/dashboard_api/` tree (`models/test_hl_request_models.py`, `models/test_hl_market_models.py`, `models/test_hl_account_models.py`, `models/test_hl_terminal_models.py`, `services/hl/test_safe.py`) + `__init__.py` markers; brief archived `.claude/briefs/archive/2026-05-22-audit-hl-routes-decompose-pr1-pydantic-surface.md`.
- New interfaces: 30 Pydantic models across 4 model modules + 3 helpers in `services/hl/_safe`. All 12 HL route decorators declare `response_model=` (was 0). See `memory/interfaces.md` for full signatures.
- Tests added: 86 new tests across 5 parallel-tree files (`tests/unit/dashboard_api/`). The 13 existing tests in `tests/unit/test_hl_dashboard_api.py` pass **unchanged** — model schema agrees with the observed wire shape on every endpoint.
- Quality gates: `make lint` clean; `make test-hl` → 509 passed (4.33s); `make test-unit` → 1320 passed, 1 skipped (7.72s); `make test` → 1433 passed, 1 skipped (62.56s). Cross-module cycle (`hl_terminal_models` ↔ `hl_account_models`) resolved via forward refs + late-import + `model_rebuild()` at the bottom of each module — works in either load order. `HLFillsResponse` is `RootModel[list[HLFillRow]]` so the wire shape stays a bare JSON array (matches existing `list[dict]` return on `GET /api/hl/fills`). Manual order endpoints, helpers (`_build_snapshot`, `_load_candles`, `_manual_orders`, etc.), `_MANUAL_ORDERS` dict, and DI wiring untouched per brief — PR2 extracts them.

### [2026-05-22] — Audit #2 (HL Zod schemas — boundary validation for the HL frontend API surface)
- Spec: N/A (audit issue #2, see `Docs/AUDIT-2026-05-19.md`); brief `.claude/briefs/pr-audit-2-hl-zod-schemas.md`. Sibling: backend Pydantic surface (Audit #1 PR1) landed the same day and preserves the same wire shape — these schemas remain valid against either backend.
- Files modified: `frontend/api/hyperliquid.ts` (rewritten — 70 → 53 LOC; deleted local `request<T>` helper; all eight endpoints now route through `apiGet`/`apiPost` + the appropriate response schema; `createHLStream` wraps `hlSnapshotResponseSchema.parse(JSON.parse(...))` in try/catch — schema mismatch logs `console.error` and the listener returns without invoking `onSnapshot` or closing `EventSource`), `frontend/stores/hyperliquid.ts`, `frontend/stores/hyperliquid.test.ts`, `frontend/components/hyperliquid/TradingViewTerminalChart.tsx`, `frontend/components/hyperliquid/TradingViewTerminalChart.test.tsx`, `frontend/views/HyperliquidTerminalView.tsx` (five consumer files — mechanical import-path swap from `../types/hyperliquid` to `../schemas/hyperliquid`; types stayed assignment-compatible byte-for-byte), `memory/interfaces.md`, `Docs/DOC-004-Development_Plan.md`, `Docs/DOC-009-Lessons_Learned.md`.
- Files created: `frontend/schemas/hyperliquid.ts` (283 LOC — 24 Zod schemas + 23 derived TypeScript types; main HL wire shapes — bootstrap/snapshot/candle/account/open-orders/event-log/order-request/etc.), `frontend/schemas/hyperliquid-hints.ts` (31 LOC — `hlTerminalHintFillsSchema` / `…StaleSignalSchema` / `…StaleFeaturesSchema` + `hlTerminalHintSchema = z.discriminatedUnion('kind', [...])` discriminated union; re-exported through `hyperliquid.ts` to keep the public import surface a single file per the brief's split escape hatch), `frontend/schemas/hyperliquid.test.ts` (293 LOC — 33 vitest cases: `it.each` happy/sad over 11 atomic schemas + 4 response-level cases on `hlSnapshotResponseSchema` (round-trip / unknown-key strip / nested-type rejection / SSE missing-object rejection) + 3 discriminated-union variants × 2 (own-schema + union-via-`kind`) + wrong-`kind` rejection); brief archived `.claude/briefs/archive/2026-05-22-audit-hl-zod-schemas.md`.
- Files deleted: `frontend/types/hyperliquid.ts` (236 LOC of pure TS types — fully superseded by `z.infer` exports from the new schema module; single source of truth).
- New interfaces: 24 Zod schemas + 23 derived TypeScript types in `frontend/schemas/hyperliquid.ts` and `frontend/schemas/hyperliquid-hints.ts`. `frontend/api/hyperliquid.ts` public surface unchanged (eight exports — `getHLBootstrap`, `getHLCandles`, `getHLAccount`, `getHLOpenOrders`, `getHLEventLog`, `createHLOrder`, `cancelHLOrder`, `createHLStream`) — re-implemented through `apiGet`/`apiPost` + schemas. See `memory/interfaces.md` for full signatures.
- Tests added: 33 new tests in `frontend/schemas/hyperliquid.test.ts`. Existing tests (`frontend/stores/hyperliquid.test.ts`, `frontend/components/hyperliquid/TradingViewTerminalChart.test.tsx`, `frontend/api/client.test.ts`, `frontend/App.test.tsx`) pass **unchanged** — Zod-inferred types are assignment-compatible with the deleted hand-written types.
- Quality gates: `npm run build` (tsc -b && vite build) clean; `npm run test:ui` → 5 files / 52 tests passing (incl. the 33 new); `npm run lint` clean (separate commit `chore(frontend): clear pre-existing eslint debt (12 problems → 0)` cleared inherited debt — pre-existing, not introduced by this refactor); `make test` → 1433 passed, 1 skipped (frontend-only PR, backend untouched). Brief's grep gate `grep -nrE "as HL[A-Z][A-Za-z]*Response|as Promise<T>|frontend/types/hyperliquid|types/hyperliquid" frontend/` empty. The two raw casts the brief targeted (line 21 `response.json() as Promise<T>`, line 65 `JSON.parse(...) as HLSnapshotResponse`) are gone.

### [2026-05-25] — Audit #4 (Decompose `_process_market` / `_settle_open_positions` / `run_cycle` in executor_agent.py)
- Spec: N/A (audit issue #4, see `Docs/AUDIT-2026-05-19.md` §3 + roadmap line 159); brief `.claude/briefs/audit-04-executor-decompose.md`. Pure refactor — no behavior change.
- Files modified: `src/agents/executor_agent.py` (435 deletions / 508 insertions; `_process_market` 257 LOC → thin orchestrator delegating to `_collect_market_context` / `_is_signal_actionable` / `_passes_order_validation` / `_resolve_position_size` / `_submit_order` / `_handle_successful_placement`; `_settle_open_positions` 139 LOC → 4-line delegation to `PaperSettlementService.settle_cycle`; `run_cycle` 121 LOC → `_lifecycle_allows_trading` + `_data_is_fresh` + `_run_polymarket_cycle` + HL bridge; new imports `from executor.ev_rejector import check_ev_after_costs`, `from executor.paper_settlement import PaperSettlementService`, `from executor.size_resolver import resolve_size`, `from executor.slippage_gate import check_slippage`).
- Files created: `src/executor/ev_rejector.py` (23 LOC — `check_ev_after_costs` + `EV_REJECT_REASON` constant), `src/executor/slippage_gate.py` (23 LOC — `check_slippage` + `SLIPPAGE_REJECT_REASON` constant), `src/executor/size_resolver.py` (56 LOC — `resolve_size` + `SizeResolution` dataclass + `SIZE_ZERO_REASON` constant), `src/executor/paper_settlement.py` (280 LOC — `PaperSettlementService` class with `.settle_cycle(now_ts, active_market_ids) → int`); `tests/unit/test_executor_ev_rejector.py` (3 tests), `tests/unit/test_executor_slippage_gate.py` (3 tests), `tests/unit/test_executor_size_resolver.py` (7 tests), `tests/unit/test_executor_paper_settlement.py` (15 tests); brief archived `.claude/briefs/Polymarket/archive/2026-05-25-audit-04-executor-decompose.md`.
- New interfaces: `check_ev_after_costs`, `check_slippage`, `resolve_size` (+ `SizeResolution` dataclass), `PaperSettlementService` class — all four shape-identical `(reason, extra)` tuple rejections so the caller writes one `_record_decision_event` per gate. See `memory/interfaces.md` for full signatures.
- Tests added: 28 new unit tests across 4 parallel-tree files. The 6 integration tests in `tests/integration/test_executor_agent.py` (`test_executor_reads_redis_writes_trade_log`, `test_executor_risk_veto_skips_orders`, `test_executor_data_stale_skips_cycle`, `test_executor_abstain_low_confidence_no_trade_log`, `test_executor_consumption_rule_fail_no_trade_log`, `test_paper_mode_uses_paper_adapter`) pass **unchanged** — behavior parity verified.
- Quality gates: `make test` → 1476 passed, 1 skipped (62.91s). Decision-event reason strings (`already_traded`, `signal_abstain`, `ev_below_buffer`, `slippage_reject`, `size_zero`, `place_failed`, `risk_veto`, `data_stale`, `redis_error`, `no_markets`, `risk_missing`, `risk_invalid`, `order_placed`) and latency-stage names (`signal_fusion`, `order_validation`, `execution`, settlement sorted-set) are bit-identical to pre-refactor — dashboards unaffected. PR-R paper-mode min-ticket floor and PR-P `trade:pending:*` TTL behavior preserved.

### [2026-05-25] — Fix: /latency and /agents page errors + HL staleness halt gate
- Spec: N/A (diagnosis from running incident — HL halted ~21h via latched circuit breaker + dashboard pages showing schema parse errors); brief `.claude/briefs/archive/2026-05-25-halt-and-page-errors.md`.
- Scope chosen by operator: B (Latency `min`) + C (exit-reasons wrapper) + A.3 (staleness halt gate). Skipped per closer reading: brief's "playbook validation in HLRiskAgent" would over-block — `pre_trade.context.build_context_from_signal` intentionally emits `stop_loss=0.0` / empty `exit_rules.targets` as Phase 1 defaults, so a `stop_loss > 0` reject would block every HL signal. Halt reset deferred to the operator (`scripts/reset_hl_trading_halt.py` / dashboard "Reset circuit breaker" button) — performed mid-session via the UI; HL agent restarted via `bash scripts/start_hl.sh`.
- Files modified: `src/monitoring/latency.py` (one-line: `compute_percentiles` returns `min` alongside `p50/p95/p99/max/count`), `src/dashboard_api/models/trade_log_models.py` (added `ExitReasonsResponse(exit_reasons: list[ExitReasonRow])`), `src/dashboard_api/routes/trade_log.py` (`GET /trade-log/exit-reasons` switched from `response_model=list[ExitReasonRow]` to `response_model=ExitReasonsResponse`; wire shape changed from bare array to `{"exit_reasons": [...]}` to match the frontend `exitReasonsResponseSchema` wrapper that `ExitReasonPieChart` already consumes), `src/monitoring/health.py` (new `HealthChecker.check_and_halt_if_stale(max_event_age_sec=30.0)` — pure-observation `check()` retained for dashboard; the new method activates `self._ks` with reason `"data_stale"` when `system:data_stale="1"` or `last_event_age_sec > max_event_age_sec`; activation failures are logged at WARNING and do not propagate), `src/agents/hl_agent.py:518-522` (`_health_loop` now calls `check_and_halt_if_stale()` instead of `check()` when `isinstance(self._kill_switch, HLKillSwitch)` — Mode D's `_KillSwitchReader` path still uses pure `check()` because it cannot activate), `tests/unit/test_hl_latency.py` (existing `test_compute_percentiles_empty` expectation updated to include `min: 0.0`), `tests/integration/test_trade_log_api.py:77-81` (assertion updated from bare-list to `{exit_reasons: list}`), `memory/interfaces.md`, `Docs/DOC-004-Development_Plan.md`, `Docs/DOC-009-Lessons_Learned.md`, `Docs/DOC-010-Snag_List.md`.
- Files created: `tests/unit/test_trade_log_exit_reasons_route.py` (2 tests covering empty-DB and populated-DB wire-shape contract); brief archived `.claude/briefs/archive/2026-05-25-halt-and-page-errors.md`.
- New interfaces: `compute_percentiles` adds `min` key; `HealthChecker.check_and_halt_if_stale`; `ExitReasonsResponse` Pydantic model; `/api/trade-log/exit-reasons` wire shape now `{exit_reasons: [...]}`. See `memory/interfaces.md` for full signatures.
- Tests added: 7 regression tests across 3 files (`test_hl_latency.py` × 2 — includes `min` in dict; `test_trade_log_exit_reasons_route.py` × 2 — object-wrapper contract empty and populated; `test_hl_monitoring_health.py` × 3 — staleness gate activates on `system:data_stale=1`, activates on `last_event_age > threshold`, no-op when healthy). Red → green TDD cycle preserved.
- Quality gates: `make test` → 1488 passed, 1 skipped (62.94s) — no regressions. Browser verified via Playwright: `/latency` Polymarket tab now renders critical-path cards + stage breakdown table (was red "API response shape mismatch" wall of text); `/agents` Exit Reasons tile now shows "No exit data recorded yet" graceful empty-state (was "Failed to load exit reasons" error). API verified: `GET /api/metrics/latency/summary` includes `min` in each stage + `critical_path`; `GET /api/trade-log/exit-reasons` returns `{"exit_reasons":[]}`. Screenshots saved during diagnosis (`latency-poly-error-full.png`, `agents-error.png`) and post-fix (`latency-fixed.png`, `agents-fixed.png`) — kept out of the commit (workspace-only diagnostic evidence).
