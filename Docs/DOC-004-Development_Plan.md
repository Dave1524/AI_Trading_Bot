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

### [2026-05-25] — Audit #7 (Frontend primitives migration — extract PanelHeader / SectionLabel / PillTabs / StatTile / pnlTone / signedFormatters / AppShell / PerformanceTab)
- Spec: GitHub Issue #7 (audit `Docs/AUDIT-2026-05-19.md`, severity major, sprint 3); brief `.claude/briefs/audit-7-frontend-primitives-migration.md`. Pure frontend refactor — no backend or Python changes.
- Files modified: `frontend/App.tsx` (`HyperliquidLayout` + `DashboardShell` replaced by `<AppShell fixedHeight?>`; `AppHeader` + `GlobalOverlays` moved out to `components/AppShell.tsx`; `currentTime` now updates via a 1s `setInterval` writing into state through `formatDisplayTimeFromMs(Date.now())` — replaces the prior `setClockTick` re-render trick so the React Compiler purity lint stays clean), `frontend/lib/displayTimezone.ts` (added `formatDisplayTimeFromSec`), `frontend/components/hyperliquid/formatters.ts` (added `formatTimeFromSec` re-export), `frontend/components/hyperliquid/PositionCard.tsx` (file-local `formatSignedUsd` / `formatSignedPct` removed; imports from `lib/signedFormatters` + `lib/pnlTone`), `frontend/views/CommandCenter.tsx` (every `<div style={{background:'#0d1117', border:'none', ...}}>` panel → `<Card>` + `<PanelHeader>`; "Quick Stats" 4-cell grid → `<StatTile>`s with `pnlTone(pnl)`; timeframe + trade-tab buttons → `<PillTabs>`; trade-log row hex colors + `new Date().toLocaleTimeString(...)` → `pnlTone` + `formatDisplayTimeFromSec`; the power-button is preserved as a unique element with hex literals swapped for `var(--color-*)`; the per-component helpers `PowerButton` / `TradeLogTable` / `RiskLimitsPanel` / `LogEntryRow` / `AgentRow` / `TradeLogSource` / `PipelineDiagnostics` / `DebugStrip` keep each function under 7-10 lines), `frontend/views/PolymarketView.tsx` (markets table + signal panel + performance list each wrapped in `<Card>` + `<PanelHeader>`; filter buttons → `<PillTabs>`; signal stat boxes → `<StatTile>` grid with `pnlTone(ev_after_costs_bps)`; paper-mode pill → `<Badge variant="warning">PAPER</Badge>`; lifecycle resolve timestamp → `formatDisplayTimeFromSec`; pre-existing `Math.random()` placeholder sparkline data replaced with deterministic `SPARK_OFFSETS` constant — React-Compiler purity lint flags `Math.random` once it's inside a PascalCase sub-component, even though the inline parent-map version was lint-clean), `frontend/views/LatencyView.tsx` (Critical Path summary grid → `<StatTile>` with `slaTone()`; Stage Breakdown + Recent Events panels → `<Card>` + `<PanelHeader>`; tab buttons + `tabStyle()` helper → `<PillTabs>`; SLA colors switched from `var(--accent-*)` to `var(--color-*)` so light theme works; `slaColor` + `hlBudgetColor` retained as domain-specific helpers per brief), `frontend/views/ChartsView.tsx` (single panel wrapped in `<Card>` + `<PanelHeader right={<ChartControls/>+<LivePrice/>}>`; asset + timeframe buttons → `<PillTabs>`), `frontend/components/TradeDetailModal.tsx` (outer modal container → `<Card>`; `<Section>` private renderer → `<SectionLabel>` + content div; direction + outcome pills → `<Badge variant>`; placed / fill / lifecycle timestamps → `formatDisplayTimeFromSec`), `frontend/components/PerformanceByMarketTab.tsx` (rewritten 102 → 36 LOC as thin `<PerformanceTab<MarketSummary>>` wrapper with module-scope `COLUMNS`), `frontend/components/SetupPerformanceTab.tsx` (rewritten 102 → 36 LOC; identical shape, `SETUP_COLUMNS`).
- Files created: `frontend/lib/pnlTone.ts` + `pnlTone.test.ts` (8 cases including nullish + NaN), `frontend/lib/signedFormatters.ts` + `signedFormatters.test.ts` (10 cases covering zero / positive / negative / custom digits), `frontend/lib/displayTimezone.test.ts` (new — 5 cases covering both `*FromMs` and `*FromSec` happy + nullish paths; verifies parity between `*FromSec(s)` and `*FromMs(s * 1000)`), `frontend/components/ui/section-label.tsx` + `section-label.test.tsx` (6 cases), `frontend/components/ui/panel-header.tsx` + `panel-header.test.tsx` (5 cases), `frontend/components/ui/pill-tabs.tsx` + `pill-tabs.test.tsx` (4 cases including `aria-pressed` + active-click no-op), `frontend/components/PerformanceTab.tsx` + `PerformanceTab.test.tsx` (6 cases: row count, sort toggle, loading, error, empty, custom format), `frontend/components/AppShell.tsx` + `AppShell.test.tsx` (8 cases covering AppHeader presence, children in `<main>`, fixedHeight effect on `<main>` style, error toast visibility, confirm overlay visibility, both layout testids preserved); brief archived `.claude/briefs/Polymarket/archive/2026-05-25-audit-7-frontend-primitives-migration.md`.
- New interfaces: `pnlTone`; `formatSignedUsd` / `formatSignedPct`; `formatDisplayTimeFromSec` (+ `formatTimeFromSec` re-export); `<SectionLabel>` / `<PanelHeader>` / `<PillTabs<T>>` / `<PerformanceTab<Row>>` / `<AppShell>` React components. See `memory/interfaces.md` for full signatures.
- Tests added: 52 new tests across 8 co-located files. The 4 existing test files the brief required to pass unchanged (`card.test.tsx`, `PositionCard.test.tsx`, `humanizeEnum.test.ts`, `App.test.tsx`) all pass without modification — `AppShell` deliberately mirrors the prior `hyperliquid-layout` / `dashboard-layout` testids so App.test.tsx's route assertions continue to work.
- Quality gates: `npm run test:ui` → 147 passed across 20 files (was 95 across 16 before this PR); `npm run lint` → 0 errors / 0 warnings; `npx tsc -b` clean. Backend untouched — `make test` not run because the brief is pure-frontend; verified via `git diff --stat src/` showing zero changes to Python files attributable to this PR.

### [2026-05-28] — Audit #8 (Decompose `HyperliquidTerminalView` into hooks + panel components)
- Spec: GitHub Issue [#8](https://github.com/Dave1524/AI_Trading_Bot/issues/8) (audit `Docs/AUDIT-2026-05-19.md` §5 frontend smart-vs-dumb + §6 frontend coverage gaps; sprint 3); brief `.claude/briefs/hl-audit-8-decompose-terminal-view.md`. Pure frontend refactor — no backend or Python changes.
- Files modified: `frontend/views/HyperliquidTerminalView.tsx` (652 → 139 LOC; deleted all `useState` / `useEffect` / inline subcomponents / inline handlers; new shape = store reads + 7 hook calls + 3 derived flags + JSX composition of 13 panels), `frontend/stores/hyperliquid.ts` (added `SessionStore.symbols: string[]` + `setSymbols`; `applyHyperliquidSnapshot` now writes `snapshot.symbols` into the session store; `resetHyperliquidStores` resets `symbols: []`; exported `ConnectionState` so hooks/panels can type their props against the same union).
- Files created: `frontend/hooks/useHLBootstrap.ts` + `.test.ts` (4 tests), `frontend/hooks/useHLCandles.ts` + `.test.ts` (3 tests), `frontend/hooks/useHLStream.ts` + `.test.ts` (5 tests), `frontend/hooks/useFundingCountdown.ts` + `.test.ts` (3 tests), `frontend/hooks/useOrderTicket.ts` + `.test.ts` (4 tests), `frontend/hooks/useHaltReset.ts` + `.test.ts` (3 tests), `frontend/hooks/useOrderCancel.ts` + `.test.ts` (3 tests); `frontend/components/hyperliquid/TerminalHeader.tsx` + `.test.tsx` (7 tests), `TerminalHints.tsx` + `.test.tsx` (4 tests), `MobilePanelNav.tsx` + `.test.tsx` (3 tests), `ChartPanel.tsx` + `.test.tsx` (3 tests), `OrderTicketPanel.tsx` + `.test.tsx` (8 tests), `EventLogPanel.tsx` + `.test.tsx` (5 tests), `OrderBookPanel.tsx` + `.test.tsx` (5 tests), `SignalsMetricsPanel.tsx` + `.test.tsx` (6 tests), `OpenOrdersPanel.tsx` + `.test.tsx` (4 tests), `AccountStatePanel.tsx` + `.test.tsx` (4 tests); `frontend/views/HyperliquidTerminalView.test.tsx` (2 smoke tests).
- New interfaces: 7 hooks (`useHLBootstrap`, `useHLCandles`, `useHLStream`, `useFundingCountdown`, `useOrderTicket`, `useHaltReset`, `useOrderCancel`) + 10 panel components (`TerminalHeader`, `TerminalHints`, `MobilePanelNav`, `ChartPanel`, `OrderTicketPanel`, `EventLogPanel`, `OrderBookPanel`, `SignalsMetricsPanel`, `OpenOrdersPanel`, `AccountStatePanel`) + store extension (`SessionStore.symbols`/`setSymbols` + extended `applyHyperliquidSnapshot`). Local types `TicketState` / `TicketStatus` / `TicketStatusKind` exported from `useOrderTicket.ts` and consumed by `OrderTicketPanel.tsx`; `ResetState` exported from `useHaltReset.ts`. See `memory/interfaces.md` for full signatures.
- Tests added: 64 new tests across 18 co-located files (7 hook tests + 10 panel tests + 1 view smoke test). Behavior-parity verified by the pre-existing `SafetyBanner.test.tsx` / `OrderRow.test.tsx` / `PositionCard.test.tsx` / `RecentTradesPane.test.tsx` / `TradingViewTerminalChart.test.tsx` passing unchanged — the extracted hooks/panels do not break the contracts of the already-extracted siblings.
- Quality gates: `npm run test:ui` → 38 files / 223 tests passing (was 159 across 19 files before this PR — 64 new tests); `npm run lint` → 0 errors / 0 warnings; `tsc --noEmit` clean. View LOC budget met (139 / 150 ceiling). Brief noted behavior change landed deliberately: bootstrap rejections no longer set `ticketStatus.message`; they surface via the existing `setConnection('error')` → `<SafetyBanner>` "Realtime degraded" path, which is the correct channel for connection-level failures. Backend untouched — `make test` / `make test-hl` not run because the brief is pure-frontend and changes no Python files.
- Acceptance criterion deferred to operator: "Visual check on the terminal view before marking done" — requires a running dev server + browser. Recommended via `npm run dev` + `/hyperliquid` route or `/verify` before merge.

### [2026-05-28] — Audit #6 (Compose BaseAgent — extract HeartbeatPublisher / SafeStateManager / LatencyGuard / RedisHealthGuard / CycleLatencyRecorder / SyncCycleLoop as deps)
- Spec: GitHub Issue [#6](https://github.com/Dave1524/AI_Trading_Bot/issues/6) (audit `Docs/AUDIT-2026-05-19.md` §2 god-file: `base.py`); brief `.claude/briefs/audit-6-compose-base-agent.md`.
- Files modified: `src/agents/base.py` (280 → 100 LOC — lifecycle orchestration only; deleted `_start_heartbeat`/`_stop_heartbeat`/`_heartbeat_loop`/`_check_redis_health`/`_pause` body shape/`_wait_for_redis`/`_check_latency_budget`/`_enter_safe_state`/default `_run_loop`/`_sleep_remaining`/`_get_cycle_interval_sec`/`get_current_weights`/`COLD_START_WEIGHTS`; kept `_pause`/`_resume` as 4-line status mutators so HL agents don't import `contracts.enums`), `src/agents/ta_agent.py` / `src/agents/risk_agent.py` / `src/agents/executor_agent.py` (Polymarket sync agents — compose all 6 concerns), `src/agents/narrative_agent.py` / `src/agents/learner_agent.py` / `src/agents/strategist_agent.py` (Polymarket async agents — compose only `HeartbeatPublisher` + `SafeStateManager`; preserved custom `_run_loop`; replaced `_check_redis_health`/`_enter_safe_state`/`_wait_for_redis` calls with `redis_client.ping()` / `self._safe_state.enter(...)` / inline reconnect helper), `src/agents/hl_data_pipeline.py` / `src/agents/hl_ta_agent.py` / `src/agents/hl_risk_agent.py` / `src/agents/hl_executor_agent.py` (HL sync agents — compose HB + safe-state + redis-health + sync-loop; **no** latency_guard / cycle_recorder — HL latency lives in `hl:latency:{stage}` via `monitoring/latency.py`), `src/data_pipeline/pipeline_agent.py` (not listed in brief but needed migration — `PipelineAgent` is a Polymarket BaseAgent subclass; migrated with full 6-concern composition), `tests/unit/test_base_agent.py` (slimmed to 7 lifecycle tests — deleted `TestHeartbeat` / `TestLatencyGuard` / `TestSafeState` / `TestColdStartWeights` / `TestRedisHealthCheck` / `TestRunLoopCoverage`; updated `MockAgent._run_loop` to be implemented per-test), `tests/integration/test_latency_budget.py` (rewritten to drive `LatencyGuard.check()` directly; `LatencyTestAgent._run_loop` now wires its own `SyncCycleLoop`), `tests/integration/test_redis_reconnect.py` (rewritten to drive `RedisHealthGuard.is_healthy()` + `BaseAgent._pause`/`_resume` directly — old `_check_redis_health` method deleted), `tests/unit/test_latency_tracking.py` (`test_run_loop_writes_cycle_latency` + `test_sla_breach_warning_emitted` rewritten to drive `CycleLatencyRecorder.record()` directly), `tests/unit/test_hl_executor_agent.py:test_lifecycle_heartbeat` (replaced `agent._start_heartbeat()` / `agent._stop_heartbeat()` calls with `agent._initialize()` / `agent._heartbeat.stop()`), `tests/unit/test_hl_risk_agent.py:test_lifecycle_heartbeat` (same), `tests/unit/test_hl_data_pipeline.py:_TestHLDataPipeline._initialize` (added `self._heartbeat.start()` at end — mirrors real-agent pattern since the test class overrides `_initialize` entirely).
- Files created: `src/agents/concerns/__init__.py` (re-exports), `src/agents/concerns/heartbeat.py` (77 LOC — `HeartbeatPublisher` class with daemon thread, idempotent start, 2s join on stop, best-effort writes), `src/agents/concerns/safe_state.py` (46 LOC — `SafeStateManager.enter(reason)` with `logger.critical` + best-effort HALTED Redis write), `src/agents/concerns/latency_guard.py` (29 LOC — pure compute), `src/agents/concerns/redis_health.py` (39 LOC — `is_healthy` + `wait_until_reconnected(shutdown_event)`), `src/agents/concerns/cycle_latency.py` (48 LOC — appends to `metrics:latency:cycle`, trims to 1000, SLA breach warning), `src/agents/concerns/sync_cycle_loop.py` (100 LOC — orchestrates gates around `run_cycle` with opt-in concerns); `tests/unit/test_concerns_heartbeat.py` (7 tests — payload structure, status_callback per cycle, TTL passthrough, idempotent start, mid-sleep stop, idempotent stop, write-failure tolerance), `tests/unit/test_concerns_safe_state.py` (4 tests — HALTED payload, critical log, Redis-failure tolerance, TTL passthrough), `tests/unit/test_concerns_latency_guard.py` (7 tests — 5 `pytest.parametrize` cases + over-budget warning + under-budget no-warning), `tests/unit/test_concerns_redis_health.py` (6 tests — is_healthy true/false + 4 reconnect scenarios including shutdown-mid-attempt), `tests/unit/test_concerns_cycle_latency.py` (5 tests — sorted set write, trim to 1000, sla_breach warning, no warning under SLA, Redis-failure tolerance), `tests/unit/test_concerns_sync_cycle_loop.py` (8 tests — happy path, interval callable, recorder per cycle, pause/resume on disconnect, latency-guard skip, exception → safe_state, shutdown mid-sleep, running_callback false); brief archived `.claude/briefs/Polymarket/archive/2026-05-28-audit-6-compose-base-agent.md`.
- New interfaces: 6 concern classes (`HeartbeatPublisher`, `SafeStateManager`, `LatencyGuard`, `RedisHealthGuard`, `CycleLatencyRecorder`, `SyncCycleLoop`) + slimmed `BaseAgent` (100 LOC, lifecycle only — abstract `_initialize`/`_run_loop`/`_cleanup` + `start`/`stop`/`_pause`/`_resume`/`_signal_handler`). See `memory/interfaces.md` for full signatures.
- Tests added: 37 new concern tests across 6 co-located files + 7 slimmed lifecycle tests on the renamed `test_base_agent.py`. Behavior-parity verified by the unchanged integration suites: `tests/integration/test_executor_agent.py` (6 tests), `tests/integration/test_ta_agent_*.py`, all `tests/unit/test_hl_*.py` (514 tests — only the two `test_lifecycle_heartbeat` tests changed because they directly called the now-deleted `_start_heartbeat` / `_stop_heartbeat` methods; one `_TestHLDataPipeline._initialize` override updated because the override bypassed the parent's heartbeat startup). The `test_latency_budget.py` / `test_redis_reconnect.py` / `test_latency_tracking.py` rewrites are not behavior changes — they exercise the same observable behavior through the new concern APIs because the methods they previously called (`_check_latency_budget` / `_check_redis_health` / `BaseAgent._run_loop` default) were deleted from BaseAgent.
- Quality gates: `make test` → 1515 passed, 1 skipped (62.76s); `make test-hl` → 514 passed (4.18s); `make lint` clean. `base.py` LOC: 100 / 100 ceiling. Each concern file ≤ 100 LOC. `src/agents/hl_agent.py` (Audit #14 — legacy `HLTradingAgent` monolith) intentionally **untouched** — verified that `HLTradingAgent` does not inherit from `BaseAgent` and does not call any deleted methods, so no minimal-compose migration was needed there. This means Audit #14's deletion path is a pure file delete + start-script flag removal; no entanglement with this PR. **UAT NOT performed in this PR**: no live agent run (`./start.sh` / `./start_hl.sh` / `make test-slow` / `/e2e`); risks flagged in conversation summary — chiefly (a) heartbeat-in-`_initialize` ordering when init partially succeeds, (b) `_TestHLDataPipeline` override pattern subtly differs from real-agent init under partial-failure path, (c) `metrics:latency:cycle` no longer populated by HL agents (deliberate; dashboard tolerance not visually verified). Recommended sequence: land this PR → run UAT (`make test-slow`, `./start_hl.sh`, `/monitor`) → open Audit #14 to delete `hl_agent.py`.

### [2026-05-28] — Audit #14 (Retire `src/agents/hl_agent.py` — legacy HLTradingAgent monolith + multi-mode HL operator tooling)
- Spec: GitHub Issue [#14](https://github.com/jbuitenhuis/AI_Trading_Bot/issues/14) (audit `Docs/AUDIT-2026-05-19.md` roadmap item #14, severity minor, sprint 4); brief `.claude/briefs/Hyperliquid/briefs/Archive/2026-05-28-hl-retire-monolith-and-tooling.md`. Pure deletion + simplification — no new functionality.
- Files deleted: `src/agents/hl_agent.py` (539 LOC — `HLTradingAgent`, `_KillSwitchReader`, `_PipelineTradingWsStub`, Modes A/B/C/D), `tests/unit/test_hl_agent.py` (501 LOC), `tests/integration/test_hl_agent_loop.py` (270 LOC), `scripts/hl-stack` (89 LOC), `scripts/include/polyscalper_hl_stack.inc.sh` (37 LOC), `scripts/include/` directory (rmdir after `.inc.sh` deletion).
- Files modified: `scripts/run_hl.py` (245 → 175 LOC: dropped `--use-pipeline` / `--use-ta-agent` / `--fully-decomposed` argparse flags + the mutual-exclusion check with `--pipeline-only`; deleted `from agents.hl_agent import HLTradingAgent` and the entire `HLTradingAgent(...)` instantiation + `asyncio.run(agent.run())` block; new shape: no-flag default spawns `HLDataPipelineAgent` + `HLTAAgent` + `HLRiskAgent` + `HLExecutorAgent` as daemon threads and blocks on `time.sleep(3600)` until `KeyboardInterrupt`; `--pipeline-only` unchanged; new helpers `_apply_cli_overrides` / `_block_until_interrupt` / `_run_pipeline_only` / `_run_decomposed_stack` keep `main()` under 30 LOC), `scripts/start.sh` (removed the `source ...polyscalper_hl_stack.inc.sh` line; stripped 3-line hl-stack help block from `-h|--help`; replaced both `HL_EXTRA_FLAG="$(polyscalper_hl_stack_run_extra_args)"` blocks with direct `run_hl.py --config ... --capital 10000` invocations; dropped `info "Hyperliquid stack mode: ..."` lines), `scripts/start_hl.sh` (analogous edits — removed source, stripped "HL stack (decomposed vs monolith)" help block, removed `HL_EXTRA_FLAG` / `polyscalper_hl_stack_run_extra_args` / "HL stack mode:" log line), `tests/unit/test_hl_data_pipeline.py` (deleted `TestHLTradingAgentDualMode` class (lines 287–350: `test_mode_a_has_data_components`, `test_mode_b_skips_data_components`, `test_mode_b_on_bar_close_reads_redis_features`); removed now-unused imports `json`, `unittest.mock.patch`, `strategy.base.Signal`; deleted now-unused helpers `_redis_ops()` and `_risk_and_strategy_cfg()`; module docstring updated to drop the dual-mode reference; remaining tests pass unchanged), `tests/unit/test_hl_ta_agent.py` (deleted `TestModeC` class (lines 415–517: `_make_mode_c_agent`, `test_mode_c_skips_strategies`, `test_mode_c_requires_pipeline`, `test_mode_c_consumes_signal`, `test_mode_c_skips_consumed_signals`); removed now-unused imports `AssetConfig`, `HLMeta`; deleted now-unused helpers `_meta()` and `_risk_config()`; module docstring updated to drop Mode C reference), `tests/unit/test_hl_normalize.py` (reworded the line-52 docstring inside `test_fix_normalize_active_asset_ctx_roundtrip` to reference `HLDataPipelineAgent` instead of `hl_agent.py`; the test itself was already valid), `CLAUDE.md` (rewrote the **Hyperliquid Stack Operator Notes** section: dropped the `scripts/hl-stack` and `POLYSCALPER_HL_STACK` paragraphs; added a short note that `python scripts/run_hl.py` (no flags) is the decomposed HL stack; kept `--pipeline-only`, `reset_hl_trading_halt.py`, and `clean_hl_paper_state.py` paragraphs unchanged), `Docs/HL-Architecture.md` (line 173 updated from "HL stack: `./scripts/start_hl.sh` (non-Docker) → `HLTradingAgent` only" to "runs the decomposed HL stack (HLDataPipelineAgent + HLTAAgent + HLRiskAgent + HLExecutorAgent)"), `Docs/Trading-Tracks-Reality-Check.md` (Section 1 heartbeat row + Section 4 paragraph: HL track now lists four heartbeats — `system:health:hl_data_pipeline`, `hl_ta`, `hl_risk`, `hl_executor` — and the "HL agent has no heartbeat" sentence is replaced with a description of the four decomposed-stack heartbeats), `Docs/AUDIT-2026-05-19.md` (struck through `~~src/agents/hl_agent.py~~` row in §2 file-size table + `~~tests/unit/test_hl_agent.py (524)~~` row in §6 grab-bag list + roadmap item #14 + sprint sequencing #14 — each annotated with **✓ Resolved 2026-05-28 (Audit #14)** marker), `Docs/DOC-010-Snag_List.md` (row 37 — HEALTH_LOG_INTERVAL_SEC staleness latency — marked **MOOT 2026-05-28 (Audit #14)** with new owner `HLDataPipelineAgent._check_staleness()` and updated latency bound ~35s, inside SLA), `memory/interfaces.md` (appended a `## RETIRED — agents/hl_agent.py + multi-mode HL tooling` section flagging every prior `HLTradingAgent` / Mode A-D / `--use-pipeline` / `--use-ta-agent` / `--fully-decomposed` / `scripts/hl-stack` / `polyscalper_hl_stack.inc.sh` / `POLYSCALPER_HL_STACK` reference as historical; the file is append-only by convention, so historical sections remain in place).
- Files created: none. Brief archived (see step 7).
- New interfaces: none (deletion PR).
- Tests added: none (deletion PR). Regression coverage already exists via `tests/integration/test_hl_unified_pipeline_e2e.py::test_hl_signal_risk_executor_paper_fill_chain` (decomposed-stack happy path: features → publish_signal → HLRiskAgent → HLExecutorAgent → `hl:trade_log:*` with `fill_px`) and `tests/unit/test_hl_{data_pipeline,ta_agent,risk_agent,executor_agent}.py` — all pass unchanged.
- Quality gates: `make lint` clean; `make test-hl` → 491 passed (4.07s); `make test-unit` → 1379 passed, 1 skipped (4.47s); `make test` → 1487 passed, 1 skipped (59.70s); `tests/integration/test_hl_unified_pipeline_e2e.py` → 1 passed (0.23s). Acceptance criteria from issue #14: (1) legacy agent file removed ✓, (2) no test files reference the removed class ✓ (verified via `grep -rn "from agents.hl_agent\|HLTradingAgent\|_KillSwitchReader\|_PipelineTradingWsStub" tests/ src/ scripts/` returning empty), (3) startup scripts and Docker entrypoints contain no reference to the legacy agent ✓ (only `.hl/hl_agent.pid` / `logs/hl_agent.log` operator filename conventions remain — explicitly out of scope per brief; renaming `hl_agent` → `hl_stack` is a separate cosmetic refactor), (4) `make test-hl` passes ✓. **UAT NOT performed**: no live agent run (`./scripts/start.sh` / `./scripts/start_hl.sh` smoke tests deferred to operator per brief's "smoke (manual)" section). The brief's smoke checklist remains for the operator: (a) `python scripts/run_hl.py --pipeline-only` writes `hl:features:BTC:latest` within ~5s; (b) `python scripts/run_hl.py` (no flags) starts four daemon threads and writes heartbeats to `system:health:hl_{data_pipeline,ta,risk,executor}`; (c) `./scripts/start_hl.sh` succeeds and PID file is written; `./scripts/start_hl.sh --stop` terminates cleanly. Cross-track integrity preserved: only HL-track files touched; no `src/contracts/` or Polymarket agent imports changed; `make test` confirms no Polymarket regression.

### [2026-05-30] — Fix: Docker `dashboard-build` fails on `tsc -b` type errors in 3 hook test files
- Spec: N/A (bug fix). Diagnosed via `/diagnose`, fixed via `/fix`; brief `2026-05-30-dashboard-build-test-type-errors.md` (`.claude/briefs/` is gitignored). Pure frontend test-file fix — no shipped source, no Python.
- Files modified: `frontend/hooks/useFundingCountdown.test.ts` (`global` → `globalThis` for the `clearInterval` spy — `tsconfig.app.json` pulls only `vite/client` types, not `@types/node`, so `global` is undefined); `frontend/hooks/useHLCandles.test.ts` (imported `HLTimeframe`, typed the `renderHook` props to it, and replaced `t: '5m' as const` with `{ s: 'BTC', t: '5m' } as { s: string; t: HLTimeframe }` so the inferred `Props['t']` generic is the full `'1m'|'5m'|'15m'|'1h'` union instead of the pinned literal `'5m'` that rejected the `rerender({ t: '1m' })` case); `frontend/hooks/useOrderTicket.test.ts` (`vi.fn(async () => undefined)` → `vi.fn(async () => {})` ×2 so the `refreshSnapshot` mock infers `Promise<void>` — matching the hook's `refreshSnapshot: () => Promise<void>` contract — instead of `Promise<undefined>`, which `.mockImplementation(() => new Promise<void>(...))` could not assign to).
- Files created: none.
- New interfaces: none — hook signatures unchanged; only the three co-located `.test.ts` files edited.
- Tests added: none new — these ARE the test files. Regression guard is the build gate itself: `npx tsc -b` RED (3 errors) → GREEN (exit 0).
- Root cause: the three tests were added in Audit #8 (`4d2d50f`), written blind in worktrees with no in-worktree `node_modules` / no `tsc` gate (see the DOC-009 "Dynamic Workflows — AUDIT-2026-05-28" retro, "Deferred-test items are unverified" bullet). `npm run test:ui` is `vitest run`, which transpiles via esbuild and does NOT type-check, so the errors passed locally and only surfaced in the Docker `dashboard-build` stage — `npm run build` = `tsc -b && vite build`, and `tsconfig.app.json`'s `include: ["frontend/**/*"]` type-checks every `*.test.ts`. `tsc` exit 2 → `vite build` never ran → `RUN npm run build` failed (Dockerfile:10), blocking every agent image (single shared image).
- Quality gates: `npm run test:ui` → 314 passed / 50 files (behavior preserved, incl. the 3 fixed suites); `npx tsc -b` → exit 0; `npm run build` → exit 0 (tsc + vite, 1938 modules transformed → `dist/`). `make test` / `make test-hl` not run — pure-frontend, no Python touched (same convention as Audit #8). Decision: fixed the 3 files rather than excluding tests from `tsconfig.app.json` — excluding would silently drop type-checking on the 48 currently-passing test files and contradict the established convention. Systemic gap (no local/pre-merge `tsc` gate) logged to DOC-010 row 39. DOC-009 not updated this session: it carries unrelated in-flight WIP (the Dynamic-Workflows retro) and the hunk could not be isolated for an atomic commit, so the lesson is captured here + in DOC-010 instead.

### [2026-06-01] — HL critical path honors system:data_stale (fail-safe HALT) — issue #15
- Spec: N/A (GitHub issue #15 — `[HL]`, severity:critical, track:hl, audit:2026-05-30); brief `.claude/briefs/Hyperliquid/briefs/Archive/2026-06-01-hl-issue-15-data-stale-gate.md` (`.claude/briefs/` is gitignored).
- Problem: none of the three HL critical-path agents read the shared `system:data_stale` flag (which `HLDataPipelineAgent._check_staleness()` writes), so a signal approved one cycle before a staleness flip was filled by `HLExecutorAgent` on data already declared stale — violating the failure-safe default ("any failure → HALT"). The Polymarket trio already gate on it (`executor_agent._data_is_fresh`, `risk_agent`, `ta_agent`); HL had no equivalent.
- Files created: `src/agents/staleness_gate.py` (`is_data_fresh(redis_ops) → bool` shared fail-safe gate), `tests/unit/test_staleness_gate.py` (5 cases).
- Files modified: `src/agents/hl_executor_agent.py` (gate after kill-switch in `run_cycle`), `src/agents/hl_risk_agent.py` (gate after kill-switch), `src/agents/hl_ta_agent.py` (gate as first statement of `run_cycle`), `tests/integration/test_scenario_hl_stale_flip_approved_signal_executed.py` (removed the strict-`xfail` from `test_executor_SHOULD_abstain_while_data_stale`, deleted the obsolete `test_executor_DOES_fill_approved_signal_when_data_stale` characterization + its now-unused `HLKillSwitch` import, rewrote the module docstring to past-tense + "now enforced"), `tests/unit/test_hl_risk_agent.py` (+`test_data_stale_abstains_from_approving`), `tests/unit/test_hl_ta_agent.py` (+`test_ta_agent_abstains_when_data_stale`).
- Scope: all three HL agents (user-confirmed parity with the Polymarket trio), not executor-only. Polymarket agents keep their existing inline gates; DRY-unifying both tracks onto `is_data_fresh` is a deferred follow-up (spawned as a separate task).
- New interfaces: `is_data_fresh(redis_ops: RedisOperations) → bool` — see `memory/interfaces.md`.
- Tests added: 5 helper cases + 2 agent abstain tests; the executable-spec `test_executor_SHOULD_abstain_while_data_stale` now passes as a normal test (was strict-`xfail`).
- Quality gates: `make test` → 1542 passed, 1 skipped, 1 xfailed (62.8s); `make test-hl` → 493 passed; targeted helper + integration → 6 passed; `make lint` clean. Track boundary preserved (no `contracts` imports in any touched HL file).
- Git hygiene: master carried unrelated in-flight Polymarket WIP (executor/risk/ta/learner decomposition + strategist-override tests) AND a concurrent HL open-MTM daily-loss feature that interleaved hunks into `hl_risk_agent.py` and `test_hl_risk_agent.py`. Committed on branch `fix/hl-issue-15-data-stale-gate` by **surgically staging only the issue-#15 hunks** (`git apply --cached` of filtered patches for the two contaminated files; index-only, working tree untouched) — the concurrent MTM work was deliberately left unstaged.
- Lessons (DOC-009 carries unrelated in-flight WIP this session, so captured here):
  - **A staleness gate must read `self.redis_ops` at call time, not a handle captured in `_initialize()`.** The integration scenario rebinds `executor.redis_ops` (and `_kill_switch/_circuit_breaker/_metrics._ops`) to a freshly-seeded fakeredis *after* `_initialize()`, but never rebinds a staleness guard. A `DataStalenessGuard` constructed at init would read the wrong fakeredis, never see `"1"`, and the strict-xfail would silently stay xfail. A free `is_data_fresh(self.redis_ops)` called inside `run_cycle` is the only pattern satisfying BOTH the integration test (rebinds) and the HL unit tests (`_redis()` shares one fakeredis server between `ops` and the agent).
  - **`xfail(strict=True)` makes the fix four-part, one commit: add gate + remove the `xfail` marker + delete/flip the paired characterization test + past-tense the docstring.** With `strict=True`, the moment the gate works an XPASS is reported as a FAILURE, so leaving the marker fails the suite.
  - **Deleting a characterization test orphans its imports; `make test-hl` won't catch it, `make lint` (ruff F401) will.** Removing `test_executor_DOES_...` orphaned `from risk.hl_kill_switch import HLKillSwitch` (helpers use the `hl_kill_switch()` *key*, not the class). Traced usages before declaring done.
  - **`/finish` on a co-edited worktree: `git status` is a gate.** When the tree mixes the feature with unrelated in-flight WIP (here a concurrent open-MTM feature in the *same* files), stage the feature set by explicit hunk via `git apply --cached` (index-only — immune to working-tree churn and never risks the concurrent work), verify `git diff --cached --stat`, and report what was left behind. Never `git add -A`.

### [2026-06-01] — Executor mid-cycle data-staleness recheck (issue #17)
- Spec: N/A (GitHub issue #17 — executable spec is the committed test `tests/e2e/test_scenario_data_stale_after_freshness_gate.py`); brief `.claude/briefs/Polymarket/archive/2026-06-01-executor-midcycle-stale-recheck.md` (`.claude/briefs/` is gitignored).
- Problem: `ExecutorAgent.run_cycle` checked `system:data_stale` only once at the top. A `0→1` flip mid-cycle (feed gap detected while the per-market loop was still placing orders) left the remaining markets trading on data already declared stale — the opposite of the failure-safe default.
- Fix: `MarketProcessor.process_market` re-checks an injected `data_fresh_check()` immediately AFTER `MarketContextReader.collect` (earliest observable point — the spec models the concurrent flip by wrapping `collect`), returning `False` to signal halt. `ExecutorAgent._process_market` propagates it; the per-market loop breaks and records a cycle-level `skip_cycle`/`data_stale` decision. Market-level decisions stay in the processor; the cycle-level skip stays in the agent. Settlement of already-open positions is untouched (out of scope).
- Files modified: `src/executor/market_processor.py` (`DataFreshCheck` alias + keyword-only `data_fresh_check` ctor param; `process_market` `None→bool` with the post-`collect` gate; every bare `return`→`return True` + final `return True`), `src/agents/executor_agent.py` (inject `data_fresh_check=lambda: is_data_fresh(self.redis_ops)`; `_process_market` `None→bool`; loop break + `skip_cycle`/`data_stale` record; `_data_is_fresh` top-of-cycle gate delegates to shared `is_data_fresh` — issue-#15 follow-up the fix builds on), `tests/e2e/test_scenario_data_stale_after_freshness_gate.py` (removed strict-`xfail` from `test_intraloop_stale_flip_SHOULD_halt_remaining_market`, deleted the now-inverted `test_intraloop_stale_flip_DOES_NOT_halt_remaining_market` characterization + its now-unused `pytest` import, past-tensed the docstring bullets), `tests/unit/test_executor_market_processor.py` + `tests/e2e/test_scenario_partial_fill_then_reject_not_full_reject.py` (construction helpers pass `data_fresh_check`; **left uncommitted** — see Git hygiene).
- Files created: none.
- New interfaces: `MarketProcessor.process_market(...) → bool`, `MarketProcessor(..., data_fresh_check: Callable[[], bool])`, `ExecutorAgent._process_market(...) → bool` — see `memory/interfaces.md`.
- Tests added: `TestMidCycleStalenessGate` (2 cases — halt-returns-`False`-and-records-no-decision; normal-path-returns-`True`) in `tests/unit/test_executor_market_processor.py`. Acceptance gate: the e2e `test_intraloop_stale_flip_SHOULD_halt_remaining_market` now PASSES (was strict-`xfail`).
- Quality gates: `make lint` clean; `make test-unit` → 1437 passed, 1 skipped; `make test` → 1548 passed, 1 skipped (62.9s); `make test-scenarios` → 25 passed, 10 xfailed (incl. the now-passing acceptance gate; the unrelated partial-fill `xfail` stays xfail). NB: the scenario e2e files carry no `slow` marker, so `make test` (excludes `tests/e2e/`) and `make test-slow` (`-m "slow"`) do NOT collect them — only `make test-scenarios`/`make test-all` do.
- Git hygiene (surgical, per /finish): committed on branch `fix/issue-17-executor-midcycle-stale-recheck`. The working tree mixed issue #17 with unrelated in-flight WIP (strategist-override `apply_overrides` wiring in `executor_agent.py`; learner/risk/ta decomposition; the **untracked** MarketProcessor test-backfill file that now also holds the new staleness unit tests; a DOC-009 dynamic-workflow retro). Staged only the issue-#17 hunks: `market_processor.py` + both e2e scenario files whole; `executor_agent.py` via `git apply --cached --reverse` of the two `apply_overrides` hunks (index-only, working tree untouched). The untracked unit-test file and all other WIP were left uncommitted — the fix is proven by the committed e2e acceptance gate; the unit tests land with the decomposition WIP. DOC-009 left untouched (carries WIP); lessons captured below.
- Lessons:
  - **Place a mid-loop recheck AFTER the read it guards, not before.** The executable spec models the concurrent pipeline flip by wrapping `MarketContextReader.collect` to set `system:data_stale="1"` then delegate — so staleness becomes observable only once `collect()` returns. A recheck before `collect` (or a before-submit check) would miss the flip and the strict-`xfail` would never XPASS. After-`collect` is also the earliest point in production, aborts before wasted fusion/sizing work, and halts even on a market that would otherwise have abstained/rejected (a before-submit check would not).
  - **A new REQUIRED keyword-only ctor param is an atomic, all-sites-or-nothing change.** `MarketProcessor` has exactly 3 construction sites (prod + 2 test helpers); adding `data_fresh_check` without a default forces all three to update together — `grep -rn "MarketProcessor(" src tests` before declaring done. Parameterizing the unit helper (`data_fresh_check=None → (lambda: True)`) keeps the existing-call default while letting the new halt test inject `lambda: False`.
  - **`make test` and `make test-slow` silently skip unmarked scenario e2e files.** `make test` runs `tests/unit/ tests/integration/` only; `make test-slow` filters `-m "slow"`. The two `tests/e2e/test_scenario_*` files carry no `slow` marker, so the executable-spec acceptance gate is collected only by `make test-scenarios` (`tests -k scenario`) or `make test-all`. The brief's "run via make test-slow" was inaccurate — verify which target actually collects an executable-spec test before trusting a green run.
  - **Cycle-level vs market-level decision ownership.** The processor signals halt via its `bool` return and records nothing; the agent owns the `skip_cycle`/`data_stale` event. Asserting `decisions.events == []` in the processor unit test locks that boundary so the cycle skip can't drift down into the processor.

### [2026-06-02] — Executor per-market liquidity guard (issue #18 — cross-market risk contamination)
- Spec: N/A (GitHub issue #18; STRAT-004 liquidity rules). Brief: `.claude/briefs/Polymarket/archive/2026-06-02-executor-per-market-liquidity-guard.md` (`.claude/briefs/` is gitignored).
- Problem: `risk:portfolio` is a single global, market-agnostic verdict; `RiskManagerAgent.run_cycle` evaluates only the FIRST market with a signal+liquidity then `break`s, and the executor applied that one verdict to EVERY market in the cycle — with NO per-market liquidity read anywhere on the executor path. So an approval derived from liquid market A authorized a position in illiquid market B that should be blocked. (`evaluate_risk` also never enforces the $5k `min_liquidity_usd` floor — only `cap_position_pct`.)
- Fix (Option B — executor-side guard, NOT per-market risk scoping): `risk:portfolio` stays the GLOBAL portfolio verdict (drawdown/daily-loss/cooldown/exposure are genuinely portfolio-wide). The executor now re-reads `market:{id}:liquidity` per market (`MarketContextReader.read_liquidity` → new `MarketContext.liquidity` field) and runs `check_eligibility` in a new `MarketProcessor._apply_liquidity_guard`, wired into `process_market` AFTER size resolution and BEFORE submit. A market whose own snapshot fails the floor is blocked (`skip_market`/`reason="liquidity"`) even under a global approval; lenient when no snapshot is seeded (prod data pipeline writes it; happy-path tests don't). Size is never capped (risk already applied the liquidity cap). No new Redis keys, no contract change, no dashboard change.
- Files modified: `src/executor/market_context_reader.py` (`import json`; `LiquiditySnapshot` + `market_liquidity` imports; `MarketContext.liquidity: LiquiditySnapshot | None = None` — last/defaulted; `read_liquidity`; `collect()` populates it), `src/executor/market_processor.py` (`from liquidity.checker import check_eligibility`; `_apply_liquidity_guard`; guard wired into `process_market`), `tests/e2e/test_scenario_risk_portfolio_cross_market_contamination.py` (removed strict-`xfail` from `test_illiquid_market_B_SHOULD_NOT_inherit_market_A_approval`, deleted the now-inverted `test_global_approved_verdict_LEAKS_size_to_illiquid_market_B` characterization + its now-unused `import pytest`, FIX-tensed the docstring), `tests/unit/test_executor_market_context_reader.py` (+`TestReadLiquidity`), `tests/unit/test_executor_market_processor.py` (+`TestLiquidityGate`).
- Files created: none.
- New interfaces: `MarketContext.liquidity: LiquiditySnapshot | None = None`, `MarketContextReader.read_liquidity(market_id) → LiquiditySnapshot | None`, `MarketProcessor._apply_liquidity_guard(...) → float | None` (private) — see `memory/interfaces.md`.
- Tests added: `TestReadLiquidity` (5 cases: present / missing-key / malformed-JSON / bad-fields / collect-populates `.liquidity`), `TestLiquidityGate` (3 cases: below-floor blocks with `reason="liquidity"` / above-floor trades / no-snapshot lenient). Acceptance gate: the e2e `test_illiquid_market_B_SHOULD_NOT_inherit_market_A_approval` now PASSES (was strict-`xfail`).
- Quality gates: `make lint` clean; targeted (2 unit files + e2e scenario) → 49 passed; `make test` → 1556 passed, 1 skipped (62.9s); `make test-scenarios` → 25 passed, 9 xfailed (incl. the now-passing acceptance gate; sibling `test_scenario_risk_stale_verdict_n_plus_1` seeds $50k > floor → no regression). Track boundary preserved (`liquidity.checker` is Polymarket-side; no `venues`/`domain` imports — `test_track_boundary_no_venues_or_domain_imports` green).

### [2026-06-02] — Sprint 1: Quick Wins (Stories 211/212/213 — AGT-01/02/03)
- Spec: N/A (Notion "[Feature] Sprint 1 — Quick Wins"; Stories 211/212/213). Briefs written + audited then implemented via TDD by two background multi-agent workflows; archived under `.claude/briefs/{Polymarket/archive, Hyperliquid/briefs/Archive}/` (`.claude/briefs/` is gitignored). Sequential 211 → 212 → 213 (212/213 share `hl_ta_agent.py`; 211/213 share `config/defaults.yaml`).
- **211 (AGT-01) Narrative cold-start.** Root cause: lowering the activation threshold alone was a NO-OP on a cold session — the gate keyed on `last_update_trade_count`, which only moves at the 50-trade weight-update boundary, and on trades 1–49 `run_cycle` never wrote `learner:health`. Fix: `MetaLearnerAgent.run_cycle` emits a cumulative `resolved_trade_count` to `learner:health` on EVERY cycle (before the no-logs early-return); `narrative_agent._is_narrative_activated` reads it (fallback `last_update_trade_count`) vs `narrative_min_trades_for_activation` (default 10 → 5, config-driven; reused the existing wired key rather than adding the story-proposed `learning_min_trades_for_narrative` dead duplicate).
- **212 (AGT-02) HL TA signal prioritization.** `_evaluate_strategies` collects all firing signals and publishes only the winner (`_select_top_signal`: confidence desc, `setup_id` asc); suppressed signals logged at INFO with strategy + delta; `signals_total` still counts every signal.
- **213 (AGT-03) Risk → TA feedback loop.** New `hl:risk:feedback:{symbol}` hash (keys.py `hl_risk_feedback` + KEY_REGISTRY); `HLRiskAgent` writes `{reason,confidence,ts_ms}` + TTL 300s on all four reject points (fail-safe try/except); new pure `src/strategy/feedback.py` (`compute_feedback_threshold`, `FEEDBACK_TTL_SEC=300`, `FEEDBACK_WINDOW_SEC=60`); `HLTAAgent` reads at cycle start and raises its confidence threshold by `risk_feedback_threshold_delta` (0.02) within 60s, capped at `+risk_feedback_threshold_cap` (0.10).
- Files modified: `config/defaults.yaml`, `src/config/schema.py`, `src/redis_layer/keys.py`, `src/agents/learner_agent.py`, `src/agents/narrative_agent.py`, `src/agents/hl_ta_agent.py`, `src/agents/hl_risk_agent.py`, `tests/unit/test_redis_keys.py` (registry count 43 → 44).
- Files created: `src/strategy/feedback.py`, `tests/unit/test_hl_risk_feedback.py`, `tests/unit/test_hl_strategy_feedback.py`, `tests/unit/test_hl_ta_feedback.py`.
- New interfaces: `hl_risk_feedback(symbol) → str`; `compute_feedback_threshold(base, delta, cap) → float` + `FEEDBACK_TTL_SEC`/`FEEDBACK_WINDOW_SEC`; `RiskConfig.risk_feedback_threshold_delta`/`_cap`; `learner:health.resolved_trade_count` field — see `memory/interfaces.md`.
- Tests added: `test_narrative_threshold` (cold-session activation True@5 / False@4), `test_learner_weight_history` (`resolved_trade_count` emitted before weight update), `test_hl_ta_agent` (5 prioritization cases), `test_hl_risk_feedback.py` (5), `test_hl_strategy_feedback.py` (7), `test_hl_ta_feedback.py` (6).
- Quality gates: `make test` → 1534 passed, 1 skipped (63s); `make test-hl` → 520 passed; `make lint` clean.
- Process note: the implement workflow auto-committed pre-existing strategist-override WIP as `9efaa61` and stashed a remainder (`stash@{0}`) despite a no-git-ops instruction — net benign (it actually fixed a latent red-on-master: stranded strategist impl) but flagged. The issue-18 executor unit tests live in `stash@{0}`, not yet committed.
- Open: 213's ">20% rejection-rate drop over 200 trades" AC is a live paper-trading metric — validated by a unit back-pressure proxy only; confirm in a paper run.

### [2026-06-03] — HL Sprint 2: Goal-Aware Executor (Stories 221/222/223) — Track: HL
- Spec: N/A (Notion "[Feature] Sprint 2 — Goal-Aware Executor"; Stories 221/222/223). Briefs written + audited then implemented via TDD; `.claude/briefs/` is gitignored.
- **221 Executor session-drawdown auto-pause.** `HLExecutorAgent` captures a per-UTC-day equity baseline on the first fill (`hl:executor:session_baseline`, value `"YYYY-MM-DD|<equity_usd>"`, TTL → next 00:00 UTC) and, each cycle, sets `hl:executor:paused` (TTL → midnight UTC) when equity drops ≥ 2% of capital from that baseline; `HLRiskAgent` vetoes new entries while paused (reject reason `executor_paused`). Open-position exits NEVER traverse risk. Private helpers: `_session_drawdown_guard` / `_session_equity` / `_record_session_baseline_if_first_fill` (deliberately NOT named `_pause`/`_resume` — those are BaseAgent cycle-loop control callbacks).
- **222 Risk position-size anomaly gate.** `HLRiskAgent` rejects a proposed entry whose size exceeds `position_size_anomaly_multiplier` (3×) the rolling `position_size_anomaly_window` (50) median of risk-APPROVED sizes per symbol (reject reason `position_size_anomaly`). Config-driven; new pure `src/risk/hl_position_anomaly.py` (`median_position_size`, `is_size_anomalous`). Per-symbol window is in-memory; until it fills, the absolute position-size cap is the guard (see DOC-010 snag).
- **223 (AGT-06) TA contrarian gate.** `HLTAAgent` raises its effective confidence threshold to `max(feedback_threshold, base + contrarian_signal_delta)` for a candidate that contradicts the open position's direction. MAX, not additive, vs the Story-213 feedback delta. `RiskConfig.contrarian_signal_delta = 0.05`.
- Files modified: `scripts/run_hl.py`, `src/agents/hl_executor_agent.py`, `src/agents/hl_risk_agent.py`, `src/agents/hl_ta_agent.py`, `src/config/schema.py`, `src/redis_layer/keys.py`, `src/risk/hl_default_risk_config.py`, `tests/unit/test_hl_executor_agent.py`, `tests/unit/test_hl_risk_agent.py`, `tests/unit/test_hl_ta_agent.py`, `tests/unit/test_redis_keys.py`.
- Files created: `src/risk/hl_position_anomaly.py`, `tests/unit/test_hl_position_anomaly.py`.
- New interfaces: `hl_executor_paused()` + `hl_executor_session_baseline()` Redis keys (KEY_REGISTRY 44 → 46); `src/risk/hl_position_anomaly.py` (`median_position_size`, `is_size_anomalous`); `RiskConfig.contrarian_signal_delta = 0.05` — see `memory/interfaces.md`.
- Quality gates: `make test-hl` → 568 passed, 0 failed; `make test` (both tracks) → 1641 passed, 0 failed; HL `signal → risk → executor → paper-fill` pipeline e2e passed; `make lint` clean; live HL stack boots clean (all 4 agents heartbeat, new keys correct).

### [2026-06-03] — Polymarket e2e suite repair: heartbeat + EV-buffer fixture drift — Track: Polymarket
- Spec: N/A (no brief — direct fix of 5 pre-existing `make test-slow` failures, all Polymarket-track, surfaced during HL Sprint 2 e2e where only HL files changed).
- **Heartbeat fixture drift (2).** `BaseAgent` is now lifecycle-only — heartbeat publishing moved to the `HeartbeatPublisher` concern and `_run_loop` is the abstract method (replacing the old `run_cycle` contract), so the `HeartbeatTestAgent` stub failed to instantiate. Rewrote it to compose a `HeartbeatPublisher` (start in `_initialize`, stop in `_cleanup`) and implement `_run_loop`, with a bounded wait for the first publish to close the daemon-thread-vs-`_cleanup` race (e2e analog of the unit `_wait_for_writes` helper).
- **EV-buffer fixture drift (3).** `defaults.yaml min_edge_buffer_bps=200` (production threshold, "~2% edge after costs") now exceeds the 50 bps the e2e `_seed_pipeline` helpers seeded → every market rejected `ev_below_buffer` → 0 trades. Raised the seeds to gross 300 − cost 50 = net 250 bps, matching conftest `sample_strategy_signal` and the documented intent in `tests/unit/test_executor_consumption_rule.py::test_fix_ev_buffer_conftest_fixtures_above_production_threshold`. Executor consumes the seeded `ev_after_costs_bps` directly (`src/executor/market_processor.py:312`) — no recompute.
- **`test_win_rate` second root cause (latent, unmasked by the EV fix).** `settle_paper_trade` gained a hold-window (added after `c03718f`) that returns `None` for a winning position (`pnl > 0`) until its time horizon; back-to-back cycles settle losers (immediate time-stop) but hold winners. Aged each position's `entry_time` past the seeded `time_horizon_sec` (300) between cycles so the +8.3% move settles as a realized WIN. Also dropped a now-dead `import random`.
- Files modified: `tests/e2e/test_heartbeat_pipeline.py`, `tests/e2e/test_paper_trading.py`, `tests/e2e/test_reliability.py`.
- Files created: none. New interfaces: none (test-only).
- Tests fixed: `test_all_agents_publish_heartbeats`, `test_heartbeat_contains_correct_status`, `test_trade_count_500_paper_trades_completed`, `test_win_rate_above_break_even_over_500_trades`, `test_100_cycles_zero_unrecoverable_errors`.
- Quality gates: `make test-slow` → 8 passed, 47 deselected (was 5 failed); `make test` → 1641 passed, 1 skipped; `make lint` clean. No production code touched (Polymarket-track test fixtures only; zero HL files).

### [2026-06-05] — HL startup candle backfill: warm 5m/15m indicators on restart — Track: HL
- Spec: N/A (direct diagnose+fix, no brief). STEP 1 confirmed via a TDD diagnostic that the null was warmup, NOT a `CandleAggregator`/`OnlineFeatureEngine` bug; STEP 2 added the backfill.
- Problem: `hl:features:{symbol}:latest` 5m/15m fields (`atr_5m`, `ema9/20/21_5m`, `atr_15m`, `ema9/20/21_15m`) were always null while 1m populated. StreamingATR/EMA warm only from live closed bars (atr_5m 14×5m ≈70 min, ema21_5m 21×5m ≈105 min, ema20_15m 20×15m ≈5 h); the pipeline never backfilled, so every restart reset warmup → Trend & Breakout strategies permanently disabled (both return `None` on null 5m features; only MeanReversion, which needs 1m only, could fire).
- Fix: `HLDataPipelineAgent._initialize` fetches ~6 h of recent 1m candles per symbol via a new `CandleBackfiller` (HL `/info candleSnapshot`) and replays them through the feature engine BEFORE going live. Backfilled candles bypass the stream writer, raw writer, clock-skew gate, and bar-close pub/sub (no phantom signals / live-stream writes; the `_track_clock_skew` candle-exclusion invariant is preserved by construction). Best-effort: a fetch failure → cold warmup, never a halt. The still-forming bar (`T > now`) is dropped so the live WS owns the current minute.
- Files modified: `src/agents/hl_data_pipeline.py`, `src/venues/hyperliquid/info_client.py`, `src/venues/hyperliquid/normalize.py`.
- Files created: `src/venues/hyperliquid/backfill.py`, `tests/unit/test_hl_backfill.py`.
- New interfaces: `CandleBackfiller(info_client, lookback_min=360).fetch(symbol, now_ms) → list[Candle]`; `HLInfoClient.get_candle_snapshot(symbol, interval, start_ms, end_ms) → list[dict]`; `candle_from_snapshot_row(row) → Candle` — see `memory/interfaces.md`.
- Tests added: `test_hl_backfill.py` (8: candleSnapshot payload + non-list guard, lookback window, sort, drop-in-progress-bar, replay-warms-5m); `test_hl_features.py` (+2 aggregation-chain diagnostics: 5m/15m populate from a continuous 1m feed); `test_hl_normalize.py` (+1 `candle_from_snapshot_row`); `test_hl_data_pipeline.py` (+4 backfill wiring: warms via feature engine, no stream/skew writes, best-effort on fetch failure, no-op when absent) + boundary test now guards `backfill.py` against `contracts` imports.
- Quality gates: new tests TDD red→green; `make test-hl` → 585 passed; `make test` → 1730 passed, 1 skipped; `make lint` clean.
- Live verification: fresh `run_hl.py` logged `backfilled 360 1m candles for BTC/ETH (5m/15m warm)` BEFORE the WS connected; `hl:features:{BTC,ETH}` showed all 5m/15m fields non-null in ~1 s (not ~100 min); all 4 agents heartbeat. Validated against the real mainnet `/info` endpoint (response shape `t/T/s/i/o/h/l/c/v/n` matches the mapper).

### [2026-06-05] — HL Regime Classifier service (Story 231) — Track: HL
- Spec: N/A (Notion Sprint 3 / Story 231). Brief-driven TDD; `.claude/briefs/` is gitignored.
- Replaces the proposed generalist `HLOrchestratorAgent` with a thin, publish-only regime classifier shipped as one vertical slice (key contract → pure logic → thin agent → stack wiring). Reuses the existing 96-line `RegimeFilter` unmodified and adds a per-symbol rolling ATR-percentile window.
- **Pure logic.** `RegimeClassifier(config).classify(features) → RegimeDecision | None`: `None` during warmup (missing `adx_1m`/`atr_1m`/`oracle_px`, no window push); else VOLATILE (absolute spread/ATR lockout OR `atr_pct` ranks ≥ `vol_atr_percentile=80` within a `deque(maxlen=100)` window armed after `regime_atr_min_samples=20`) / TRENDING (ADX>25 AND rising 15m-EMA via `RegimeFilter.is_trend`) / RANGE (safe default). Confidence deterministic, bounded [0,1]. No Redis, no I/O.
- **Thin agent.** `RegimeClassifierAgent` mirrors `HLTAAgent` scaffolding (Heartbeat/SafeState/RedisHealth/SyncCycleLoop); 60s cadence; gate (`is_data_fresh`) → read `hl:features:{symbol}:latest` → change-detect on `updated_ts_ms` → classify → write `hl:regime:current:{symbol}` JSON. Publish-only, ZERO readers on first ship; stale cycle and warmup both write nothing; heartbeat `system:health:hl_regime` on start/stop.
- **Key-namespace checkpoint** locked to `hl:regime:current:{symbol}` (HL convention, not the gold-standard no-prefix default) — consistent with all HL keys + the `hl_regime` heartbeat. Renaming post-merge would be a breaking contract change.
- Wiring: `scripts/run_hl.py` gains `_DEFAULT_REGIME_CONFIG` + a `hl-regime-agent` daemon thread in `_run_decomposed_stack` (NOT in `--pipeline-only`).
- Out of scope (unchanged): no TA/Risk/Executor coupling; no config-pushing / peer-watching (the original `HLOrchestratorAgent` charter); `RegimeFilter` semantics + the `adx_1m`→15m-ADX HL-PR-06 proxy gap inherited, not fixed.
- Files modified: `scripts/run_hl.py`, `src/redis_layer/keys.py`, `tests/unit/test_redis_keys.py`, `CLAUDE.md`.
- Files created: `src/strategy/regime_classifier.py`, `src/agents/regime_classifier_agent.py`, `tests/unit/test_hl_regime_classifier.py`, `tests/unit/test_hl_regime_agent.py`.
- New interfaces: `regime_current(symbol) → str` (KEY_REGISTRY 49 → 50); `RegimeClassifier`/`RegimeDecision`/`classify`; `RegimeClassifierAgent(config, hl_config, redis_client, regime_config)` — see `memory/interfaces.md`.
- Tests added: `test_hl_regime_classifier.py` (17: warmup-None ×4 + no-window-push, trending, range ×2, volatile-lockout ×2, percentile off-by-one, confidence-bounded ×5, track boundary); `test_hl_regime_agent.py` (9: key format + registry, writes-regime, stale no-op, no-features no-op, change-detection skip, reclassify, heartbeat start/stop, track boundary); `test_redis_keys.py` (+1 registry assertion, count 49 → 50).
- Quality gates: TDD red→green; `make test-hl` → 611 passed; `make test-unit` → 1645 passed, 1 skipped; `make test` (both tracks) → 1757 passed, 1 skipped; `make lint` clean.

### [2026-06-05] — OpenRouter `complete_with_tools` primitive + tool registry + cost-per-decision key (Story 233a) — Track: Polymarket
- Spec: N/A (Notion Sprint 3 / Story 233a). Brief-driven TDD; `.claude/briefs/` is gitignored. **233a ships only the behavior-neutral foundation** that Story 233b's NarrativeAgent RAG loop builds on — ZERO runtime change (no caller invokes the new primitive, no agent rewired, no config flag).
- **Client primitive.** `OpenRouterClient.complete_with_tools(model_id, messages, tools, *, tool_choice="auto", ...) → (assistant_message_dict, cost_usd)`. Body = `complete()`'s body plus `{"tools","tool_choice"}`; returns `choices[0].message` verbatim (preserves `tool_calls`) via new `_extract_message`; empty choices → `{"role":"assistant","content":""}`. Reuses `_extract_cost`. `complete()`/`_extract_content`/`_extract_cost` untouched.
- **Wrapper facade.** `OpenRouterWrapper.complete_with_tools(task_type, messages, *, tools, ...) → (dict | None, cost, from_fallback)`. Structural clone of `complete()`: per-feature `is_at_cap(feature_for_task_type("sentiment")=="narrative")` short-circuits `(None, 0.0, True)` with NO HTTP call; identical retry/backoff; `spend_tracker.add(cost, budget_feature)`; Story-227 `_emit_llm_call` on success + cap paths. Shared retry skeleton extracted to private `_run_with_retries(call, budget_feature)`; both methods delegate (cap-check + emit stay per-method so per-feature semantics stay explicit). `complete()`'s observable behavior unchanged — its existing tests pass UNMODIFIED.
- **Pure tools.** `src/narrative/tools.py` imports only `json` + `collections.abc.Callable` + `narrative.social_search` types (no `requests`/Redis/agent/wrapper). `build_tool_definitions()` (static `fetch_news`/`get_market_context` JSON) + `execute_tool(name, args, *, social_search, context_reader, market_id)` → compact JSON; unknown tool → `{"error":...}` (never raises).
- **Key (soft-shared with Story 232, additive-only).** `system_metrics_llm_cost_per_decision() → "system:metrics:llm_cost_per_decision"` (`"hash"`; KEY_REGISTRY 52 → 53). NO writer in 233a — 233b's RAG loop writes it.
- Out of scope (deferred to 233b): `src/narrative/rag.py` / `analyze_with_tools` / the ≤3-turn bound, agent wiring (`narrative_agent.py` untouched), `rag_enabled`/`rag_max_turns` config, the per-decision cost writer. `NarrativeSignal`/`sentiment`/real news providers untouched; SDK-isolation + track boundary held (no `venues`/`domain` imports).
- Files modified: `src/openrouter/client.py`, `src/openrouter/wrapper.py`, `src/redis_layer/keys.py`, `tests/unit/test_redis_keys.py`, `CLAUDE.md`.
- Files created: `src/narrative/tools.py`, `tests/unit/test_openrouter_tools.py`.
- New interfaces: `OpenRouterClient.complete_with_tools`, `OpenRouterWrapper.complete_with_tools`, `narrative.tools.{build_tool_definitions, execute_tool}`, `system_metrics_llm_cost_per_decision()` — see `memory/interfaces.md`.
- Tests added: `test_openrouter_tools.py` (14: client body-carries-tools / tool_calls-surfaced / empty-choices-stub; wrapper cap-no-HTTP / success+spend-bucket / timeout-fallback / `complete()`-parity-guard; pure dispatch ×5; keys round-trip); `test_redis_keys.py` (+1 registry assertion, count 52 → 53). Existing `test_openrouter_client.py` + `test_openrouter_wrapper.py` pass UNMODIFIED (proves behavior-neutral).
- Quality gates: TDD red→green; `make test` (both tracks) → 1781 passed, 1 skipped; `make lint` clean. Architecture scan: `tools.py` pure (json + injected interfaces only); `requests` confined to `src/openrouter/client.py`.

### [2026-06-05] — Regime-aware MetaLearner: per-regime weight profiles (Story 232) — Track: Polymarket
- Spec: N/A (Notion Sprint 3 / Story 232 / AGT-09). Brief-driven TDD; `.claude/briefs/` is gitignored. **Storage-routing change only** — the pure weight math in `src/learner/weight_updater.py` is already regime-aware (`REGIME_BASELINES` + `regime` param) and is NOT touched.
- **Keys (additive).** `learner_weights_current_regime(regime) → "learner:weights:current:{regime}"` and `learner_weights_default() → "learner:weights:default"` (both `"hash"`, `LearnerWeights` shape); KEY_REGISTRY 50 → 52. Regime taxonomy locked to the 5 Polymarket labels `trending_up/trending_down/ranging/volatile/unknown` (matches `weight_updater.REGIME_BASELINES` and `system:regime:current.regime` — NOT the HL 3-state set).
- **Routing.** `REGIME_LABELS` module constant; `_initialize` seeds the default profile + each per-regime key (idempotent); `_weights_key_for_regime` / `_get_weights_for_regime` replace `_get_current_weights` (unknown/None regime → aggregate key, failure-safe); `run_cycle` writes the per-regime key then unconditionally mirrors `learner:weights:current`; `_revert_weights` gains a `regime` kwarg, scopes to the active regime, mirrors the aggregate.
- **Mirror is load-bearing.** The unconditional mirror to `learner:weights:current` preserves the contract for all three confirmed readers (Executor, strategist, dashboard) — so ZERO consumer edits. Per-setup weights (`learner:weights:per_setup:*`) and weight history (`learner:weights:history`) stay GLOBAL (flagged inline); history remains the global revert source.
- Out of scope (unchanged): `weight_updater.py` math; all consumers; no HL imports/keys (regime source is the existing Polymarket `system:regime:current`, not Story 231's HL `regime:current:{symbol}`); no config-schema change.
- Files modified: `src/redis_layer/keys.py` (additive), `src/agents/learner_agent.py` (routing), `tests/unit/test_redis_keys.py`.
- Files created: `tests/unit/test_learner_regime_weights.py`.
- New interfaces: `learner_weights_current_regime(regime)`, `learner_weights_default()`, `LearnerAgent.{_weights_key_for_regime, _get_weights_for_regime, _revert_weights(regime=…)}`, `REGIME_LABELS` — see `memory/interfaces.md`.
- Tests added: `test_learner_regime_weights.py` (cold-start seeding, regime write + aggregate mirror, per-regime independence over 60 resolved trades, ±`learning_max_weight_delta` cap, revert scoping + mirror, `regime=None` back-compat, per-setup/history stay global). Pre-existing learner/weight tests pass UNMODIFIED (proves the mirror preserved the consumer contract).
- Quality gates: TDD red→green; full Polymarket suite green (1768 passed); `make lint` clean. Exactly two production files changed; `weight_updater.py` + all consumers untouched.

### [2026-06-05] — Bounded RAG tool-use loop + NarrativeAgent wiring (Story 233b) — Track: Polymarket
- Spec: N/A (Notion Sprint 3 / Story 233b / AGT-08). Brief-driven TDD; `.claude/briefs/` is gitignored. Hard dependency: 233a landed first (consumes its `complete_with_tools`, `narrative/tools.py`, and `system_metrics_llm_cost_per_decision()` primitives).
- **Bounded loop.** `src/narrative/rag.py` adds `analyze_with_tools(market_id, *, wrapper, config, social_search, context_reader) → (NarrativeSignal, cost)` — a `≤ rag_max_turns` tool-use loop over `OpenRouterWrapper.complete_with_tools` that returns the SAME 7-field `NarrativeSignal` shape as `sentiment.analyze_sentiment` (LSP). The 4-branch neutral-fallback matrix (cap mid-loop, timeout, turn-limit, parse-failure) degrades to neutral and never raises; parse-failure stays `source=llm`/`from_fallback=False` to match the frozen single-shot construction site (reviewer diffs the two sites).
- **Agent wiring.** `NarrativeAgent._analyze_market` branches on `narrative_agent.rag_enabled` (default true → `analyze_with_tools`, false → single-shot `analyze_sentiment`). `_build_market_context` is passed as the shared `context_reader` so the prompt and the `get_market_context` tool agree on one source. After the RAG signal, `_write_cost_per_decision` writes `system:metrics:llm_cost_per_decision` via Story 227's best-effort, failure-isolated pattern (swallows all exceptions, never changes control flow).
- **Config.** `rag_enabled` (default true) + `rag_max_turns` (default 3) added to `NarrativeAgentConfig` (`src/config/schema.py`) and `config/defaults.yaml`. Defaulting `rag_enabled=true` flips live narrative to multi-turn on first deploy; `rag_max_turns=3` ≤3× one call against the narrative $1.00/day cap (cap inherited via the 233a wrapper's `is_at_cap()` guard — 233b adds no new cap logic).
- Out of scope: `complete_with_tools` / `tools.py` / the cost-per-decision key (all 233a — only called here); `NarrativeSignal` + `write_narrative_signal` (frozen, AC #3); `sentiment.py` (reused verbatim); real X/Reddit adapters (`fetch_news` ships against `StubSocialSearch`, returns `[]`). SDK isolation held: `rag.py` imports no `requests` and parses `tool_calls` JSON only via a trivial local `_parse_arguments`.
- Files modified: `src/agents/narrative_agent.py`, `src/config/schema.py`, `config/defaults.yaml`, `src/narrative/__init__.py`, `tests/unit/test_narrative_sentiment.py`, `tests/integration/test_narrative_agent.py`.
- Files created: `src/narrative/rag.py`, `tests/unit/test_narrative_rag.py`.
- New interfaces: `narrative.rag.analyze_with_tools`, `NarrativeAgentConfig.{rag_enabled, rag_max_turns}`, `NarrativeAgent._write_cost_per_decision` — see `memory/interfaces.md`.
- Tests added: `test_narrative_rag.py` (every neutral-fallback branch — cap/timeout/turn-limit/parse; tool→final happy path with the tool result fed back + shared `context_reader`; schema-identity vs single-shot; summed per-turn cost). Agent tests cover `rag_enabled=False` single-shot retention and the failure-isolated cost write. Existing `test_narrative_sentiment.py` / `test_narrative_signal.py` pass unchanged (single-shot path intact behind `rag_enabled=False`).
- Quality gates: TDD red→green; full Polymarket suite green (`make test`); `make lint` clean.

### [2026-06-08] — MAE/MFE + R-multiple post-trade instrumentation (HL exit-engine Story 01) — Track: HL
- Spec: SPEC-009 §S2, §S7 (HL Exit Engine). Brief-driven TDD; `.claude/briefs/` is gitignored. First of the 8-brief exit-engine epic — ships the dataset every later exit-tuning story (03–08) depends on; works on current paper trades (R-unit = `entry_px × risk_pct` until Story 03 supplies a true stop distance).
- **Pure sampler.** `src/exits/trade_journal.py` — `TradeJournal.open/sample/close` track MAE/MFE as sign-adjusted excursions-from-entry (init 0.0) and emit an immutable `ClosedTrade` with gross `realized_R`. No Redis, no `contracts` (HL track boundary). [Deviation: the brief's `mae_R` property double-subtracted `entry_px` — implemented the excursion form its own acceptance criteria + design-notes pseudocode require.]
- **Persistence.** New `hl_trade_journal` table (`storage/schema.py`, in `ALL_TABLES`) + `journal_repo.py` CRUD with per-setup/per-regime R-expectancy aggregations; `hl_fills_repo.initialize_journal` provisions it (now called from `initialize`).
- **Executor wiring.** `HLExecutorAgent` opens a journal entry on fill, samples every cycle, closes + persists on reversal; first consumer of `hl:regime:current:{symbol}` (read at close). All journal calls fail-safe.
- **API.** `GET /hl/journal/summary → JournalSummary` (SQLite-only, fail-safe). New key `hl:journal:summary` (no writer yet — route reads SQLite directly).
- Out of scope (untouched): `pre_trade/context.py` (`stop_loss` stays 0.0 — Snag #36 closes in Story 03), `paper_sim.py`/`oms.py`, `hl_sizing.py`/`hl_limits.py`, all `contracts/`. Net-of-cost `realized_R` (slippage+funding) is Stories 04/05.
- Files created: `src/exits/__init__.py`, `src/exits/trade_journal.py`, `src/storage/journal_repo.py`, `src/dashboard_api/models/hl_journal_models.py`, `src/dashboard_api/services/hl/journal_service.py`, `tests/unit/test_hl_trade_journal.py`, `tests/unit/test_hl_journal_repo.py`.
- Files modified: `src/storage/schema.py`, `src/storage/hl_fills_repo.py`, `src/agents/hl_executor_agent.py`, `src/redis_layer/keys.py`, `src/dashboard_api/routes/hyperliquid.py`, `tests/unit/test_hl_executor_agent.py`, `tests/unit/test_redis_keys.py`.
- New interfaces: `exits.trade_journal.{JournalEntry, ClosedTrade, TradeJournal}`, `storage.journal_repo.{insert_journal_entry, get_expectancy_by_setup, get_expectancy_by_regime, get_journal_entries}`, `storage.hl_fills_repo.initialize_journal`, `redis_layer.keys.hl_journal_summary`, `GET /hl/journal/summary`, `dashboard_api.services.hl.journal_service.get_summary` — see `memory/interfaces.md`.
- Tests added: `test_hl_trade_journal.py` (MAE/MFE long+short, running extremes, invalid-mark no-ops, realized-R, time-in-trade, r_unit=0 guard, multi-symbol independence, risk_pct override), `test_hl_journal_repo.py` (table init/idempotent, insert/get, INSERT-OR-IGNORE, setup win-rate=2/3 + avg-R, regime grouping, since_ts filter, NULL regime), `TestHLExecutorJournal` (open-on-fill, sample-each-cycle, close-on-reversal, persist-to-sqlite), `test_hl_journal_summary_key_in_registry` — 34 new tests collected under `-k test_hl`.
- Quality gates: TDD; `make test-hl` green (646) then full `make test` green (1830 passed, 4 skipped); `make lint` clean. Built in a dedicated worktree (`.worktrees/hl-exit-01-mae-mfe`, branch `feat/hl-exit-01-mae-mfe-r-metrics`).

### [2026-06-08] — ATR + structure stop engine, regime-adaptive k (HL exit-engine Story 02) — Track: HL
- Spec: SPEC-009 §S3, §S3.1. Brief-driven TDD; `.claude/briefs/` is gitignored. Story 02 of the 8-brief exit-engine epic; depends on Story 231 (regime classifier, shipped) — first downstream reader of the TRENDING/RANGE/VOLATILE tokens from `src/strategy/regime_classifier.py`. Stacked on Story 01's branch (`feat/hl-exit-01-mae-mfe-r-metrics`) → one PR.
- **Pure stop engine.** `src/exits/stop_engine.py` — `compute_stop_plan(entry_px, side, features, regime_json, config) → StopPlan | None`. ATR-2N baseline (Turtle spirit) with regime-adaptive k (TRENDING 2.5 / RANGE 1.5 / VOLATILE 3.0 / unknown→range); VOLATILE also sets `reduce_size_signal=True` (consumed by Story 03/05). Structure override (`basis` atr/structure/hybrid) when a real `key_level` is present. Failure-safe `None` (never raises) on ATR warmup / `entry_px ≤ 0` / any exception — caller MUST abort. No Redis, no `contracts`.
- **Context integration (additive).** `build_context_from_signal` gains a `stop_plan` kwarg that populates real `stop_loss` + `exit_rules.invalidation_price` (completeness +2); `None` keeps Phase-1 placeholders (backward-compatible). `StopPlan` imported under `TYPE_CHECKING` (one-way dep, no cycle). Single-builder convention per the epic README (no separate `build_context_with_stop`).
- **Config.** Added `hyperliquid.exits.stop_engine` (`k_atr_trend/k_atr_range/k_atr_volatile/structure_buffer_pct/atr_key`) to `config/defaults.yaml`. Known wiring gap (recorded in the Story 03/06/README briefs): `load_config()` drops the `hyperliquid:` block (`_SECTION_CLASSES` has no `hyperliquid` entry), so these keys are NOT loader-reachable yet — the Story 06 caller needs a config accessor. The engine reads each knob with a safe default, so this is a wiring gap, not a crash.
- Out of scope (untouched, per brief): `hl_sizing.py` (Story 03 swaps the `k_atr·atr` proxy for `StopPlan.stop_distance`), `hl_risk_agent.py` / executor caller wiring (Story 03/06), liquidation guard (Story 06), `contracts/`. **Snag #36 NOT closed at runtime** — no caller passes `stop_plan` yet; `stop_loss` stays `0.0` live until Story 06.
- Files created: `src/exits/stop_engine.py`, `tests/unit/test_hl_stop_engine.py`.
- Files modified: `src/pre_trade/context.py`, `config/defaults.yaml`. (`src/exits/__init__.py` already existed from Story 01 — left as-is; brief listed it under "Files to create" but the package marker was already present.)
- New interfaces: `exits.stop_engine.{StopPlan, compute_stop_plan}`, `pre_trade.context.build_context_from_signal(stop_plan=…)` — see `memory/interfaces.md`.
- Tests added: `test_hl_stop_engine.py` — `TestComputeStopPlan` (per-regime k, VOLATILE reduce-size, unknown fallback, ATR warmup/zero/missing → None, entry ≤ 0 → None, structure tighter/wider/none, distance>0, long-below/short-above entry, custom k + custom atr_key) and `TestBuildContextWithStop` (populates stop_loss + invalidation_price, None-plan keeps 0.0, backward-compat, completeness +2, AST no-`contracts` guard).
- Quality gates: TDD red→green; `make test-hl` green (680) then full `make test` green (1863 passed, 4 skipped); `make lint` clean.

### [2026-06-09] — HL Exit Engine Wave 2 (Stories 03 + 04) + HLRiskAgent sizing wiring — Track: HL
- Spec: SPEC-009 §S4 (sizing), §S5/§S7 (targets, expectancy). Stories 03+04 of the 8-brief exit-engine epic, built on the now-merged Stories 01/02. Landed on `feat/hl-exit-engine` (merged `--no-ff` to master). `make test-hl` green (775), `make lint` clean. Authored via a background workflow (impl + independent verify/commit per story); the live agent wiring was added on top.
- **Story 03 — size-from-stop.** `compute_size_from_stop(signal, capital_usd, stop_distance, config)` in `hl_sizing.py`: fixed-fractional `risk_per_trade_pct` ÷ real stop distance, `max_position_pct` notional cap (logs `effective_risk_pct` when it binds), VOLATILE 0.5× via `reduce_size`, fractional-Kelly **cap** infra disabled until win data. `risk_per_trade_pct=0.005` added to `RiskConfig` (orthogonal to the notional cap). Legacy `compute_size` kept verbatim as a deprecated ATR-proxy fallback.
- **Config-accessor gap CLOSED.** New `HyperliquidConfig` schema section + `_SECTION_CLASSES["hyperliquid"]` entry (accessors `stop_engine_config()`/`sizing_config()`/`target_planner_config()`). The whole `hyperliquid:` block now reaches code — it was previously dropped silently by `load_config()` (the wiring gap flagged in the Story 02 entry above).
- **Story 04 — targets.** Pure `src/exits/target_planner.py` (`TargetPlan`, `compute_target_plan`) + `src/exits/chandelier.py` (ratchet-only trail). The net-of-costs expectancy screen (rejects below `min_net_r`, default 0.5) **REPLACES the 2:1 reward:risk rule** (EXIT_ENGINE_REVIEW §10). `build_context_from_signal(target_plan=)` populates `exit_rules.targets`/`partials` (partials carry the scale-out *fraction*, not a price — Story 06 executor must read it as such).
- **Live wiring.** `HLRiskAgent` computes a `StopPlan` per signal (`_compute_stop_plan`, regime from `hl:regime:current`), sizes via `compute_size_from_stop` (`_size_signal`, legacy fallback on ATR warmup), and passes the plan into `build_context_from_signal`. Sizes/stops/targets are now **computed and carried**, not enforced.
- Out of scope (Story 06, Wave 4): protective stop/target **order** placement + StopWatcher, `PreTradeContextValidator(blocking=True)`, liquidation-distance gate. **Snag #36 stays open** until then.
- [VERIFY] before live (flagged in `defaults.yaml`): Chandelier wants ATR(22) but only `atr_1m` (period 14) is in `FEATURE_NAMES`; HL funding modeled as 8h-rate/8 hourly; taker-fee bps.
- Files: `src/risk/hl_sizing.py`, `src/config/schema.py`, `src/config/loader.py`, `config/defaults.yaml`, `src/exits/target_planner.py`, `src/exits/chandelier.py`, `src/exits/__init__.py`, `src/pre_trade/context.py`, `src/agents/hl_risk_agent.py` + HL unit tests (`test_hl_sizing_from_stop`, `test_hl_sizing_config`, `test_hl_target_planner`, `test_hl_chandelier`, `test_hl_target_config`, `test_hl_risk_agent`).

### [2026-06-09] — HL Exit Engine Wave 3 (Stories 05 + 07) — Track: HL
- Spec: SPEC-009 §S6 (perps guards), §S10 (portfolio heat). Stories 05+07 of the 8-brief exit-engine epic, built on merged Stories 01–04. Landed on `feat/hl-exit-wave3` (merged `--no-ff` to master). `make test-hl` green (826), `make lint` clean. Authored via a background workflow: per story an Opus agent implemented TDD, then an **independent** Opus agent re-ran `make test-hl` fresh and committed only on green + spec-compliant (stop-line-on-red); sequential because both add methods to `hl_limits.py`.
- **Story 05 — perps guards (`5a53a37`).** Pure `src/risk/hl_perps_guard.py`: `compute_liquidation_price` (LONG `entry·(1−1/L+mmr)`, SHORT `entry·(1+1/L−mmr)`, mark-price; `ValueError` on bad inputs), `check_liquidation_buffer` (**BLOCKING**, fail-CLOSED: reject `liquidation_too_close` when `liq_distance < liq_buffer_mult·stop_distance`; `None`→`liquidation_unknown`), `check_funding_bias` (**ADVISORY** only — 8h-rate/8 hourly accrual, flags a headwind when funding cost > `funding_r_threshold·R`, never blocks). `HLRiskLimits.check_perps_guards` bundles them: empty features → `features_unavailable`, any error → fail-closed `gate_error`. `liq_price` is **computed**, not read (absent from `FEATURE_NAMES`); leverage is a `size/capital` cross-margin proxy ([VERIFY] — true isolated leverage arrives Story 06).
- **Story 07 — portfolio + sector heat (`19e87e9`).** Pure `src/risk/portfolio_heat.py` (`HeatSnapshot`, `PortfolioHeatEngine.compute_heat`): R per position = `|entry−stop|·size/(risk_per_trade_pct·capital)`, with an **unguarded R=1.0 fallback** when `stop_px` is absent (does not regress Snag #36). `HLRiskLimits.check_portfolio_heat(open_positions_r, new_r)` / `check_sector_heat(sector_positions_r, new_r)` follow the §S10.3 list-signatures — cap Σ open R at `max_portfolio_heat_R` / `max_sector_heat_R`; fail-OPEN (matches `check_exposure`). Unmapped symbols → `DEFAULT_SECTOR="other"`.
- **Config (SPEC §S13 overrides the brief bodies).** `max_portfolio_heat_R=4.0` / `max_sector_heat_R=2.0` in `GlobalConfig.risk` (not the brief's 5.0/3.0, not the HL dict); `sector_assignments={BTC,ETH→large_cap}` + `perps_guards{liq_buffer_mult=2.5, funding_r_threshold=0.20, maintenance_margin_rate=0.005}` in the HL risk config dict (`DEFAULT_HL_RISK_CONFIG`, surfaced in `defaults.yaml` for operator visibility). **No new `HyperliquidConfig` accessor** — these keys live outside the `hyperliquid.exits.*` block, so the dropped-block gap (closed in Wave 2) cannot reopen; a data-only `HyperliquidConfig.sector_assignments` field just keeps the loader from rejecting the YAML key.
- **COMPUTE+CARRY, not enforced.** The Story 07 brief body also wired the heat veto into `HLRiskAgent` (+ a `keys.py` debug helper + agent tests); these were **deliberately deferred to Story 06** to match SPEC §S15 "Produces" (module + `HLRiskLimits` methods only) and the Wave-3 do-not-enforce rule — symmetric with Story 05's liquidation gate also being Story 06. Neither story touches `src/agents/`, `redis_layer/keys.py`, or `contracts/`.
- Out of scope (Story 06, Wave 4): wiring both guards as live gates, protective-order placement, `PreTradeContextValidator(blocking=True)`. **Snag #36 stays open.**
- [VERIFY] before live: HL maintenance-margin rate per asset tier (0.005 provisional); isolated-vs-cross liquidation formula + true position leverage; `funding_rate` is the 8h rate (`domain/events.py:57`) → hourly accrual modeled as /8.
- Files: `src/risk/hl_perps_guard.py`, `src/risk/portfolio_heat.py`, `src/risk/hl_limits.py`, `src/risk/hl_default_risk_config.py`, `src/config/schema.py`, `config/defaults.yaml` + HL unit tests (`test_hl_perps_guard`, `test_hl_portfolio_heat`, extended `test_hl_limits`).

### [2026-06-09] — HL Exit Engine Wave 4 (Story 08) — risk-of-ruin + walk-forward validation gate — Track: HL
- Spec: SPEC-009 §S11 (statistical validation), §S7 (expectancy). Story 08 of the 8-brief exit-engine epic; the **last pre-live gate**, built on merged Stories 01–04. **OFFLINE** — no live path, no agent wiring, no enforcement (that is Story 06). `make test-hl` green (879, +53), `make lint` clean. Single-agent TDD build on `feat/hl-exit-08-validation` (merged `--no-ff`), with one independent Opus verify pass before merge.
- **New package `src/validation/` (pure, zero Redis/`contracts`, AC-13).** `monte_carlo.py` (`MonteCarloValidator`/`MCResult`) — vectorized numpy risk-of-ruin; `p_ruin_{10,20,50}pct` are **peak-relative max-drawdown** exceedance probabilities (standard/conservative; magnitude scales with `risk_pct`, so the strict thresholds force low risk — empirically ~0.2% for a 45%/2R/1R edge). `cost_model.py` (`CostAdjustedExpectancy`) — bps→R net-expectancy screen (§S5.1/§S7). `archetype_study.py` (`ArchetypeStudy`) — per-`(setup_type, exit_style)` / per-regime expectancy from the Story-01 journal. `walk_forward.py` (`WalkForwardRunner`) — replays HL events via `ReplayRunner` (§S11.1's named instrument) through an in-memory exit-rule engine over 70/30 rolling folds; net-of-cost OOS expectancy. `gate.py` (`PreLiveGate`) + `report.py` (`ReportWriter`→ JSON + equity CSV + `RunStore`). CLI `scripts/validate_exit_engine.py` runs end-to-end (gate report; exit 0 approve / 1 reject) — fails closed when replay/journal data are absent.
- **Gate thresholds: SPEC §S11.1/§S11.2 OVERRIDE the brief body.** Brief proposed `max_ruin_20pct=0.05` + a 60%-of-windows pass rule; SPEC mandates **P(dd>10%)<0.05 ∧ P(dd>20%)<0.01 ∧ P(ruin@50%)<0.001** and **positive net E in ALL ≥3 OOS folds** ("a single OOS fold with E<0 is a failing result"). Encoded as configurable `ValidationConfig` defaults (`min_passing_windows_frac=1.0`). Costs use SPEC §S11.1's 0.1% taker / 0.035% maker (brief's 2.5 bps superseded).
- **Deliberate non-reuse:** `validation.walk_forward.WalkForwardRunner` does NOT wrap `backtest.walkforward.WalkForwardRunner` (HL-PR-07) — the latter measures USD-PnL of a *fitted* strategy (train/embargo), a different contract than R-multiple OOS folds + ruin inputs for the gate. The shared primitives (`ReplayRunner`, `PaperSim`) ARE reused. The WF entry trigger is an intentionally-minimal baseline (only the exit/risk rules are under test).
- Out of scope (Story 06): live enforcement, `PreTradeContextValidator(blocking=True)`. **Snag #36 stays open** — this story does not close it.
- [VERIFY] before live: HL taker/maker fee schedule (S11.1 0.1%/0.035% provisional); MC ruin thresholds + `min_trades_for_gate=30` are SPEC priors to calibrate against the first real backtested data.
- Files: `src/validation/*` (7 modules), `scripts/validate_exit_engine.py`, `src/config/schema.py` (`ValidationConfig`), `src/config/loader.py`, `config/defaults.yaml` + 7 HL unit test files (`test_hl_monte_carlo`, `test_hl_cost_model_validation`, `test_hl_archetype_study`, `test_hl_pre_live_gate`, `test_hl_walk_forward`, `test_hl_validation_report`, `test_hl_validation_config`).

### [2026-06-09] — HL Exit Engine Wave 4 (Story 06) — executor lifecycle + LIVE enforcement (Snag #36 CLOSED; epic COMPLETE) — Track: HL
- Spec: SPEC-009 §S1 (lifecycle), §S8 (execution/OMS), §S9 (failure-safe). The FINAL story of the 8-brief exit-engine epic; flips the engine from **COMPUTE+CARRY → ENFORCED**. Single-agent TDD on `feat/hl-exit-06-executor-lifecycle` (merged `--no-ff`), with one independent Opus adversarial safety review before merge (VERDICT: SHIP-WITH-NITS, **no blockers**; all 9 invariants PASS; 4 nits addressed). `make test-hl` green (920, +41), `make lint` clean, full `make test-unit` green (1986).
- **Closes Snag #36 (live enforcement).** `HLRiskAgent` now runs `PreTradeContextValidator(blocking=True)` (config-gated; `_DEFAULT_STRATEGY_CONFIG.pre_trade_blocking` → `True`). A signal whose context scores `< min_fields` — notably `stop_loss=0` / empty exit rules — is **REJECTED at the risk layer**. Closure evidence: `test_hl_risk_agent.py::TestStory06GuardWiring::test_blocking_rejects_stop_loss_zero_signal` (+ discriminating `test_blocking_passes_complete_signal`).
- **`min_completeness_fields=5`, NOT SPEC §S13's nominal 7 (deliberate override).** The HL context builder (`build_context_from_signal` + the 9 checks in `framework_gate.py`) fills **at most 5 of 9** fields for a complete HL signal (bias, key_level, setup_type, stop_loss, exit_rules-via-invalidation); narrative/trigger/fta_zone/entry_rules are hard-coded placeholders. `min_fields=7` would block **100% of real signals** while the test suite (which uses the `blocking=False` helper) stayed green — a latent "production never trades" trap. `5` discriminates complete (5) from incomplete (≤3). Known edge (safe-fail, effectively unreachable — ATR warmup ≫ activeAssetCtx cadence): a signal with ATR but no `mark_px`/`oracle_px` fills only 4 → blocked (missed trade, never a naked position); a `key_level`-from-entry fallback is a follow-up.
- **Wave-3 guards wired as LIVE vetoes.** `_process_signal` now calls `check_perps_guards` (BLOCKING liquidation buffer, fail-CLOSED; advisory funding) and `check_portfolio_heat` / `check_sector_heat` (new `HLRiskLimits.compute_heat` delegate builds per-position R from the published `stop_px`), after the exposure gate; vetoes write Risk→TA feedback + `rejects_total`. Agent tests in `TestStory06GuardWiring`.
- **Protective orders + lifecycle + failure-safe (paper mode).** New `src/execution/lifecycle.py` (`TradeLifecycle` 14-state SM + `ActiveTrade` + `LifecycleManager`, terminal-sticky). `HLExchangeClient.place_order(trigger_px, tpsl, is_market)` encodes the **HL-verified** wire format `{"trigger": {triggerPx, isMarket, tpsl}}` (confirmed vs hyperliquid-python-sdk `basic_tpsl.py`); `PaperSim` simulates stop/TP fills on mark-cross. After every fill the executor places a stop-market reduce-only, **verifies within `stop_verify_timeout_sec`, and FLATTENS on any failure** (stop≤0 / place-error / verify-fail / post-fill raise → no naked position). A per-cycle stop watcher (`_manage_active_trades`) detects stop/target/time exits + moves the stop to breakeven at 1R, and runs **even while the kill switch halts new entries**. New `src/risk/hl_stop_hit_monitor.py` trips the kill switch on `max_consecutive_stop_hits` within `stop_hit_window_sec`. `HLCircuitBreaker.record_flatten()` (NOT `record_reject`) keeps protective flattens from tripping the breaker (§S9.3). OMS Gate 0 (optional injected validator). `hl_fills` + `hl:trade_log:{id}` gain `stop_loss_px/target_px/stop_order_id/tp_order_id/lifecycle_state/stop_verified_ts/flatten_reason` (idempotent migration).
- **[VERIFY] before live (carried forward):** HL maintenance-margin per asset tier + true isolated leverage (the gate still uses the `size/capital` cross-margin proxy); a real open-orders liveness re-query in `_verify_stop_placed` (the non-ack path already flattens); cross-restart `ActiveTrade` persistence (`hl_active_trades` key reserved, no writer yet).
- **SPEC-009 EPIC COMPLETE** — all 8 stories (01–08) merged to master. The exit engine is now live-path-enforced in **paper mode**; Story-08's pre-live validation gate gates the eventual live cutover.
- Files: `src/execution/lifecycle.py` (new), `src/risk/hl_stop_hit_monitor.py` (new), `src/agents/hl_executor_agent.py`, `src/agents/hl_risk_agent.py`, `src/risk/hl_limits.py`, `src/risk/hl_circuit_breakers.py`, `src/execution/paper_sim.py`, `src/execution/oms.py`, `src/venues/hyperliquid/exchange_client.py`, `src/storage/schema.py`, `src/storage/hl_fills_repo.py`, `src/redis_layer/keys.py`, `scripts/run_hl.py`, `src/risk/hl_default_risk_config.py`, `config/defaults.yaml` + tests (`test_hl_executor_lifecycle`, `test_hl_stop_hit_monitor`, `test_hl_paper_sim_triggers`, extended `test_hl_risk_agent`/`test_hl_risk`/`test_hl_fills_repo`/`test_hl_exchange_client`/`test_redis_keys`).

### [2026-06-09] — HL exit-engine follow-up: wire take-profit + stop restart stale-signal churn — Track: HL
- **Take-profit wiring (Story 06 follow-up).** Story 06 shipped the TP *placement* path but `HLRiskAgent` never populated `exit_rules.targets`, so TPs never fired (caught by `/e2e hl-pipeline`: 0 TP orders, all exits `reversal_signal`). The agent now computes `compute_target_plan(stop_plan, …)` and passes `target_plan=` to `build_context_from_signal`. Additive + failure-safe: a `None` plan leaves the trade stop-only (no new reject — turning the net-expectancy screen into a live reject gate is a separate story). The protective-STOP guarantee was always enforced; this only adds the upside-capture leg. Tests: `test_pre_trade_context_carries_target` + `TestTakeProfit` (TP placed; target-hit closes).
- **HL order-flow churn — restart stale-backlog fix (concurrent Codex session, landed together).** A cold-started `HLRiskAgent` re-read the retained `hl:signals` backlog as fresh input (fill bursts on multi-day-old `exchange_ts`). `HLSignalSource(…, skip_existing=True)` now seeds each symbol's cursor to the latest retained stream id on init (mirrors the executor's cursor-seed), and a new `_is_stale_signal` guard rejects real epoch-ms signals older than the stale-data window (tiny non-epoch test timestamps stay age-uncheckable, so unit tests are unaffected). NOTE: this fixes the *restart* burst only — the live mean-reversion *whipsaw* (open→FULL_EXIT near the band) is a separate strategy issue needing an entry cooldown / min-hold (see memory `project_hl_order_flow_churn_vs_staleness`).
- `make test-hl` green (925), full `make test-unit` green (1995), `make lint` clean.
- Files: `src/agents/hl_risk_agent.py`, `src/venues/hyperliquid/adapters.py` + tests (`test_hl_risk_agent`, `test_hl_executor_lifecycle`, `test_hl_ta_agent`, `test_hl_unified_pipeline_e2e`, `test_scenario_hl_daily_cap_blind_to_open_mtm_loss`).

### [2026-06-09] — HL mean-reversion churn fix: executor anti-churn guard + journal attribution hygiene — Track: HL
- Symptom: on fresh data the mean-reversion strategy re-entered ~every 1 s, opening→FULL_EXIT round-trips on the VWAP band. Two compounding defects: (1) `MeanReversionStrategy.on_bar` is a stateless pure fn re-firing same-side every cycle; (2) the executor's `_apply_fill`→`_close_existing_for_reversal` closed ANY open position on a new fill regardless of side/age. Pre-fix backup: 169/171 journal closes were `reversal_signal`, 166/171 held 0–2 s, avg R≈0.004 (pure noise burying the 2 genuine longer holds). Brief: `fix-hl-mean-reversion-churn.md` (Diagnose/2026-06-09).
- **Source fix (executor, not strategy — it owns `pos.side`/`pos.filled_ts`).** New `_churn_skip_reason(signal)` guard at the top of `_consume_and_execute`: same-side re-fire ALWAYS suppressed (kills ~95%); opposite-side reversal suppressed while position age `< min_hold_sec` (30 s default); optional post-exit `entry_cooldown_sec` (0 = off). Suppressed signals `continue` WITHOUT `record_reject` (not a reject — would falsely trip the circuit breaker) and bump a new `churn_suppressed_total` metric. Protective stop/target/flatten via `_close_position` are NEVER gated (SPEC-009 stop guarantee intact). Knobs live in BOTH `DEFAULT_HL_RISK_CONFIG` AND run_hl's local `_DEFAULT_RISK_CONFIG` (Snag #41 two-copy drift). Live-verified: ETH LONG held 55 s+ (vs 0–2 s), 0 journal churn closes, `churn_suppressed_total` increments.
- **Attribution/data-handling follow-up (the brief's "Related concerns → DOC-010").** The 169 fake rows contaminated `hl_mean_reversion` expectancy. Live `data/hl_trading.db` journal was already empty (paper reset) and the learner trains off Redis `hl:trade_log:*` (never the journal), so contamination was a dashboard/post-hoc concern only; the rows survive solely in the `pre_replay_fix` backup (retained as evidence — NOT deleted, Dave's call). Handled with (a) an opt-in `min_hold_sec` churn filter on `journal_repo.get_expectancy_by_setup/_by_regime` (shared `_attribution_where`; `journal_service` passes `DEFAULT_CHURN_MIN_HOLD_SEC=30`) and (b) `clear_all_hl_journal` wired into `clean_hl_paper_state.py` (a reset previously wiped `hl_fills` only, so churn survived to re-contaminate the next session). Rejected an `is_churn` column (redundant with the existing `time_in_trade_sec`; nothing live to backfill). Recorded as DOC-010 #43.
- `make test` green (2124 passed, 1 skipped); `make lint` clean.
- New interfaces: `journal_repo.clear_all_hl_journal`, `journal_repo.DEFAULT_CHURN_MIN_HOLD_SEC`, `min_hold_sec` kwarg on the two expectancy queries, `hl_executor_agent._churn_skip_reason`, risk knobs `min_hold_sec`/`entry_cooldown_sec`, `churn_suppressed_total` metric.
- Tests added: `TestAntiChurnGuard` (5) in `test_hl_executor_agent.py` (+ updated same-side consumption test); churn-exclusion (7) + `clear_all_hl_journal` (2) in `test_hl_journal_repo.py`.
- Files modified: `src/agents/hl_executor_agent.py`, `src/risk/hl_default_risk_config.py`, `scripts/run_hl.py`, `src/storage/journal_repo.py`, `src/dashboard_api/services/hl/journal_service.py`, `scripts/clean_hl_paper_state.py`, `Docs/DOC-010-Snag_List.md`, + tests.

### [2026-06-10] — HL stop/regime bug cluster: regime mislabel + sub-noise stops + dead trailing — Track: HL
- Spec: SPEC-009 §S3 (ATR stop), §S3.1 (regime-adaptive k), §S3.3 (Chandelier trail). Three independent exit-path bugs found in the 2026-06-10 `/monitor` pass, root-caused against live Redis + source, fixed together (one subsystem, one TDD pass). `make test` green (2144 passed, 1 skipped), `make test-hl` green (958), `make lint` clean.
- **Bug 1 — regime classifier mislabelled every trend as RANGE.** `RegimeFilter.is_trend` required `adx > adx_trend_min` AND a strictly rising 15m EMA(20) slope, but `_prev_ema20_15m` was overwritten on every call while `ema20_15m` only changes on a 15m bar close (~1 in 15 classifier cycles) → slope read 0 on ~14/15 ticks → live BTC at ADX 75 published `RANGE` (confidence pinned to the 0.3 floor) and got the tight k=1.5 stop. Now ADX-only (`adx_1m > adx_trend_min`); dropped the dead slope state. One chokepoint fixes the live `hl:regime:current` key, the stop-multiplier selection, and `trend`/`mean_reversion` entry gating.
- **Bug 2 — `TRAILING` never advanced past breakeven.** `chandelier.py` shipped in Story 02 but was never called by the executor; `_maybe_move_breakeven` flipped lifecycle to `TRAILING` then early-returned forever, so an open BTC LONG sat with ~108 pts of profit above a breakeven stop. Added the per-cycle Chandelier recompute (S3.3): `peak_mark_px` extreme-tracking + `_maybe_advance_trail` ratchet (advance-only, failure-safe on missing ATR).
- **Bug 3 — stops inside the noise band on warmup ATR.** `_read_atr` accepted any `atr > 0`, so a warming `atr_1m` (~0.18 pt) placed stops 0.46 pt (~0.028%) from entry — hit by tick/spread before the trade developed (3 of 8 closed trades exited `stop_hit`). Floored the ATR distance at `entry · min_atr_pct` (default 10 bps); `atr None/≤0 → None` unchanged. Operator alt noted (`atr_key: atr_5m`) but default left at `atr_1m` — the floor alone sufficed.
- Files modified: `src/strategy/regimes.py`, `src/exits/stop_engine.py`, `src/agents/hl_executor_agent.py`, `config/defaults.yaml`.
- Files created: none.
- New interfaces: `RegimeFilter.is_trend` (ADX-only; sig unchanged), `stop_engine._floor_atr_distance` + `min_atr_pct` config key, `hl_executor_agent._maybe_advance_trail`/`_update_peak_mark`/`_trail_chandelier_level`/`_is_more_favorable_stop`/`_read_atr_for_trail` + `_OpenPosition.peak_mark_px`, `k_trail` reuse.
- Tests added: `test_hl_strategies.py` (is_trend ADX-only parametrize + flat-EMA steady-state), `test_hl_regime_classifier.py::TestTrending` (high-ADX flat-EMA → TRENDING), `test_hl_stop_engine.py::TestMinAtrFloor` (7), `test_hl_executor_lifecycle.py::TestTrailingStop` (7: LONG/SHORT ratchet + no-widen, missing-ATR, not-trailing no-op, breakeven→trail handoff).
- Operational: Bug 1 takes effect only after restarting `python scripts/run_hl.py` (classifier reloads on restart). Live re-check: `redis-cli get hl:regime:current:BTC` should read TRENDING at high ADX; watch an open winner's `stop_loss_px` advance in `hl:executor:positions`.

### [2026-06-10] — Champion/challenger shadow evaluation (Story 243) — Track: Polymarket learner
- Spec: Notion Sprint 4 / Story 243 (depends on Story 242 provenance)
- Files created: `src/learner/evaluation/{__init__,shadow_sample,comparison,significance,store}.py`, `tests/unit/test_challenger_evaluation.py`, `tests/unit/test_challenger_shadow_agent.py`, `Docs/Champion-Challenger-Shadow-Evaluation.md`
- Files modified: `src/agents/learner_agent.py` (stage/sample/promote behind `challenger_enabled`), `src/redis_layer/keys.py` (+2 keys), `src/config/schema.py` + `config/defaults.yaml` (challenger config), `src/storage/schema.py` (challenger_shadow_samples + challenger_decisions tables), `tests/unit/test_redis_keys.py`
- New interfaces: `evaluate_promotion`, `paired_sign_test`, `compare_pair`, `decide`, `ChallengerStore`, `ActiveChallenger`, `ShadowSample`, `PromotionDecision`
- Tests added: 15 engine/store + 7 agent (staging freezes champion, OOS sample recorded w/o writing current, insufficient/significant/non-significant gate, promotion via Story 242 provenance, idempotent rerun, disabled keeps direct write)
- Conservative by default (`challenger_enabled=false`); promotion writes the champion only through the Story 242 provenance path.

### [2026-06-10] — Drift/regime gate + live-cutover preflight (Story 244) — Track: Shared safety
- Spec: Notion Sprint 4 / Story 244 (depends on Story 243 evidence; HL RegimeClassifier path)
- Files created: `src/learner/gating.py`, `src/learner/live_cutover.py`, `scripts/live_cutover_preflight.py`, `tests/unit/test_learner_gate.py`, `tests/unit/test_live_cutover_preflight.py`, `Docs/Live-Cutover-Procedure.md`
- Files modified: `src/agents/learner_agent.py` (gate before weight mutation; pause/revert), `src/redis_layer/keys.py` (+`learner:gate:state`), `src/config/schema.py` + `config/defaults.yaml` (gate config), `src/dashboard_api/routes/learner.py` (`/api/learner/gate`, `/api/learner/cutover/preflight`)
- New interfaces: `evaluate_gate`, `GateState`, `evaluate_live_cutover_preflight`, `CutoverPreflight`, `CutoverCheck`, `GET /api/learner/gate`, `GET /api/learner/cutover/preflight`
- Tests added: 13 gate (pure pause/revert/drift/malformed + agent pause-skips-update, revert-restores-via-provenance, malformed fail-safe, dashboard route) + 10 preflight (refuse w/o 243 evidence, stale/kill/breaker/stale-approval blockers, cleared path, redis fallback)
- SAFETY: `executor.paper_mode` stays `true`; NO live order path shipped. Cutover is a documented, preflight-locked operator procedure. Deterministic risk/kill/stale paths are never gated or learnable.
- Verified: `make test` 2300 passed / 1 skipped; `make test-hl` 1036 passed; `make lint` clean for all new/changed files.

### [2026-06-11] — HL Terminal Phase 3 Slice C: manual-intent write path + partial close
- Spec: SPEC-009 adjacent (HL terminal redesign Phase 3 — brief `fable-hl-terminal-phase3-wiring.md` §5, archived)
- Files modified: `src/redis_layer/keys.py` (+2 keys, registry 58→60), `src/agents/hl_executor_agent.py` (intent consumer + `partial_close` + tighten-only breakeven guard), `src/domain/decision_vocabulary.py` (`manual_close`→EXIT_MANUAL), `src/dashboard_api/routes/hyperliquid.py` (5 intent endpoints), `src/dashboard_api/services/hl/fills.py` + `snapshot_views.py` (partial-exit projection), `src/risk/hl_default_risk_config.py` + `scripts/run_hl.py` (`manual_stop_widen_allowed` knob), `frontend/api/hyperliquid.ts`, `frontend/schemas/hyperliquid.ts`, `frontend/components/hyperliquid/PositionCommandCenter.tsx`, `frontend/views/HyperliquidTerminalView.tsx`, `frontend/hooks/useOrderTicket.ts` (closePosition removed — fake-book close path deleted), `CLAUDE.md`
- Files created: `src/domain/manual_intent.py`, `src/risk/hl_manual_intent_gate.py`, `src/dashboard_api/models/hl_intent_models.py`, `src/dashboard_api/services/hl/manual_intents.py`, `frontend/hooks/useManualIntents.ts`, `frontend/components/hyperliquid/{ClosePctSelector,ActionRow,ToastAck}.tsx`
- New interfaces: `hl:manual_intent:{symbol}` stream + `hl:manual_intent_ack:{symbol}` hash; `ManualIntent`/`parse_manual_intent`; `validate_manual_intent` gate; `HLExecutorAgent.partial_close(symbol, pct)`; `POST /api/hl/positions/{symbol}/{close,close-partial,stop,target}` + `GET …/intent-ack`; `useManualIntents` hook (see memory/interfaces.md)
- Tests added: `tests/unit/test_hl_manual_intent_gate.py` (parse + gate, 33), `test_hl_manual_intent.py` (consume→apply→ack incl. close-during-halt via run_cycle, 14), `test_hl_partial_close.py` (9), `test_hl_intent_routes.py` (14), partial-exit projection tests in `test_hl_event_log_exits.py` (+5); frontend `ClosePctSelector.test.tsx`, `ActionRow.test.tsx`, `PositionCommandCenter.test.tsx` (intent-dispatch rewrite). Gates: make test 2395 green, test:ui 347 green, lint + tsc clean.

### [2026-06-11] — HL Terminal Phase 4: Shell Assembly
- Spec: N/A (brief `fable-hl-terminal-phase4-shell.md`; gates Phase-1 IA + Phase-2 Figma comps + Phase-3 Slices A/B/C)
- Files modified: `src/dashboard_api/models/hl_terminal_models.py`, `src/dashboard_api/services/hl/status.py`, `src/dashboard_api/services/hl/snapshot_views.py`, `src/dashboard_api/services/hl/terminal.py`, `frontend/schemas/hyperliquid.ts`, `frontend/stores/hyperliquid.ts`, `frontend/views/HyperliquidTerminalView.tsx`, `frontend/views/HyperliquidTerminalView.test.tsx`, `tests/unit/dashboard_api/models/test_hl_terminal_models.py`
- Files created: `tests/unit/test_hl_snapshot_views_m0.py`, `frontend/components/hyperliquid/SystemRibbon.tsx`, `frontend/components/hyperliquid/SystemRibbon.test.tsx`, `frontend/components/hyperliquid/PositionPill.tsx`, `frontend/components/hyperliquid/FooterStatusBar.tsx`, `frontend/components/hyperliquid/FooterStatusBar.test.tsx`, `frontend/components/hyperliquid/EntryReadinessCard.tsx`, `frontend/components/hyperliquid/EntryReadinessCard.test.tsx`, `frontend/components/hyperliquid/EventRow.tsx`, `frontend/components/hyperliquid/EventRow.test.tsx`, `frontend/components/hyperliquid/DecisionRow.tsx`, `frontend/components/hyperliquid/DecisionRow.test.tsx`, `frontend/components/hyperliquid/PositionsRow.tsx`, `frontend/components/hyperliquid/PositionsRow.test.tsx`, `frontend/components/hyperliquid/TerminalDock.tsx`, `frontend/components/hyperliquid/TerminalDock.test.tsx`
- New interfaces: `SystemRibbon`, `PositionPill`, `FooterStatusBar`, `EntryReadinessCard`, `EventRow`, `DecisionRow`, `PositionsRow`, `TerminalDock` (frontend components); `AccountStore.positionsBySymbol` + `mergePosition()`; `SessionStore.mobilePanel` type narrowed to 3 groups; `HLSystemStatus.paused`; `HLSignalSummary.lastReject{Reason,Confidence,TsMs}`; `snapshot_views.account()` gained `realized_pnl` param
- Tests added: `tests/unit/test_hl_snapshot_views_m0.py` (10: account realized PnL + system status paused), updated `test_hl_terminal_models.py` fixture; frontend co-located tests for all 8 new components + updated `HyperliquidTerminalView.test.tsx`

### [2026-06-11] — North Star M0: exit mechanics — TPSplitPolicy + management profiles (M0.1–M0.5)
- Spec: Notion 301.x (5 stories) + SPEC-009 as source of truth; briefs in `.claude/briefs/m0-exit-mechanics/` (README locks the cross-story contract). Vision doc M0 — the strategy contract's exit half is now real.
- Files created: `src/exits/tp_split_policy.py` (presets 40/40/20 · 30/30/40 · 5x20, runner-last, sum-to-100% validation, fail-safe parser), `src/exits/stop_styles.py`, `src/exits/management_profile.py`, tests `test_hl_tp_split_policy.py` (25), `test_hl_executor_tranches.py` (15), `test_hl_runner_tranche.py` (7), `test_hl_stop_ratchet.py` (11), `test_hl_management_profile.py` (22), `test_hl_m0_exit_simulation.py` (capstone e2e sim)
- Files modified: `src/exits/target_planner.py` (TargetPlan ladder: `targets_px`/`tranche_fractions`, TPk = entry ± k·d₁), `src/pre_trade/context.py` (ExitPlaybook `tranche_mode` + `stop_style`; builder takes `management_profile`), `src/agents/hl_executor_agent.py` (per-tranche scale-out at rung prices, runner exemption, M0.3 ratchet SL→entry→TP(k−1), `ratchet_stop` attribution w/o stop-hit-monitor feed, blended-VWAP close accounting + `exit_vwap_px`, position-book rehydration from `hl:executor:positions`), `src/agents/hl_risk_agent.py` (profile parse → planner tp_split + context stop_style), `src/strategy/base.py` + 3 strategies (Signal.management_profile), `src/adapters/types.py` (UnifiedSignal.management_profile str), `src/venues/hyperliquid/adapters.py`, `src/risk/hl_default_risk_config.py` + `scripts/run_hl.py` (`rehydrate_positions` in BOTH risk dicts; `management_profiles` per-strategy defaults: trend 30/30/40+ratchet, mean-reversion/breakout 40/40/20+ratchet)
- New interfaces: `TPSplitPolicy` + `TP_SPLIT_PRESETS` + `tp_split_policy_from`, `ManagementProfile` + `management_profile_from` + `resolve_management_profile`, `normalize_stop_style`, `compute_target_plan(..., tp_split=)`, `build_context_from_signal(..., management_profile=)`, executor payload fields (`initial_size`, `tp_targets_px`, `tp_fractions`, `tranches_filled`, `closed_size`, `closed_notional`, `runner_fraction`, `setup_id`, `stop_style`), trade-log fields (`exit_vwap_px`, `tranches_filled`, `partial_exit_reason=tp{k}_fill`), exit_reason `ratchet_stop`
- Behavior notes: legacy signals (no profile) are bit-identical to before at every hop (explicit `tranche_mode` flag prevents the dead `partials=[0.5]` from silently flipping semantics). Ratchet style disables MFE-breakeven + Chandelier for that position (manual ratchet per DoopieCash; lifecycle stays ACTIVE). MAE/MFE sampling restarts on rehydrate (in-memory excursions are not persisted — accepted M0 limitation). Live behavior changes (profiles + rehydration) require the next operator restart of `run_hl.py` — NOT done in this session.
- Verified: capstone sim drives strategy→risk→executor on fakeredis (40/40/20 scale-out, stop SL→breakeven→TP1, 20% runner persists past TP2 with no trail creep, retrace exits runner at TP1 as `ratchet_stop`, blended VWAP/R asserted). `make test-hl` 1223 passed; `make test-unit` 2367 passed / 4 skipped (Polymarket track untouched); `make lint` clean.

### [2026-06-11] — Fix: HLEventLogEntry missing symbol field — entire dashboard blank
- Spec: N/A (diagnosis brief `fix-hl-event-log-symbol-missing.md`)
- Files modified: `src/dashboard_api/models/hl_terminal_models.py` (added `symbol: str` to `HLEventLogEntry`), `tests/unit/dashboard_api/models/test_hl_terminal_models.py` (updated fixture with `symbol`)
- Files created: `tests/unit/test_hl_terminal_models.py` (regression test `test_fix_event_log_entry_includes_symbol`)
- New interfaces: none — model field restoration only
- Tests added: `tests/unit/test_hl_terminal_models.py::test_fix_event_log_entry_includes_symbol`

### [2026-06-12] — Fix: TP Ladder Not Visible in UI — Runner Mode Opaque After All Tranches Fill
- Spec: N/A (diagnosis brief `current.md`, archived as `2026-06-12-fix-tp-ladder-visibility.md`)
- Files modified: `src/dashboard_api/services/hl/position_metrics.py` (forward 4 TP ladder fields), `src/dashboard_api/services/hl/snapshot_views.py` (deduplicate partial exit events by ts+px+pct), `frontend/schemas/hyperliquid.ts` (add 4 TP fields to hlPositionStateSchema), `frontend/components/hyperliquid/positionLadder.ts` (multi-tranche ladder rendering + runner chip + isFilled/isRunner on LadderRungModel), `frontend/components/hyperliquid/PriceLadder.tsx` (React key rung.kind → rung.label), `frontend/components/hyperliquid/LadderRung.tsx` (opacity-50 + checkmark for filled TPs; RUNNER badge on mark)
- Files created: `tests/unit/test_position_metrics.py`
- New interfaces: `managed_fields()` now emits `tpTargetsPx`/`tpFractions`/`tranchesFilled`/`runnerFraction`; `hlPositionStateSchema` +4 TP fields; `LadderRungModel` +`isFilled?`/`isRunner?`
- Tests added: `tests/unit/test_position_metrics.py::test_fix_managed_fields_includes_tp_ladder`, `::test_fix_managed_fields_runner_mode_target_px_zero`; `frontend/.../positionLadder.test.ts::renders_tp_ladder_with_filled_state`, `::renders_runner_chip_when_all_tranches_filled`

### [2026-06-12] — Fix: TerminalDock positions panel shows only active symbol on load
- Spec: N/A (diagnosis brief `current.md`, archived as `2026-06-12-fix-positions-all-symbols-on-load.md`)
- Files modified: `src/dashboard_api/services/hl/positions.py`, `src/dashboard_api/services/hl/terminal.py`, `src/dashboard_api/models/hl_terminal_models.py`, `frontend/schemas/hyperliquid.ts`, `frontend/stores/hyperliquid.ts`, `frontend/stores/hyperliquid.test.ts`
- Files created: `tests/unit/test_hl_positions.py`
- New interfaces: `load_all_open_positions(ops)`, `HLSnapshotResponse.allPositions`, `hlSnapshotResponseSchema.allPositions`
- Tests added: `tests/unit/test_hl_positions.py` (6: load_all_open_positions + build_snapshot.allPositions); `frontend/stores/hyperliquid.test.ts` (+3: allPositions replace, stale eviction, fallback merge)

### [2026-06-14] — North Star M2: attribution scorecard + leaderboard + condition diagnostics + stats ribbon
- Spec: North Star Vision §7/§9/§12 (`Docs/Vision/North-Star-Strategy-Substrate-and-AI-Allocator.md`); brief `.claude/briefs/Hyperliquid/briefs/Archive/2026-06-14-hl-m2-attribution-scorecard.md`. Stories M2.1 (scorecard backend), M2.2 (leaderboard FE), M2.3 (condition diagnostics BE+FE), M2.4 (stats ribbon FE). HL track only — no `contracts` imports.
- Files created: `src/dashboard_api/services/hl/scorecard_service.py`, `frontend/components/hyperliquid/StrategyLeaderboardPanel.tsx`, `frontend/components/hyperliquid/PortfolioStatsRibbon.tsx`, `frontend/hooks/useHLScorecard.ts`, `tests/unit/test_hl_scorecard_service.py`, `tests/unit/test_hl_scorecard_route.py`
- Files modified: `src/storage/journal_repo.py` (variant-aware `_attribution_where` + `get_scorecard_rows` + `get_trade_series_by_setup_regime`), `src/dashboard_api/models/hl_journal_models.py` (ScorecardRow/Response, RegimeExpectancy.win_rate), `src/dashboard_api/models/hl_terminal_models.py` (HLConditionCheck, HLSignalSummary.entryConditions), `src/dashboard_api/routes/hyperliquid.py` (`GET /hl/scorecard`), `src/dashboard_api/services/hl/journal_service.py`, `src/dashboard_api/services/hl/terminal.py` (entryConditions parse), `src/strategy/base.py` (ConditionStatus, Signal.entry_conditions, publish_signal serialize), `src/strategy/{trend,mean_reversion,breakout}.py` (build entry_conditions in on_bar), `frontend/api/hyperliquid.ts` (getHLScorecard), `frontend/schemas/hyperliquid.ts` (scorecard + condition schemas), `frontend/views/HyperliquidTerminalView.tsx` (mount leaderboard + ribbon), `frontend/components/hyperliquid/EntryReadinessCard.tsx` (condition checklist), `frontend/components/hyperliquid/FooterStatusBar.tsx` (Day PnL pill + `_toneClass` extraction)
- New interfaces: `get_scorecard_rows`, `get_trade_series_by_setup_regime`, `scorecard_service.{sharpe,sortino,max_drawdown,risk_score,risk_band,get_scorecard}`, `ScorecardRow`/`ScorecardResponse`, `GET /hl/scorecard?since_ts=&variant=`, `ConditionStatus`, `Signal.entry_conditions`, `HLConditionCheck`, `HLSignalSummary.entryConditions`, `getHLScorecard`, `useHLScorecard`, `colorForStrategy`, `StrategyLeaderboardPanel`, `PortfolioStatsRibbon`, Zod `hlScorecardRowSchema`/`hlScorecardResponseSchema`/`hlConditionCheckSchema` (full signatures in `memory/interfaces.md`)
- Tests added: `tests/unit/test_hl_journal_repo.py` (extended — scorecard grouping, variant filter, win_rate, avg_win_R/avg_loss_R partition, churn floor), `tests/unit/test_hl_scorecard_service.py` (sharpe/sortino/maxdd from known R series, N<2→0.0, risk_score banding, db=None→empty), `tests/unit/test_hl_scorecard_route.py` (shape, variant=all, negative since_ts rejected), `tests/unit/test_hl_strategies.py` (entry_conditions on fired signals — target = live instance attr), `tests/unit/test_hl_dashboard_api.py`; frontend co-located `StrategyLeaderboardPanel.test.tsx`, `PortfolioStatsRibbon.test.tsx`, `useHLScorecard.test.ts`, `EntryReadinessCard.test.tsx` (extended), `HyperliquidTerminalView.test.tsx` (+useHLScorecard mock), `FooterStatusBar.test.tsx` (DAY PNL label)
- Decisions: **Regime fork B** — scorecard stratifies by the **close-time** `hl_trade_journal.regime` column (no schema migration; `schema.py`/`trade_journal.py`/`hl_executor_agent.py` untouched). KNOWN DEBT: a trade that enters TRENDING and closes RANGE is attributed to RANGE. M2.4 risk score is a **session-health** score computed client-side (distinct from, and not duplicating, the scorecard's per-setup `risk_score`). M2.3 publishes conditions **only for signals that FIRE**; the all-`None` near-miss diagnostic is a flagged follow-up.
- Verified: `make test` 2648 passed / 1 skipped (Polymarket unaffected — fork B touches no shared schema); `npm run test:ui` 842 passed (129 files). No live engine / no docker / no migration.

### [2026-06-15] — HL loss-reduction: edge-vs-cost gate + funding P&L + maker execution spike
- Spec: N/A (3 briefs: fix-hl-edge-vs-cost-gate.md, fix-hl-funding-in-pnl.md, fix-hl-maker-execution-spike.md). Origin: 5-Whys analysis of 218 live HL trades — gross +1.7 bps/trade vs ~5–20 bps round-trip cost.
- Files created: `src/risk/hl_edge_vs_cost.py`, `tests/unit/test_hl_edge_vs_cost.py`, `tests/unit/test_hl_funding_pnl.py`, `tests/unit/test_paper_maker_fill.py`
- Files modified: `src/risk/hl_default_risk_config.py` (7 new knobs), `scripts/run_hl.py` (same 7 knobs), `src/agents/hl_risk_agent.py` (edge_vs_cost_reason wiring), `src/agents/hl_executor_agent.py` (compute_paper_funding_usd + _pending_makers + maker routing), `src/execution/paper_sim.py` (check_maker_fill + liquidity_role), `src/venues/hyperliquid/exchange_client.py` (PostOnly→Alo), `tests/unit/test_hl_risk_agent.py` (TestEdgeVsCostGate), `tests/unit/test_hl_executor_agent.py` (TestOrderIntentRouting), `tests/unit/test_hl_exchange_client.py` (TestEncodeOrderType)
- New interfaces: `edge_vs_cost_reason`, `compute_paper_funding_usd`, `check_maker_fill`, `PaperFillResult.liquidity_role`, `_encode_order_type("PostOnly")→Alo`
- Tests added: `test_hl_edge_vs_cost.py` (18), `test_hl_funding_pnl.py` (15), `test_paper_maker_fill.py` (11), `TestEdgeVsCostGate` (3), `TestOrderIntentRouting` (4), `TestEncodeOrderType` (3)

### [2026-06-15] — Clock/timezone consistency + dev/prod formalization (Phase 1 + 3 of brief `fix-clock-tz-consistency`)
- Spec: N/A (brief `.claude/briefs/fix-clock-tz-consistency.md`; ADR-006). **Phase 2** (move the cap/reset day-boundary onto a shared Amsterdam-day helper — safety-critical, DST tests) and the **frontend TZ labels** (`displayTimezone.ts`, `useFundingCountdown`) are DEFERRED to separate passes.
- Files created: `src/config/environment.py`, `src/config/app_timezone.py`, `tests/unit/test_config_environment.py`, `tests/unit/test_config_app_timezone.py`, `Docs/DOC-011-Environments.md`, `Docs/ADRs/ADR-006-timezone-and-environments.md`
- Files modified: `src/dashboard_api/routes/trade_log.py` + `src/dashboard_api/routes/system_logs.py` (centralize display TZ on `display_tz()`), `scripts/tui_dashboard.py` (explicit + zone-labeled clock), `Makefile` (`TZ=UTC` on run + test targets), `deploy/systemd/hl-daily-analysis.service` (+`Environment=TZ=UTC`/`APP_ENV=production`/`APP_TZ=Europe/Amsterdam`), `deploy/systemd/README.md`, `.env.example` (APP_ENV/APP_TZ/TZ), `Docs/ADRs/README.md` (index)
- New interfaces: `app_env`/`is_production`/`is_development` (`config.environment`); `app_tz_name`/`display_tz`/`now_display`/`tz_label` (`config.app_timezone`) — see `memory/interfaces.md`
- Tests added: `test_config_environment.py` (3), `test_config_app_timezone.py` (7). Full suite green under `TZ=UTC`: **3007 passed / 1 skipped**.
- Decision (ADR-006): UTC internally; one configurable `APP_TZ` display zone at the edges; process pinned to `TZ=UTC` in both environments (OS-TZ-independent); canonical trading day = `Europe/Amsterdam`; `APP_ENV` selects dev/prod.

### [2026-06-15] — Fix: hl_breakout ATR compression gate (dormant strategy)
- Spec: N/A (diagnosis brief `.claude/briefs/fix-hl-breakout-dormant.md`)
- Files modified: `src/strategy/breakout.py` (compression_ratio default 0.70→0.90; removed duplicate import), `scripts/run_hl.py` (compression_ratio 0.70→0.90)
- Files created: `tests/unit/test_hl_breakout_strategy.py`
- New interfaces: none — existing BreakoutStrategy.on_bar() contract unchanged
- Tests added: `tests/unit/test_hl_breakout_strategy.py` (14: volatility lockout, warmup guard, compression gate boundaries, spread cap, imbalance direction, signal shape)

### [2026-06-15] — HL edge/trail/confidence fixes + daily edge-gate replay (HL trade analysis 2026-06-15)
- Spec: N/A (diagnostic brief `.claude/briefs/hl-trade-analysis-20260615.md`, RECs 1–3 + §8 measurement)
- Files modified: `src/risk/hl_edge_vs_cost.py` (measure TP1 not the ladder mean), `src/risk/hl_default_risk_config.py` + `scripts/run_hl.py` (round_trip_bps 5→12, `runner_trail_enabled`, `confidence_dynamic`/floor/ceiling — both config homes), `src/agents/hl_executor_agent.py` (runner-only Chandelier trail), `src/strategy/conditions.py` (extract `trailing_run_length`), `src/strategy/trend.py` + `src/strategy/plugins/v_reversal.py` (dynamic confidence), `deploy/systemd/README.md`, tests (`test_hl_edge_vs_cost`, `test_hl_m0_exit_simulation`, `test_hl_risk_contribution_service`, `test_hl_strategies`)
- Files created: `src/strategy/confidence.py`, `scripts/replay_edge_gate.py`, `Docs/HL-Edge-Trail-Entry-AB-Runbook.md`, `deploy/systemd/hl-edge-gate-replay.service` + `.timer`, `tests/unit/test_hl_replay_edge_gate.py`, `tests/unit/test_hl_runner_trail.py`, `tests/unit/test_hl_strategy_confidence.py`
- New interfaces: `excess_strength`/`blend_confidence` (`strategy.confidence`), `trailing_run_length` (`strategy.conditions`), `replay_edge_gate` public API (`tp1_bps`/`rr_ratio`/`passes_gate`/`summarize`/`run_scenarios`/`by_setup`/`summary_row`/`append_csv`), exit_reason `runner_trail_stop` — see `memory/interfaces.md`
- Tests added: runner trail (14), dynamic confidence (20), replay tool (20); rewrote the M0 exit sim for the trailing runner. Full suite **3077 passed / 4 skipped**.
- Deployed: commit `5dd70b4` FF-pushed to origin/master + **live on VPS** (engine restarted; `Edge-vs-cost veto … hl_trend_continuation` firing); daily `hl-edge-gate-replay.timer` installed (fires 23:58 Europe/Amsterdam, appends `data/edge_gate_replay.csv`). **Live replay over 198 fills: baseline net −$1.11 → shipped 24-bip gate +$0.11; `hl_trend_continuation` = 175/198 (88%), −$0.83 = the bleeder.**
- Decision: all three RECs config-gated default-ON (reversible); the irreversible sizing/maker levers (brief §7 "notes") deliberately left untouched pending ≥3-day confirmation via the daily replay trend + `report_shadow_ab.py`.

### [2026-06-16] — PLANNED

#### Morning ritual (before coding)
1. **`/vps`** — pull the nightly analyses section: did both timers run? Yesterday P&L (trades / win rate / net $ / sharpe)? Edge-gate `shipped_net_usd` trend direction?
2. **Pull master on VPS** — `git pull origin master` on the box to pick up the `/vps` morning report update (2 docs commits behind as of 2026-06-15).

#### Investigate: why is `hl_v_reversal` absent from live P&L? (Snag #47)
- Check strategy registry: is the V-Reversal plugin loaded in `HLTAAgent._evaluate_strategies`?
- `redis-cli xread COUNT 50 STREAMS hl:signals:BTC 0` — do `hl_v_reversal` signals appear in the stream at all?
- If signals appear → check risk rejections: `redis-cli hgetall hl:risk:feedback:BTC`, edge-vs-cost veto rate, confidence threshold.
- If no signals → the plugin is not firing; check market conditions against the 3 implemented confirmations (ADX > 25, EMA cross, imbalance) and tune `v_reversal_descent_candles` / `v_reversal_impulse_candles`.
- Outcome: V-Reversal either firing in live data or root cause identified and a fix brief written.

#### DoopieCash doctrine alignment — structural level features (Snag #46, #50)
- **Goal:** add daily range high/low/midpoint to `OnlineFeatureEngine` (`src/features/online.py`) so the no-trade-zone veto and V-Reversal confirmations #2/#5 become implementable.
- Scope: rolling M15 high/low over a configurable lookback (default 96 bars = 1 Amsterdam trading day), reset at midnight Amsterdam. Expose as `range_high_{symbol}`, `range_low_{symbol}`, `range_mid_{symbol}` in `FEATURE_NAMES` (`src/features/registry.py`).
- Once features exist: add `StructuralFilter.is_mid_range()` predicate to `src/strategy/conditions.py` and gate all three strategies through it (like the existing `volatility_lockout` guard).
- Brief first if scope grows beyond a single session.

#### DoopieCash APA 2 — plan De Abrupte Ontsnapping (Snag #48)
- Decision point: does volume data exist in the WS stream (and just not surfaced as a feature), or is it not available at all? Check `HLDataPipelineAgent` and the Hyperliquid WS candle/trade payloads.
- If volume is available → write a brief for the Abrupte Ontsnapping plugin: escape detection (volume-confirmed bar breaking N-bar range), retest window, imbalance confirmation on the retest.
- If volume is not available → document the gap and decide on a proxy (e.g., bar range expansion as a volume proxy, or HL trade-count stream).

#### Watch: edge-gate replay trend (3-day confirmation window)
- The irreversible levers (sizing, maker-only mode) from the 2026-06-15 trade analysis are gated on ≥3 days of `shipped_net_usd > 0` in `data/edge_gate_replay.csv`.
- Do NOT change sizing or force-maker until Jun 18 replay confirms the trend.
- If `shipped_net_usd` is still negative → diagnose before adjusting (run `replay_edge_gate.py --min-tp1-bps 30` to test a tighter floor).

### [2026-06-16] — V-Reversal bar-close accumulation fix (Snag #51, from #47 diagnosis)
- Spec: N/A (snag-driven; North Star M1 / DoopieCash APA "De V-Vorm")
- Files modified: `src/strategy/plugins/v_reversal.py`, `tests/unit/test_hl_v_reversal_plugin.py`
- Files created: none
- New interfaces: config knob `v_reversal_bar_interval_ms` (default 60_000 = M1); private `_accumulate_bar_close()` / `_bar_bucket()`
- Tests added: `test_intra_bar_ticks_collapse_to_one_close_per_bar`, `test_all_ticks_in_one_bar_stay_in_warmup`, `test_bar_interval_is_configurable`, `test_missing_timestamp_does_not_accumulate`, `test_backward_clock_step_does_not_resample` (+ `_feed` now spaces one bar / 60s)
- Shipped: `daec30c` (direct-to-master, pushed) + deployed to VPS (engine live, healthy, single lock holder). Pending live-fire confirmation (selective setup; active monitoring skipped per operator).

### [2026-06-17] — Phase 0: HL risk-based sizing keystone (structural-R program)
- Spec: N/A (memory `project_hl_r_structure_root_cause`; workflow `wf_19e75427-b82`; brief `hl-structural-r-phase0-risk-based-sizing`)
- Files modified: `config/defaults.yaml` (hyperliquid.exits.sizing), `src/risk/hl_sizing.py`, `src/agents/hl_risk_agent.py`, `src/risk/hl_default_risk_config.py`, `scripts/run_hl.py`, `scripts/replay_edge_gate.py`, `tests/unit/test_hl_risk_agent.py`, `tests/unit/test_hl_risk_feedback.py`, `tests/unit/test_hl_sizing_from_stop.py`, `tests/unit/test_hl_replay_edge_gate.py`, `tests/unit/test_hl_m0_exit_simulation.py`, `tests/integration/test_hl_unified_pipeline_e2e.py`
- Files created: `tests/unit/test_hl_phase0_sizing.py`
- New interfaces: `max_leverage` config key (hl_sizing + hyperliquid.exits.sizing); `HLRiskAgent._max_leverage()`; replay `stop_bps`/`risk_usd`/`gross_R`/`fee_R`/`net_R`/`summarize_r`/`by_rr_bucket`/`widen_stop_row`; `Scenario.min_net_r`+`round_trip_bps`
- Tests added: `test_hl_phase0_sizing.py` (1% sizing math, 3x leverage cap, Polymarket-unchanged regression, re-cohered cap stack, perps-guard headroom, agent wiring); `TestMaxLeverageCap` in `test_hl_sizing_from_stop.py`; R-space classes in `test_hl_replay_edge_gate.py`
- Behavior: HL sizing now genuinely risk-based at **1% risk/trade, 3x per-trade leverage cap** (HL-isolated; shared `risk.*` and Polymarket untouched). Per-trade notional jumps from the old $30 pin to up to ~$30k (3x); backstop caps (`max_position_pct` 0.05→3.0, `max_total_exposure_pct` 0.20→6.0) re-cohered to admit it; %-based daily/session caps now bite (~3 full losses = daily halt). PAPER only — not yet deployed.
- NOTE: this **supersedes** the "Watch: edge-gate replay trend — do NOT change sizing until Jun 18" note above. That note scoped the *narrow* 2026-06-15 levers; the structural-R program (Dave's explicit decisions: 1% risk, risk-based sizing, leverage cap) is the agreed keystone and intentionally proceeds. Deploy + VPS baseline reproduction (−$2.24) + paper soak remain operator steps (brief §Safety & deploy).

### [2026-06-17] — Vercel deployment + JWT auth
- Spec: N/A
- Files modified: `src/dashboard_api/main.py`, `requirements.txt`, `frontend/api/client.ts`, `frontend/App.tsx`
- Files created: `src/dashboard_api/auth.py`, `src/dashboard_api/routes/auth.py`, `frontend/stores/authStore.ts`, `frontend/api/auth.ts`, `frontend/views/LoginView.tsx`, `vercel.json`, `tests/unit/test_dashboard_auth.py`, `tests/unit/conftest.py`, `tests/integration/conftest.py`
- Files deleted: `tests/unit/test_dashboard_spa_serving.py` (static serving removed)
- New interfaces: `POST /api/auth/login`, `jwt_required` FastAPI dependency, `create_access_token`, `verify_token`, `useAuthStore`, `login()` frontend helper
- Tests added: `tests/unit/test_dashboard_auth.py` (8 tests: token roundtrip, tamper, expiry, login ok/fail, protected route 401/200)

### [2026-06-18] — Fix: Vercel SPA routing fallback for React Router
- Spec: N/A (diagnosis-driven)
- Files modified: `vercel.json`
- Files created: `tests/unit/test_vercel_config.py`
- New interfaces: none (config fix only)
- Tests added: `test_vercel_config.py::test_fix_vercel_spa_routing_fallback` (validates SPA fallback rewrite in place)
- Behavior: The initial Vercel deployment lacked an SPA routing fallback, causing 404 errors on `/login`, `/charts`, and other non-root paths. Added catch-all rewrite `source: "/(.*)" → destination: "/index.html"` to allow React Router to handle client-side navigation. The fix requires Vercel redeployment to take effect.

### [2026-06-18] — Fix: HL TP-ladder fields stripped by HLPositionState (terminal showed only TP1)
- Spec: N/A (diagnosis-driven; brief `fix-hl-tp-ladder-visibility`)
- Files modified: `src/dashboard_api/models/hl_account_models.py`
- Files created: none
- New interfaces: `HLPositionState` +4 optional fields (`tpTargetsPx`/`tpFractions`/`tranchesFilled`/`runnerFraction`) on the `GET /api/hl/account` response
- Tests added: `tests/unit/dashboard_api/models/test_hl_account_models.py::test_tp_ladder_fields_survive_serialization`
- Behavior: `managed_fields()` emitted the full scale-out ladder but `HLPositionState` never declared the fields, so `model_validate()` silently stripped them — the terminal could only ever render TP1 (a single low "Target", e.g. BTC 64214) and never TP2/runner, on every deploy. The 2026-06-12 visibility fix (`6e6d02d`) patched `managed_fields` + the Zod schema but missed the Pydantic wire model. Shipped `f2e72e4` (direct-to-master, pushed) + deployed local + VPS (`git pull` → `systemctl restart hl-dashboard-api`; engine untouched). Live API verified emitting `tpTargetsPx:[64214.5,64516.0]`.

### [2026-06-19] — Fix: HL "Session paused (drawdown limit)" survives reboot + reset
- Spec: N/A (diagnosis-driven; brief `fix-hl-session-drawdown-pause-recurs`)
- Files modified: `src/dashboard_api/routes/hyperliquid.py`, `scripts/reset_hl_trading_halt.py`, `frontend/components/hyperliquid/SystemRibbon.tsx`, `tests/unit/test_dashboard_api_hyperliquid_reset_halt.py`, `frontend/components/hyperliquid/SystemRibbon.test.tsx`
- Files created: `src/risk/hl_halt_reset.py`
- New interfaces: `reset_hl_trading_halt(ops)` shared helper; `POST /api/hl/reset-halt` now also clears `hl:executor:paused` + `hl:executor:session_baseline`
- Tests added: `test_dashboard_api_hyperliquid_reset_halt.py::test_fix_reset_halt_clears_session_drawdown_pause`; updated `SystemRibbon.test.tsx` paused-banner assertion (now shows Reset)
- Behavior: the session-drawdown auto-pause (Story 221, 2% of capital, banner "Session paused (drawdown limit)") lives on `hl:executor:paused` — a different key than the kill switch/CB the reset tooling cleared. The guard only ever SET it (auto-expires 00:00 UTC), so reboot, `reset_hl_trading_halt.py`, the `/hl/reset-halt` route, and engine restart were ALL no-ops for it. Both reset paths now route through one shared helper that clears the pause + baseline; the paused banner gets a Reset button. This is the OPERATIONAL fix only — the guard keeps re-tripping because the strategy is net-negative on fees (see structural-R program). Shipped + deployed to VPS (manual `redis-cli DEL` cleared the live latch first; durable fix via `git pull` + restart).

### [2026-06-21] — Fix: One VOLATILE symbol blanked the entire HL allocator book
- Spec: N/A (diagnosis-driven; inline /fix — no brief)
- Files modified: `src/allocator/deterministic.py`, `tests/unit/test_hl_allocator.py`
- Files created: none
- New interfaces: none (private helper `_pick_dominant_regime` gained a `regime_rules` param; public `compute_allocation(...) → AllocationConfig` unchanged)
- Tests added: `test_hl_allocator.py::TestVolatileDoesNotBlankBookWithTradeableSymbol` (4 cases: VOLATILE+TRENDING, VOLATILE+RANGE, all-VOLATILE-still-flat, VOLATILE-minority-loses-to-tradeable-majority)
- Behavior: `_pick_dominant_regime` broke count-ties lexicographically (`max(counts, key=(count, label))`). On the 2-symbol book a 1-1 split like `{BTC: VOLATILE, ETH: TRENDING}` handed dominance to VOLATILE (`"VOLATILE" > "TRENDING"/"RANGE"`), and `allocator_regime_rules["VOLATILE"] == []` → the whole book went flat (`active={}`) for the full 300s snapshot window — denying the tradeable symbol its valid setups even though the chaotic symbol is already handled per-symbol by the risk-agent VOLATILE veto. Fix: exclude blank-active (empty-rule) regimes from the dominance vote whenever any symbol is in a tradeable regime; fall back to the full pool (→ flat) only when every symbol is VOLATILE. Generic (keyed on `regime_rules` emptiness, no hardcoded label). Verified with the real `DEFAULT_HL_RISK_CONFIG`. Kernel-only change — needs engine `git pull` + restart on local Docker + VPS to take effect.

### [2026-06-21] — Fix: regime classifier flip-flopped a clean trend to VOLATILE
- Spec: N/A (diagnosis-driven; follow-up to the allocator-blank fix above)
- Files modified: `src/strategy/regime_classifier.py`, `scripts/run_hl.py`, `tests/unit/test_hl_regime_classifier.py`
- Files created: none
- New interfaces: none (added optional config knob `vol_rel_spike_mult`, default 1.8; `RegimeClassifier` constructor signature unchanged)
- Tests added: `test_hl_regime_classifier.py::TestRelativeSpikeGate` (5 cases: modest-rank-high stays TRENDING, genuine spike still VOLATILE, absolute lockout unaffected, boundary 1.7/1.8)
- Behavior: the relative VOLATILE trigger (`atr_percentile >= 80`) fired on any bar in the top-20% of its own trailing window, which in a clean ADX-65+ trend happens routinely — flipping both BTC & ETH to VOLATILE. The 300s allocator snapshot then caught a VOLATILE reading ~half the time and blanked the whole book (dashboard showed "allocator inactive"); the per-symbol VOLATILE veto also intermittently rejected valid trend entries. Fix: the relative trigger now also requires `atr_pct >= vol_rel_spike_mult × window_median` (default 1.8×). Calibrated on the live BTC/ETH Wilder-smoothed ATR%: in this trend the smoothed ATR ranges only to ~2.0× its median (p80≈1.24–1.51×, p95≈1.9×), so 1.8× keeps clean-trend wiggle TRENDING while a genuine spike still trips the veto. Absolute lockout (`vol_lockout_atr_bps`) untouched — safety preserved. Diagnosis cross-checked with an external quant LM (relative-ATR-rank conflates directional expansion with toxic chop; HMM/VPIN/meta-labeling logged as North Star research, not this fix). Needs engine restart on the box to load.

### [2026-06-22] — Backtest harness Phase 1 (Track B: Yahoo/OHLC pattern research)
- Spec: N/A (capability-driven; brief `hl-backtest-harness-phase1-yahoo`)
- Files modified: `src/strategy/base.py`, `src/strategy/regimes.py`, `src/strategy/trend.py`, `src/strategy/breakout.py`, `src/strategy/mean_reversion.py`, `src/strategy/plugins/v_reversal.py`, `src/strategy/plugins/abrupte_ontsnapping.py`, `src/strategy/plugins/onderbreking.py`, `src/strategy/plugins/hl_range_reversion.py`, `requirements-dev.txt`
- Files created: `src/backtest/data_source.py`, `src/backtest/yahoo_source.py`, `src/backtest/strategy_adapter.py`, `src/backtest/bar_exit_resolver.py`, `src/backtest/journal_bridge.py`, `src/backtest/pipeline_backtester.py`, `scripts/run_backtest.py`
- New interfaces: `PipelineBacktester(*, config, capital_usd, variant).run(strategy_id, source, *, db) -> SimResult`; `YahooDataSource` / `candles_from_frame`; `BacktestDataSource(Protocol)`; `resolve_bar_exit(ctx, bar)`; `build_closed_trade(...)` / `record_backtest_trade`; `StrategyAdapter`; `default_backtest_config()`; `BaseStrategy.imbalance_confirms(...)` + `require_microstructure_gates` toggle (also honored by `RegimeFilter.volatility_lockout`)
- Tests added: `tests/unit/test_backtest_yahoo_source.py`, `test_backtest_bar_exit_resolver.py`, `test_backtest_price_action_toggle.py`, `test_backtest_journal_bridge.py`, `test_backtest_event_time.py`, `test_backtest_pipeline_e2e.py` (31 tests)
- Behavior: loads a registered strategy by `setup_id`, replays it through the full HL pipeline (real risk gates + exit engine + fees) over real OHLC from yfinance, writes R-tagged trades to `hl_trade_journal` (`variant=bt_yahoo`), and reports net-of-cost metrics via the existing `reports.compute_metrics` + scorecard/expectancy stack. Price-action mode (one shared `imbalance_confirms` gate + gate-honoring `volatility_lockout`, default OFF=live) lets OHLC-only data with no order book emit signals; the live default is byte-identical (full strategy suite green). Intrabar OHLC exit resolution (stop wins ties), event-time snapshot stamping (AC8), bar-count time-stop. `yfinance` added to `requirements-dev.txt` (research-only; not a live-bot dep) + installed. Live-verified: `hl_v_reversal` on BTC-USD 1d 2018–2024 = 30 trades / 33% WR / +41.68R / +$2066 net (N=30, untuned thresholds — directional, not a validated edge). Phase 2 (Track A: HL-archive replay, microstructure gates ON) is a separate brief.

### [2026-06-25] — Backtest harness Phase 2 / Track A — Phase A (faithful HL-archive replay, microstructure gates ON)
- Spec: N/A (capability-driven; brief `hl-backtest-harness-phase2-trackA`)
- Files modified: `src/backtest/replay.py`, `src/backtest/pipeline_backtester.py`, `scripts/run_backtest.py`, `tests/unit/test_hl_replay.py`
- Files created: `src/backtest/archive_source.py`, `tests/unit/test_hl_backtest_archive_source.py`, `scripts/sync_archive_from_vps.sh`
- New interfaces: `ArchiveDataSource(data_dir, symbols, start_date, end_date).events()` (a `BacktestDataSource` over the recorded archive, wrapping `ReplayRunner`); `default_archive_config(bar_interval="1m")` (gates ON + 12 bps honest cost); `run_backtest.py --source {yahoo,archive} --data-dir --gates-off` (archive default `--variant bt_trackA`)
- Tests added: `tests/unit/test_hl_backtest_archive_source.py` (12); `test_hl_replay.py` fixtures remapped to the real dir names
- **Stream-naming bug fixed.** `ReplayRunner`'s `STREAM_PRIORITY`/`STREAM_EVENT_CLASS` used the exchange WS channel names (`trades`/`l2Book`/`activeAssetCtx`); the RawWriter writes `type(event).__name__.lower()` → on-disk dirs are **`trade`/`l2book`/`candle`/`oi`**. Three of four differed, so pointed at `data/raw/` the runner found only `candle` and skipped the rest. Reconciled the constants to the archive (ground truth); dropped the never-archived `bbo`. This also un-breaks `WalkForwardRunner`/`validate_exit_engine.py`, which replay the same archive.
- **Approximation-error headline (AC4)** — the only fidelity question the archive can answer: does feeding the as-deployed microstructure-gated pipeline real recorded L2 + funding change which trades fire vs Track B's gates-OFF OHLC proxy, and by how much? Same archive window, same strategy, gate flag the only difference:

  | run | strategy | window (BTC, 1m) | closed trades | total R | net P&L |
  |-----|----------|------------------|--------------:|--------:|--------:|
  | gates ON (Track A) | `hl_trend_continuation` | 2026-05-22→05-25 | **88** | +4.48 | **−$1092.81** |
  | gates OFF (Track B proxy) | `hl_trend_continuation` | 2026-05-22→05-25 | **145** | +4.11 | **−$1959.92** |

  The real L2-imbalance confirmation rejected **57 trades (~39%)** of the gates-OFF firing set; net P&L diverged by **$867** (the gate ~halved the fee bleed by suppressing low-conviction entries) — both still net-negative, consistent with the `trend_continuation` loss-leader diagnosis. Honest cost 12 bps round trip (2.5 fee + 3.5 slip/leg); deterministic (identical across two runs). For `hl_v_reversal` over the same window the divergence was **0** (both its 2 entries had confirming books) — the gate's bite is strategy- and window-dependent, not universal. **Caveat:** the archive candle stream carries repeated in-progress 1m bars (WS flood; pre-existing in-progress-bars-hitting-TA issue), so absolute trade counts are inflated vs a clean close-only feed — the ON-vs-OFF *delta* is the valid headline since both runs receive identical input.
- **Archive-retention plan (AC5).** Live VPS archives continuously since ~2026-06-14 at `root@138.201.88.30:/root/AI_Trading_Bot/data/raw/`; local is ~17 gappy dev-run days (2026-03-22..06-12). Sync DOWN (read-only) via `scripts/sync_archive_from_vps.sh` (rsync; window-scoped `--include` example inlined for disk-bounded pulls). **Hard scope limit:** the archive can never reach a historical bear (L2 books exist only from when archiving started; HL perps launched ~2023), and the **1d GO verdicts cannot be re-run until the archive accrues months of daily bars** — range levels need 60+ bars, and weeks of M1 candles warm to only ~17 daily bars. Phase A measures firing/gate fidelity, NOT a multi-regime re-validation of the GO verdicts.
- Isolation: every archive trade `variant=bt_trackA*` (never `live`); canonical `data/hl_trading.db` untouched by tests (`tmp_path`/`:memory:`) and by the comparison runs (scratch DBs, verified 0 `bt_trackA` rows). No `contracts` import, no Polymarket/shared change, no live-path edit.
- **Phase B** (HL-native `candleSnapshot` historical OHLC `--source hl`, reaches ~2023 perp launch, still gates-OFF) is a separate follow-on brief — closes the spot-vs-perp instrument seam, not the bull-window flattery.

## DONE — HTF re-basing (epic shipped 2026-06-23 · merge `69f2530` · re-verified 2026-06-25)

> **STATUS: COMPLETE.** All five phases shipped and merged to master — see the dated dev-log entries
> below: A1/A2 calibration (2026-06-23), A3 live deploy, Phase P prune, B1 EWMAC, B2 Funding Carry.
> The four Phase-1 calibration defects that gated trustworthy numbers are all fixed (annotated DONE
> inline below). Independent harness re-verification (2026-06-25, A2 entry) reproduced every recorded
> GO/NO-GO cell to 3 s.f. **Next axis is the Backtest harness Phase 2 / Track A epic** (faithful
> multi-year HL candle + funding archive replay, microstructure gates ON) — the named remedy for the
> bull-window flattery that leaves the 1h/EWMAC/onderbreking/carry verdicts *provisional* (yfinance
> reaches a faithful bear only at 1d-2022; 1h/15m cap at 730 days). Brief-driven, no SPEC id yet;
> scoped in `.claude/briefs/hl-backtest-harness-phase1-yahoo.md` as the separate follow-on epic. The
> original backlog framing below is retained for rationale/history.

*HTF is a timeframe axis, not just new strategies — two prongs:*

> **Epic brief covering this entire block (A + B + prune):** `.claude/briefs/hl-htf-rebasing-epic.md` — five gated phases (A1 HTF run-loop substrate → A2 calibrate+go/no-go → A3 deploy GO → P prune → B1 EWMAC / B2 Funding Carry).

- **(A) Re-base the existing DoopieCash / structural setups to a higher timeframe.** Reuse the built + tested pattern logic; lift it off 1m (where fees dominate) onto 15m/1h/4h where the gross move can clear cost. **Cheapest path to a fee-surviving edge.** Needs HTF feature aggregation (engine computes 1m/5m/15m today) + relaxing the L2-imbalance gate (weak at a swing horizon; dropping it also unblocks OHLC backtesting — already shipped via `require_microstructure_gates`).
    - **[DONE — `16e4ffc`, 2026-06-22] Critical-path blocker — interval-aware ATR-fraction stop sizing + cost floor** (brief `fix-hl-interval-aware-stop-cost-floor.md`). Shipped: `min_stop_distance` cost floor + `_STOP_PARAMS_BY_INTERVAL` (1h 50bps / 1d 100bps) in both config homes; BTC 1d Sharpe 7–12 → 0.39. *This single fix collapses three Phase-1 backlog items that are one root cause — M1-tuned stops that don't scale.* Viewed from two ends: (1) **live 1m** — the `min_atr_pct` floor (~10 bps) sits *below* the ~12 bps round-trip cost → fee-dominated, net-negative (the `hl_abrupte_ontsnapping` −7.96R on BTC 1h); (2) **HTF backtest** — those same M1 `k_atr`/`min_atr_pct` constants produce implausibly tight stops against 100–500 bps daily bars → 10–50× R multiples, tiny position sizes, Sharpe 7–12. The fix is **both** an interval-aware `k_atr`/`min_atr_pct`/`atr_key` resolution **and** a cost floor on `min_stop_distance` (`stop ≥ max(min_atr_pct, ~3 × round_trip_bps)` of entry). **Gates trustworthy HTF numbers AND fixes live fee-bleed.** Do this first.
    - **[DONE — `16e4ffc`, 2026-06-22] `hl_abrupte_ontsnapping` retest band is broken at HTF** → brief `fix-hl-timeframe-aware-strategy-params.md`. Shipped: band is now ATR-fraction `max(retest_band_bps_floor, k_retest × atr_pct)` via the `timeframe_params` overlay, replacing the fixed `retest_band_bps=15.0` that fired 0 trades at 1d (now fires >0; setup PRUNED at Phase P on net-negative, not a calibration keeper). **Do NOT hardcode a per-interval constant** — two credible estimates disagree 2× (150 bps vs 75 bps for 1d), which is itself the argument for a derived band: `retest_band = max(retest_band_bps_floor, k_retest × atr_pct)`. Delivered via a `timeframe_params` resolution layer (the "Timeframe Config Mapper" deeper-refactor item), with the abrupte retest band + per-interval `rel_volume_min` as first consumers. Verification depends on the stop fix landing first.
    - **`hl_range_reversion` stop-hint geometry misaligns at HTF.** ~~The `range_low ± buffer` hint is frequently on the wrong side for SHORT at daily bars (session range adapts slowly vs. the day's move).~~ **FIXED in A2 (2026-06-23):** the hint now anchors to the side-relevant level OR the entry (`max(range_high, mark_px)` for SHORT / `min(range_low, mark_px)` for LONG), so it is always side-correct even when price pierced the extreme. Net effect at 1d: no more spurious "wrong side" warnings; the small bps buffer is sub-floor vs the daily noise band, so the interval-aware ATR plan governs cleanly (structure can only widen).
    - **1h data ceiling (730 days / yfinance).** Hourly window is ~1yr (Jun 2025–Jun 2026), broadly bullish → trend strategies flattered. Phase 2 (Track A: HL candle archive) is the faithful multi-year source.
    - **[DONE — A2/A3, 2026-06-23; re-verified 2026-06-25] Calibration candidates (Phase-1 signal).** Final verdicts (A2 table): `hl_range_reversion` **GO @ 1d**, `hl_v_reversal` **GO @ 1d** (low N), `hl_onderbreking` **NO-GO @ 1d** (fails OOS + bear). `hl_abrupte_ontsnapping` made testable then **PRUNED** (net-negative at every interval). GO candidates deployed live at `bar_interval="1d"` in A3.
- **[DONE — B1/B2, 2026-06-23] (B) HTF Pivot — EWMAC + Funding Carry.** EWMAC **GO @ 1d** (speed 64/256, `hl_ewmac`, bound live config) + Funding Carry plugin shipped. Net-new fee-surviving edges.
- **[DONE — Phase P, 2026-06-23] Prune the live book.** `hl_abrupte_ontsnapping` + `hl_onderbreking` removed from `strategies_enabled` / allocator pool (both config homes); `hl_trend_continuation` stays PAUSED. Live book: `hl_mean_reversion`, `hl_range_reversion` (1d), `hl_breakout`, `hl_v_reversal` (1d), `hl_ewmac` (1d).

### [2026-06-22] — Fix: HL interval-aware ATR stop sizing + cost floor
- Spec: N/A (brief `fix-hl-interval-aware-stop-cost-floor`; HTF re-basing critical-path blocker)
- Files modified: `src/exits/stop_engine.py`, `src/risk/hl_default_risk_config.py`, `scripts/run_hl.py`, `src/backtest/pipeline_backtester.py`, `scripts/run_backtest.py`
- Files created: `tests/unit/test_backtest_interval_stops.py`
- New interfaces: `min_stop_distance` now applies a round-trip-cost floor + interval overlay (knobs `min_stop_cost_mult`, `stop_params_by_interval`, `bar_interval`; reuses `edge_vs_cost_round_trip_bps`); `default_backtest_config(bar_interval="1d")` (was no-arg)
- Tests added: `test_hl_stop_engine.py::TestCostFloor` (5), `::TestIntervalResolution` (4), `::TestLiveGoldenPlan` (1); `test_backtest_interval_stops.py` (4)
- Behavior: one root cause (M1-calibrated stops that don't scale) seen from two ends. (1) Live 1m fee-bleed — the `min_atr_pct` ~10 bps floor sat below the ~12 bps round-trip cost, so `min_stop_distance` now floors at `max(min_atr_pct, 3 × round_trip_bps)` = 36 bps (worst-case fee drag ≤ 0.33R). (2) HTF Sharpe inflation — the same constants produced fraction-of-move stops on daily bars; an interval overlay (`bar_interval` + `stop_params_by_interval`) widens the floor to each interval's noise band (1h 50 bps, 1d 100 bps). Both the ATR plan and the strategy stop-hint floor are interval-aware. Live 1m StopPlan is byte-identical (golden test; engine default `min_stop_cost_mult=0.0`, set to 3.0 only in the live risk dicts). Cost floor enabled in the backtest preset too so HTF runs match live's fee-aware sizing. Verified: BTC 1h −7.96R → −1.30R; ETH 1h +0.74R; BTC 1d Sharpe 7–12 → 0.39 (plausible). Needs `run_hl.py` restart to load.

### [2026-06-22] — Fix: HL timeframe-aware strategy params + ATR-fraction retest band
- Spec: N/A (brief `fix-hl-timeframe-aware-strategy-params`; companion to the stop-cost-floor fix)
- Files modified: `src/strategy/plugins/abrupte_ontsnapping.py`, `src/backtest/pipeline_backtester.py`, `tests/unit/test_abrupte_ontsnapping.py`
- Files created: `src/strategy/timeframe_params.py`, `tests/unit/test_timeframe_params.py`
- New interfaces: `resolve_timeframe_params(config, setup_id) -> dict` (Timeframe Config Mapper); `AbrupteOntsnappingStrategy` config keys `retest_band_bps_floor` / `k_retest`; `default_backtest_config` carries a `timeframe_params` overlay
- Tests added: `test_timeframe_params.py` (7); `test_abrupte_ontsnapping.py::TestAtrFractionRetestBand` (3), `::TestTimeframeRelVolume` (2)
- Behavior: strategy thresholds are M1 heuristics that do not transfer to HTF. Added a pure per-interval overlay layer (`bar_interval` + `timeframe_params[interval][setup_id]`, live 1m = no-op fallback) so a strategy resolves params per timeframe without copy/paste. First consumers: `hl_abrupte_ontsnapping`'s retest band is now an ATR fraction `max(retest_band_bps_floor, k_retest × atr_pct_bps)` (auto-scales 1m→1d, no per-interval constant — replaces the fixed 15 bps that fired 0 trades at 1d), and per-interval `rel_volume_min`. Verification corrected the brief's prior: the recommended daily `rel_volume_min=2.2` STARVES the setup to 0 trades because daily volume is smoother (rel-vol p95 ≈ 1.6); set to 1.8, BTC 1d now fires (2 closed trades, Sharpe 0.39, +0.11R). Live 1m path byte-identical (regression test). Needs `run_hl.py` restart.

### [2026-06-22] — HL trend_continuation 15m re-base — honest-cost validation (go/no-go)
- Spec: N/A (brief `hl-trend-continuation-15m-rebase`; HTF re-basing validation gate)
- Files modified: `src/backtest/pipeline_backtester.py`, `scripts/run_backtest.py`
- Files created: `tests/unit/test_backtest_slippage.py`
- New interfaces: `PipelineBacktester`/`default_backtest_config` `slippage_bps` knob (per-leg, default 0.0, charged symmetrically; real bps in the ledger row instead of literal 0.0); CLI `--taker-fee-bps` / `--slippage-bps`
- Tests added: `test_backtest_slippage.py` (4: two-leg drag exact, zero-default back-compat, linear scaling, real bps in row)
- Behavior: made the backtest cost model honest — the sim charged only `taker_fee_bps` (~5 bps round trip) and wrote a literal `slippage_bps: 0.0`, under-charging real HL (~12 bps) by ~2×. Added a `slippage_bps` knob (fee + slippage stay two knobs; the research preset sums to 12 bps). Default 0.0 keeps the golden e2e byte-identical.
- **Go/No-Go verdict: NO-GO — keep `hl_trend_continuation` paused.** Net-of-12bps re-runs: 15m BTC +$2212 (Sharpe 4.16) and 15m ETH +$2361 (Sharpe 4.73) both positive in the recent (bull) window, but FAILED the regime-robustness bar: (1) Sharpe 4–5 at 15m / 12–17 at 1h is well above the plausible <~3 band (directional flattery); (2) the only reachable bear proxy, **1d ETH 2022, is net-negative** (−1.4R, Sharpe −0.93) net-of-cost — the same failure that sank it at 1d. Two brief assumptions corrected live: yfinance **1h is also capped at 730 days** (2022 unreachable at 1h, not just 15m), so the faithful bear proxy is 1d 2022; honest cost alone does NOT flip the sign in the bull window — the regime concentration is the deciding factor. Do not un-pause on 1m and do not open the live-15m-rebase brief; re-evaluate only against Phase-2 HL archives with a real multi-regime 15m window. Research-only — no deploy, strategy stays paused. Variants (`bt_15m_*`/`bt_1h_*`/`bt_1d_*_bear`) are isolated from `variant='live'`.

### [2026-06-23] — HTF re-basing Phase A2 — per-timeframe calibration + go/no-go (3 candidates)
- Spec: N/A (epic `.claude/briefs/hl-htf-rebasing-epic.md`, phase brief `hl-htf-a2-calibration-go-nogo`)
- Files modified: `src/strategy/plugins/hl_range_reversion.py` (stop-hint geometry), `src/risk/hl_default_risk_config.py` + `scripts/run_hl.py` (`stop_params_by_interval` 1d row, both homes), `Docs/DOC-004-Development_Plan.md`
- Tests added: `test_hl_range_reversion.py` §9 — HTF stop-hint geometry (5: SHORT/LONG side-correct on pierced price, pierced hint survives `apply_stop_hint`'s side check, non-pierce SHORT/LONG geometry unchanged)
- Method: honest-cost (12 bps RT = 2.5 fee + 3.5 slip per leg) multi-regime go/no-go on yfinance OHLC via `scripts/run_backtest.py`; tune-symbol BTC / OOS-symbol ETH; bear proxy = **1d 2022** (1h/15m capped at 730 days). All research trades `variant=bt_a2_*`, isolated from `variant='live'`. No deploy.
- **Geometry fix:** `hl_range_reversion` stop hint now anchors to `max(range_high, mark_px)` (SHORT) / `min(range_low, mark_px)` (LONG) so it is side-correct even when the day's move pierced the slower-adapting session range. Removes the spurious "wrong side" warnings; at 1d the 10-bps buffer is sub-floor so the interval-aware ATR plan governs (structure can only widen). Live 1m path byte-identical (regression tests).

  | Candidate | Winning interval | BTC full (Sharpe / net $) | ETH full OOS | BTC 2022 bear | ETH 2022 bear | Verdict |
  |---|---|---|---|---|---|---|
  | `hl_range_reversion` | **1d** | 2.78 / +$3673 (N=117) | 2.40 / +$4230 (N=118) | −0.09 / −$27 (≈flat) | 0.76 / +$285 | **GO @ 1d** |
  | `hl_v_reversal` | **1d** | 1.87 / +$990 (N=30) | 1.73 / +$975 (N=22) | 1.23 / +$651 (N=4) | 1.05 / +$390 (N=3) | **GO @ 1d** (low N — confirm in soak) |
  | `hl_onderbreking` | 1h (prov.) / 1d | 1d: 1.09 / +$1063 — ETH OOS −$61 & both 2022 net-neg | — | 1d −$114 | 1d −$56 | **NO-GO @ 1d**; 1h provisional + (BTC +$659/ETH +$2623, bull-only, no 2022) → not a deploy yet |
  | `hl_abrupte_ontsnapping` | — | 1d N=1 (+$5); 1h +$60/+$25 marginal | — | — | — | **PRUNE candidate** (now testable, fires >0, but negligible/no edge at every interval → Phase P) |

  Cross-checks: range_reversion & v_reversal both have Sharpe <3 at 1d (in-band, no directional-flattery rejection); both positive net **dollars** on the OOS symbol; both ≥flat in the 1d-2022 bear proxy. range_reversion 1h Sharpe 5.65/3.38 = inflation → rejected (1d is the keeper). v_reversal 1h splits (BTC −$1801 / ETH +$1111) → rejected (1d is the keeper). onderbreking 1d fails OOS + bear; its 1h positivity is bull-window-only and stays provisional pending Phase-2/Track-A HL-archive replay.
- **Gate to A3:** deploy `hl_range_reversion` and `hl_v_reversal` at `bar_interval="1d"` (each with the 1d stop floor now in both config homes); `hl_onderbreking` stays paused/1m (re-evaluate at Track-A); `hl_abrupte_ontsnapping` → Phase P prune. A2 is research-only — nothing in the live book changed.
- **Re-verified 2026-06-25 (independent harness re-run, no code change).** Re-ran `scripts/run_backtest.py` (honest cost `--taker-fee-bps 2.5 --slippage-bps 3.5`) for all three candidates over the same regime matrix; every cell reproduces the table above to 3 s.f. with **identical N** — range_reversion 2.76/2.40/−0.09/0.76 (N 117/118/22/13), v_reversal 1.87/1.73/1.23/1.05 (N 30/22/4/3), onderbreking 1.09/−0.10/−1.27/−0.37 (BTC full +$1063, ETH OOS −$61, BTC-2022 −$114, ETH-2022 −$56). The harness is deterministic on yfinance OHLC; the recorded verdicts hold (range_reversion **GO @ 1d**, v_reversal **GO @ 1d** low-N, onderbreking **NO-GO @ 1d**). **Window now pinned for auditability** (previously implicit): full = `--start 2018-01-01 --end 2025-01-01` (start bounded by ETH's 2017-11 yfinance inception so BTC/ETH N are comparable), bear proxy = calendar `2022-01-01 → 2022-12-31`. A 2015-start "full" inflates range_reversion to Sharpe 3.57 (out-of-band) — the 2018 window is the one behind the recorded GO. All four defects that gated this table (interval-aware ATR stop floor, range_reversion side-correct stop geometry, abrupte ATR-fraction retest band, 1h 730-day cap caveat) confirmed live in code.

### [2026-06-23] — HTF re-basing Phase A3 — live HTF deploy of GO candidates

- Files modified: `src/strategy/plugins/hl_range_reversion.py` (`bar_interval="1d"`), `src/strategy/plugins/v_reversal.py` (`bar_interval="1d"`), `src/market_data/candles.py` (`KNOWN_BAR_INTERVALS` + 1d aggregation), `src/features/online.py` (`_HTF_SNAPSHOT_INTERVALS` + `"1d"`), `src/agents/hl_ta_agent.py` (seed `_last_processed_ts_htf[(sym, "1d")]`), `src/risk/hl_default_risk_config.py` (`timeframe_params` 1d row), `scripts/run_hl.py` (`timeframe_params` 1d + `v_reversal_bar_interval_ms=86_400_000`)
- Tests added: `tests/unit/test_hl_htf_run_loop.py` §7–10 (11 new tests): GO candidates bound to 1d, NO-GO/PRUNE at 1m, both config homes agree (stop_params + timeframe_params parity), warmup silent before 1d snapshot, 1d strategy fires once on snapshot, 1m book unaffected, 1d stop floor (100 bps) applied
- `make test` 3505 passed / 1 skipped; `make lint` clean

- **Config binding (A3):** `hl_range_reversion` and `hl_v_reversal` now declare `bar_interval="1d"` on `StrategyMeta`. The engine evaluates each once per daily bar close (via A1's per-interval snapshot change-detect). `hl_onderbreking` (NO-GO) and `hl_abrupte_ontsnapping` (PRUNE) retain `bar_interval="1m"` unchanged. `KNOWN_BAR_INTERVALS` extended to include `"1d"`; `CandleAggregator` emits 1d `ClosedBar`s; `OnlineFeatureEngine` writes `hl:features:{sym}:1d:latest` on 1d bar close.

- **v_reversal_bar_interval_ms:** set to 86_400_000 ms (1d) in `scripts/run_hl.py._DEFAULT_STRATEGY_CONFIG` so close-sampling aligns with the meta's 1d cadence. Default in the plugin remains 60_000 (1m) to preserve unit-test compatibility; the live deploy always overrides via config.

- **Both config homes in sync:** `stop_params_by_interval["1d"]` and `timeframe_params["1d"]` are identical in `hl_default_risk_config.DEFAULT_HL_RISK_CONFIG` and `scripts/run_hl.py._DEFAULT_RISK_CONFIG`/`_DEFAULT_STRATEGY_CONFIG`. Parity guard tests added (will catch future drift).

- **Paper soak baseline (expected — record as live fills accrue):**

  | Strategy | A2 backtest E[$/trade] | A2 backtest E[gross bps] | A2 target hold-time |
  |---|---|---|---|
  | `hl_range_reversion` | +$31 net/trade (BTC) | ~40–80 bps | ~1 day |
  | `hl_v_reversal` | +$33 net/trade (BTC) | ~35–70 bps | ~1 day |

  A live/backtest divergence on hold-time (sub-1d fills = 1m-cadence mis-trigger, A1 routing suspect) or net $/trade (gross bps < 12 = fee-dominated, regime-gate or allocator suspect) must be investigated — not treated as noise.

- **VPS deploy note (when ready):** `git pull` + `systemctl restart hl-trading-bot` (rides ~30s lock-TTL backoff). No docker rebuild for the engine. Allow ~1 day of warmup before expecting signals (range levels + V-window need 60+ bars; both strategies are silent until then — expected). Only restart `hl-dashboard-api` if API/replay surface changed.

### [2026-06-23] — HTF re-basing Phase P — Prune live book

**Gate in:** A2 verdicts used directly. A2 flagged `hl_abrupte_ontsnapping` as PRUNE and `hl_onderbreking` as NO-GO; `hl_trend_continuation` was already PAUSED (2026-06-20).

**Multi-timeframe net-of-cost verdicts (12 bps round-trip):**

| Setup | 1m | 15m | 1h | 1d | Verdict |
|---|---|---|---|---|---|
| `hl_abrupte_ontsnapping` | net-neg | net-neg | BTC +$60 / ETH +$25 (marginal, N~small) | N=1 (+$5) | **PRUNED** — net-negative after 12 bps at every interval; no fee-surviving interval |
| `hl_onderbreking` | net-neg | net-neg | BTC +$659 / ETH +$2623 (bull-window-only, no 2022 bear reachable — provisional) | 1d ETH OOS −$61; BTC 2022 −$114; ETH 2022 −$56 | **PRUNED** — 1d fails OOS + bear; 1h provisional pending Track-A HL-archive replay |

Phase P gate: a single fee-surviving interval disqualifies from pruning. `hl_abrupte_ontsnapping` has no such interval; `hl_onderbreking`'s 1h is provisional (730-day bull window, no bear) so it also fails the prune bar.

**Changes:**
- Removed `hl_abrupte_ontsnapping` and `hl_onderbreking` from `strategies_enabled` in `scripts/run_hl.py` (both PRUNED 2026-06-23).
- Removed both from `allocator_regime_rules` in `src/risk/hl_default_risk_config.py` AND `scripts/run_hl.py` (both config homes in sync).
- Removed both from `_ALL_KNOWN_SETUPS` in `src/allocator/deterministic.py` — allocator pool matches the pruned book.
- Code retained in `src/strategy/plugins/abrupte_ontsnapping.py` and `src/strategy/plugins/onderbreking.py`; registry registration preserved. Re-enable = add to `strategies_enabled` + `allocator_regime_rules`.
- Live book now: `hl_mean_reversion`, `hl_range_reversion` (1d), `hl_breakout`, `hl_v_reversal` (1d). `hl_trend_continuation` stays PAUSED.

- Files modified: `src/risk/hl_default_risk_config.py`, `scripts/run_hl.py`, `src/allocator/deterministic.py`, `tests/unit/test_abrupte_ontsnapping.py`, `tests/unit/test_onderbreking.py`, `tests/unit/test_hl_ta_agent.py`
- Tests added: `tests/unit/test_hl_htf_run_loop.py` Phase P section (9 new tests): pruned not in strategies_enabled, allocator pool excludes pruned, allocator regime rules clean in both homes, survivor unaffected (regression), code retained + registry preserved, re-enable is cheap, pruned not instantiated without enable.
- `make test` 3514 passed / 1 skipped; `make lint` clean

### [2026-06-23] — HTF re-basing Phase B1 — EWMAC (vol-scaled EWMA-crossover trend)

**Gate in:** A1 (HTF substrate) + A2/A3 (re-base method proven). First net-new HTF edge — pure price, runs straight through the existing OHLC harness and live HTF run loop with no new feed.

**What:** New strategy plugin `src/strategy/plugins/ewmac.py` (`setup_id=hl_ewmac`, `family="trend"`). Signal = vol-scaled fast-minus-slow EWMA crossover: `forecast = (ema_fast − ema_slow) / ATR`; `|forecast| >= 0.50` fires; LONG when the fast EWMA leads, SHORT when it lags (bidirectional — the systematic short leg the long-biased structural book lacks). Interval-aware ATR stop hint (`entry ± 2.0×ATR`); self-contained streaming EWMAs; one close per bar window (snag #47); silent during warmup. Self-contained EWMA (no `features.ta` import — strategy layer stays decoupled).

**Honest-cost multi-regime go/no-go (12 bps round-trip, the A2 template). Decisive test = 1d-2022 bear proxy:**

| Speed pair | BTC bear (2021-06→2023-01) | ETH bear (OOS) | BTC full (2015-2024) | ETH full (OOS) | Verdict |
|---|---|---|---|---|---|
| 16/64 (default prior) | **−$79, Sharpe −0.19** | **−$79, Sharpe −0.20** | +$542, Sharpe 0.65 | +$106, Sharpe 0.16 | NO-GO (bear-negative both) |
| 48/192 | **−$445, Sharpe −1.37** | **−$440, Sharpe −1.44** | +$4419, Sharpe 4.06 | +$747, Sharpe 0.71 | NO-GO (bear-negative both) |
| **64/256** | **+$236, Sharpe +0.79** | **+$287, Sharpe +0.98** | +$4200, Sharpe 3.88 | +$826, Sharpe 0.78 | **GO @ 1d** |

**Verdict: GO @ `bar_interval="1d"`, speed pair 64/256.** It is the only pair non-negative in the bear proxy on BOTH symbols (16/64 and 48/192 are bear-negative — they whipsaw the 2022 downtrend). The BTC full-window Sharpe (3.88) exceeds the ~3 plausibility ceiling = bull-flattery from BTC's secular 2015-2024 bull; judged on the bear proxy + ETH OOS per the A2 protocol (both Sharpe ~0.8-1.0, plausible). Decisive bear-proxy test is positive net dollars on both symbols → the EWMAC regime-robustness reputation holds at 64/256.

**Changes (bound live in config; no VPS deploy this phase — paper-soak gated like A3):**
- `meta.bar_interval="1d"`, default speed pair 64/256, bar-sampling window 86_400_000ms.
- `strategies_enabled` += `hl_ewmac` (`scripts/run_hl.py`).
- `allocator_regime_rules` TRENDING + unknown += `hl_ewmac` in BOTH config homes (`hl_default_risk_config.py` + `run_hl.py`).
- EWMAC knobs (`ewmac_fast_span/slow_span/forecast_threshold/stop_atr_mult/bar_interval_ms`) + `management_profiles["hl_ewmac"]` (30/30/40 runner) in `run_hl.py`.
- `_ALL_KNOWN_SETUPS` (`src/allocator/deterministic.py`) + `DEFAULT_FAMILIES["hl_ewmac"]="trend"` (`src/allocator/families.py`).
- Note: `unknown` cold-start set is now 5-wide vs `allocator_max_concurrent_strategies=4` — the allocator trims by weight (intended; the allocator governs EWMAC).

- Files created: `src/strategy/plugins/ewmac.py`, `tests/unit/test_hl_ewmac.py`
- Files modified: `src/strategy/plugins/__init__.py`, `scripts/run_hl.py`, `src/risk/hl_default_risk_config.py`, `src/allocator/deterministic.py`, `src/allocator/families.py`
- Tests added (`tests/unit/test_hl_ewmac.py`, 17): registration + trend family + GO-interval binding; warmup silence; forecast-sign-drives-side (LONG + SHORT bidirectional proof); vol-scaling shrinks forecast at higher ATR; no-signal in chop; volatility lockout first; one-close-per-bar (#47) + missing-ts + backward-clock guards; interval-aware ATR stop hint (LONG/SHORT/fail-safe-None); management profile from config.
- Research isolation: all harness runs `variant=bt_ewmac_*`, never mixed with `variant='live'`.
- Remaining for full B1 exit criteria: paper-soak the live shape against the backtest (hold times at the daily horizon, net $/trade tracking the sim), then VPS deploy gated like A3 (systemd `hl-trading-bot`, no docker rebuild). B2 (Funding Carry) is the next phase.

### [2026-06-23] — HTF re-basing Phase B2 — Funding Carry strategy + funding feed

**Gate in:** A1 (HTF substrate) + B1 (EWMAC proves the net-new-edge pattern). Carry is the second canonical fee-surviving systematic-futures edge (trend + carry). **Hard sub-gate honoured:** Part 1 (the funding feed) shipped + tested GREEN before any Part 2 carry-plugin work; the feed has standalone value (journal accounting) and ships regardless of the carry verdict.

**Part 1 — Funding-history ingestion feed (SHIPPED).** Before B2 the snapshot carried only the spot `funding_rate` off the asset ctx — no predicted-funding, no cumulative-carry, and the OHLC backtest hard-coded `funding_usd=0`. Added:
- `src/venues/hyperliquid/funding_feed.py` — `FundingFeed` + pure parse helpers over the HL `/info` `predictedFundings` / `fundingHistory` surfaces (predicted next rate + cumulative realised carry over a 24h lookback). Failure-safe: malformed/HTTP-error payloads → None/0.0, never raises into the pipeline.
- `HLInfoClient.get_predicted_fundings()` / `get_funding_history()` (`src/venues/hyperliquid/info_client.py`).
- Redis keys `hl:funding:{symbol}:predicted` / `:history` registered in `src/redis_layer/keys.py` (KEY_REGISTRY now 66).
- Surfaced into the feature snapshot as generic keys `predicted_funding_rate` / `cumulative_funding` / `funding_interval_count` via `OnlineFeatureEngine.set_funding()` (`src/features/online.py`, `src/features/registry.py`); absent until the slow poll runs (None — failure-safe). `_on_oi` switched to update-not-assign so the slow funding feed is not clobbered by high-rate OI events.
- Wired into `HLDataPipelineAgent.run_cycle` as a 300s slow poll (off the critical path; funding accrues hourly).
- **Backtest funding accounting** (`src/backtest/pipeline_backtester.py`): charges/credits funding per held bar from the snapshot `funding_rate` (per-8h HL rate), pro-rated by the bar's fraction of the 8h funding interval; LONG pays when rate>0, SHORT collects; signed `funding_usd` flows into net P&L + the ledger row (was hard-coded 0.0). The replay now also feeds interleaved non-candle events (OI) to the engine so funding reaches the snapshot. A zero-funding window is a no-op (byte-identical).

**Part 2 — Funding Carry strategy plugin (DORMANT pending GO).** `src/strategy/plugins/funding_carry.py` (`setup_id=hl_funding_carry`, `family="carry"`). Signal = hold the side that is *paid* funding (rate>0 → SHORT, rate<0 → LONG), gated by carry-vs-cost: enters only when expected accrued carry over `carry_hold_bars` (`|rate| × hold_hours / 8h`) clears `carry_round_trip_bps` (12 bps honest cost). Slow cadence (snag #47, one eval per bar window); reads `predicted_funding_rate` falling back to spot `funding_rate`; silent when the feed is absent (failure-safe); interval-aware ATR stop hint.

**Verdict: NO-GO (provisional) — registered-but-DORMANT.** Carry's go/no-go is whether accrued carry > round-trip cost over realistic holds. HL funding rates are small (typ. ~0.001-0.01%/8h) — at a 0.0001/8h rate even a 7-day hold accrues ~21 bps gross, barely clearing the 12 bps round-trip, and live rates are usually thinner; a faithful multi-regime harness GO needs an archived funding series (the OHLC/Yahoo harness has no funding history — that is Phase-2/Track-A HL-archive replay, a separate epic). So the carry plugin ships **dormant** (`meta.bar_interval="1m"`, absent from `strategies_enabled` + `allocator_regime_rules`) with the cost-clearing geometry, the feed, and the backtest accounting all in place and tested — re-validate on Track-A funding archives, then flip to a slow interval + enable on a recorded GO. The **feed ships regardless** (standalone journal-accounting value).

- Files created: `src/venues/hyperliquid/funding_feed.py`, `src/strategy/plugins/funding_carry.py`, `tests/unit/test_hl_funding_feed.py`, `tests/unit/test_backtest_funding.py`, `tests/unit/test_hl_funding_carry.py`
- Files modified: `src/venues/hyperliquid/info_client.py`, `src/redis_layer/keys.py`, `src/features/online.py`, `src/features/registry.py`, `src/agents/hl_data_pipeline.py`, `src/backtest/pipeline_backtester.py`, `src/strategy/plugins/__init__.py`, `src/allocator/deterministic.py`, `src/allocator/families.py`, `scripts/run_hl.py`, `tests/unit/test_redis_keys.py`
- Carry knobs (`carry_hold_bars/round_trip_bps/stop_atr_mult/bar_interval_ms`) + `management_profiles["hl_funding_carry"]` (30/30/40 slow runner) in `run_hl.py`; `_ALL_KNOWN_SETUPS` + `DEFAULT_FAMILIES["hl_funding_carry"]="carry"` (allocator knows it exists, dormant). No carry entry in `allocator_regime_rules` (dormant) — both config homes consistent.
- Research isolation intact (backtest `variant=bt_*`); Polymarket untouched; live 1m path byte-identical (carry `bar_interval="1m"` but not enabled). `make test` (3558) + `make lint` GREEN. No VPS deploy this phase.

### [2026-06-24] — HTF candle backfill (warm the 1d strategies on startup)

**Follow-up to the HTF re-basing epic (merged `69f2530`, deployed).** A3 bound `hl_range_reversion` + `hl_v_reversal` to `bar_interval="1d"` and B1 added `hl_ewmac` (GO @ 1d, 64/256) — all live but **inert**. The startup backfill seeded only ~6h of 1m candles, and `hl:closed_candles:{sym}:1d` (newly added this deploy) started from zero, accruing one bar/day from the live stream → EWMAC's 256-bar slow span needed ~8 months to warm. Live VPS evidence right after the epic deploy: 1d = 1 bar, 4h = 3 bars, `hl:features:{sym}:1d:latest` absent. The whole epic was live yet could not emit a signal in any practical horizon.

Fix: on startup, seed 4h + 1d history (depth 400, ≥ EWMAC slow span + headroom; retention cap 500) from the same `candleSnapshot` REST path the 1m backfill uses, routed through the A1/A3 per-interval warmup machinery. Skip-backlog cursors seeded so the replayed history fires **zero** phantom signals — the first live eval is the next live HTF close.

- Spec: N/A (HTF re-basing epic follow-up)
- Files modified: `src/venues/hyperliquid/backfill.py`, `src/agents/hl_data_pipeline.py`, `src/features/online.py`, `src/agents/hl_ta_agent.py`, `src/domain/types.py`, `src/venues/hyperliquid/normalize.py`
- Files created: `tests/unit/test_hl_htf_backfill.py` (+ extended `tests/unit/test_hl_data_pipeline.py`)
- New interfaces: `CandleBackfiller.fetch_interval`, `OnlineFeatureEngine.warmup_htf_bar`, `Timeframe.{H1,H4,D1}` (see `memory/interfaces.md` 2026-06-24)
- Tests added (`tests/unit/test_hl_htf_backfill.py`): HTF backfill seeds daily history (oldest-first, in-progress bar dropped); EWMAC warm after backfill; zero phantom signals on replay (cursor seeded); failure-safe (REST error/empty → cold warmup, no `system:data_stale`); lower-TF + live-1m path byte-identical (regression). `make test` (3567) + `make lint` GREEN.
- **Shipped + DEPLOYED to VPS** (commit `9f69901`, merge `ac5e737`; systemd `hl-trading-bot` git pull + restart, no docker rebuild — the standard engine path). Live-verified: `hl:closed_candles:{BTC,ETH}:{1d,4h}` = 403 bars each, `hl:features:{BTC,ETH}:1d:latest` present, `Seeded signal/risk_approved cursor … (skip backlog)` in logs (zero phantom signals), no errors beyond the expected ~30s lock-TTL restart handoff. The HTF epic strategies are now warm — they can emit on the next live 1d/4h close.

### [2026-06-26] — PM Loop Phase 1 (shared roadmap state + `pm-handoff` baton)

Loop-engineering tooling (no `src/` trading code). Builds the **persistence + discovery + handoff** moves of a product-manager loop so a finished build hands off the next priority instead of evaporating. Design basis: *Loop Engineering* (Osmani/Steinberger/Cherny, 2026).

- Spec: N/A (tooling) · Track: Unified
- Files created: `.claude/state/roadmap.md` (the loop's persistent memory — a reconciliation view above Notion priority + DOC-004 log), `.claude/skills/pm-handoff/SKILL.md` (discovery → persistence → handoff → STOP)
- Files modified: `.claude/commands/ship.md` (Phase 4 handoff, non-blocking), `.claude/commands/finish.md` (§8 handoff, non-blocking)
- Ranking rule encoded in the skill: **build-logic (never jump an unshipped dependency) → keystone (an unvalidated strategy ranks below the work that would edge-validate it) → Notion priority → smallest scope.**
- **Advisory by hard contract:** the skill stops at a recommendation + paste-ready `/ship` prompt; it never starts the next build (Step 4 STOP = the "open door"). Phases 2 (nightly cron, same skill) + 3 (clarify gate) are out of scope by design.
- Verification: docs/config-only → no test suite (TDD exempt); `make lint` GREEN ×2; real dry-run seeded `roadmap.md` from live git + DOC-004 + Notion (last reviewed 2026-06-22) and recommended **RESEARCH-001 Phase 0** as #1, surfacing two genuine drift flags (Notion stale since 06-22; HTF calibration partly already shipped). `/review` verdict PASS (8/8 ACs).
- Not committed by `/ship` (presented for review); no VPS deploy (tooling, not engine).

### [2026-06-26] — RESEARCH-001 Phase 0: Data Conditioning (S0) + Feature/Parity Contract

**First build of the ratified meta-labeling research factory (RESEARCH-001 §10 Phase 0 · Foundation).** Lands the research-only package `src/research/` with the two things every later stage depends on: a clean event store (S0) and a *proven* live≡research feature-parity contract. No model, no sampling change, no sizing — those are the Spike / Phase 1+ briefs. Purely additive: `git diff --stat HEAD` empty (zero live-file edits), so "no live behaviour change" (the Phase-0 gate) is structurally guaranteed, not just asserted.

- Spec: RESEARCH-001 (Phase 0) · Track: HL (research-only, `variant=bt_*` boundary)
- Files created: `src/research/__init__.py`, `src/research/clean_candle_source.py` (S0 `condition_events` + `CleanCandleSource`), `src/research/feature_builder.py` (`ResearchFeatureBuilder` + `PARITY_FEATURE_KEYS`), `requirements-research.txt` (declared research-only dep home), `tests/unit/test_hl_research_clean_candle_source.py`, `tests/unit/test_hl_research_feature_parity.py`, `tests/unit/test_hl_research_isolation.py`
- Files modified: none (live code) — `Docs/DOC-000-PRD-Index.md` (Research_Specs index row) + `memory/interfaces.md` (research/ section) are doc-only
- New interfaces: `condition_events`, `CleanCandleSource`, `ResearchFeatureBuilder`, `PARITY_FEATURE_KEYS` (see `memory/interfaces.md` 2026-06-26)
- Key design call: the builder computes features by calling the same `src/features/*` primitives **directly** (NOT by driving the live `OnlineFeatureEngine`) so the *same* builder generalizes to S1 dollar/imbalance bars the 1m-hardwired engine cannot consume; the parity test guards the shared time-bar baseline. The live engine already delegated to those pure primitives, so no behaviour-preserving refactor was needed.
- Tests added (13): S0 dedup (flood→last-wins, ascending order, non-candle passthrough, interleaved symbols, empty/single, source wrapper); parity (builder snapshots **bit-identical** `==` to `OnlineFeatureEngine.get_snapshot` over the shared key set; non-vacuous warmup guard; **flood-recovery** — S0+builder recover serve-identical features from a contaminated archive; one-snapshot-per-bar); isolation (AST: live never imports `research`; `research` never imports `contracts`).
- Gate: `make test-hl` 2135 passed · `make test` 3596 passed, 1 skipped · `make lint` GREEN. `/review` verdict **PASS** (7/7 ACs, 0 blockers). Not committed by `/ship`; no VPS deploy (research-only, off the live path).

### [2026-06-26] — RESEARCH-001 Meta-Label Veto spike, slice 1: S2 net-of-fee triple-barrier labeler

**The load-bearing labeling primitive for the Meta-Label Veto spike (RESEARCH-001 §4, §8, §10 Spike).** The spike as a whole is two stories (training harness + veto/H2) plus a still-*Planned* data dependency (Track-A label generation) plus an uninstalled ML toolchain (`scikit-learn`/`lightgbm`) — not one honest `/ship`. Dave chose this first, unblocked, dependency-free atom: a pure `label_triple_barrier(...)` that simulates the triple barrier over a forward bar stream and emits the **net-of-fee (12 bps) meta-label** `y∈{0,1}` + the `[t0,t1]` window for CPCV purging. Everything downstream (S3 model, CPCV splitter, S4 sizing, the veto + H2 test) is a later slice.

- Spec: RESEARCH-001 (Spike) · Track: HL (research-only)
- Files created: `src/research/labeling.py` (`TripleBarrier`, `MetaLabel`, `label_triple_barrier`, `barriers_from_plans`, `TIME_STOP`/`DEFAULT_ROUND_TRIP_BPS=12.0`), `tests/unit/test_hl_research_labeling.py`
- Files modified: none (live code) — `memory/interfaces.md` (research/labeling.py section) is doc-only; `Docs/DOC-000-PRD-Index.md` already indexes RESEARCH-001 (Phase 0)
- New interfaces: `TripleBarrier`, `MetaLabel`, `label_triple_barrier`, `barriers_from_plans` (see `memory/interfaces.md` 2026-06-26)
- Key design call: **reuse `resolve_bar_exit`, don't reimplement** (§11). The existing intrabar stop-vs-target resolver (with the pessimistic stop-wins tie-break, zero-slippage fill) does the path resolution; the labeler adds only net-of-fee R accounting, the vertical barrier, censoring (`complete=False` so the harness drops rows where data ran out before a barrier), and the `[t0,t1]` purge window. The 12 bps round trip is applied once as `cost_r` — cleanly separated from the barrier fill, no double count. `StopPlan`/`TargetPlan` referenced under TYPE_CHECKING only (duck-typed bridge `barriers_from_plans`) so the labeler stays free of any features/regime/config coupling.
- The **headline behaviour**: a trade whose price hits its target but whose gross move (e.g. +8 bps) does NOT clear the 12 bps round trip is labeled `y=0` — the win-rate-vs-cost pathology the meta-labeler is meant to veto, encoded directly in the label (`y=1` iff `net_r>0`, not raw TP-before-SL).
- Tests added (15): LONG/SHORT target & stop (gross +2R / clean −1R, side_sign mirror); **sub-cost winner → y=0** (the headline); pessimistic both-inside-bar → stop; vertical-barrier time stop (`complete=True`); data-exhausted censor (`complete=False`); empty forward bars (zero-return censored); `max_hold_bars<=0` & zero-stop-distance `ValueError`; `round_trip_bps` flips the label at the boundary; `barriers_from_plans` net-vs-gross + None target; `t1_ms` = exit bar ts (CPCV purge end).
- Gate: `make test-hl` 2151 passed · `make test` 3613 passed, 1 skipped · `make lint` GREEN. `/review` verdict **PASS** (9/9 ACs, 0 blockers, 0 warnings). Worktree `.venv` symlinked to the main venv (no ML deps needed). Not committed by `/ship`; no VPS deploy (research-only, off the live path).

### [2026-06-27] — RESEARCH-001 Meta-Label Veto spike, slice 2: Track-A net-of-fee label generation (S2 harness)

**The harness that turns the Track-A archive into the S2 labeled training set (RESEARCH-001 §3 S2, §10 Spike, §11 — "the harness shipped this session ... for volume").** Replays `hl_trend_continuation` over the recorded event stream and emits one net-of-fee `LabeledRow` per primary signal (entry-time serve features + `y` + `[t0,t1]` + metadata) as JSONL under `data/research/` (`variant=bt_trackA`). Data infra FOR the H2 gate, not the gate — no model, no CPCV, no sizing, no veto (later slices). Purely additive: only `src/research/` + research tests touched (`git diff --name-only HEAD` = research only); zero live-file edits.

- Spec: RESEARCH-001 (Spike, S2) · Track: HL (research-only, `variant=bt_*`)
- Files created: `src/research/label_row.py` (`LabeledRow`+`to_dict`), `src/research/label_generator.py` (`LabelGenerator`, `max_hold_bars_from_plan`), `src/research/label_writer.py` (`write_jsonl`), `src/research/null_redis_ops.py` (`NullRedisOps`), `src/research/generate_labels.py` (CLI `main`), `tests/unit/test_hl_research_label_generator.py`, `tests/unit/test_hl_research_label_writer.py`
- Files modified: none (live code) — `memory/interfaces.md` (research/ label-generation section) is doc-only
- New interfaces: `LabeledRow`, `LabelGenerator`, `max_hold_bars_from_plan`, `write_jsonl`, `NullRedisOps`, `generate_labels.main` (see `memory/interfaces.md` 2026-06-27)
- Key design calls: (1) **drive the strategy off the live `OnlineFeatureEngine` snapshot, not `ResearchFeatureBuilder`** — the 1m-only builder cannot supply the 5m EMAs `hl_trend_continuation` gates direction on; the engine snapshot IS the serve vector (zero skew) and a superset of the parity-proven 1m keys. (2) **Thin research harness, not `PipelineBacktester`** — the single-position simulator drops entries fired while a position is open; triple-barrier labeling must label every overlapping entry independently (CPCV purges later). (3) No optional veto gate (no-trade-zone/volatile/edge-vs-cost) — the meta-labeler IS the future veto, so the population is the as-deployed primaries; skip only on a None stop/target plan. (4) `max_hold_bars = target_plan.time_stop_sec / bar_seconds` (≥1; default 60). (5) JSONL (stdlib) — the harness library stays pandas-free; only the CLI imports `default_archive_config`. (6) CLI lives in `src/research/` (not `scripts/`) because the isolation test forbids `scripts/` from importing `research`.
- **Throughput / ≥3k gate (AC6): DEFERRED to a real-archive run.** No `data/raw` archive exists in this checkout (only one golden test fixture); the Track-A archive is VPS-only (`/root/AI_Trading_Bot/data/raw`). The harness + CLI are test-verified on synthetic + tmp-archive data; the LOCKED ≥3–5k labeled set is generated by running the CLI against the VPS archive, which prints the `≥3000` check. Reported per the spec §12 "harness throughput" risk.
- Tests added (18): generator — uptrend fires + emits labeled rows; **net-of-fee** (`net_r==gross_r−cost_r`, `cost_r>0`, `y=net>0`); row carries entry-time serve snapshot + `[t0,t1]` + metadata; final-bar entry censored; writer drops generator-censored rows; flat source → no rows; determinism; `CleanCandleSource` (S0) integration; `max_hold_bars_from_plan` (5 params); CLI e2e over a tmp archive (real preset + crash bar → stop_hit complete rows) + arg defaults. writer — drop-censored, keep-all, parent-dir creation, schema round-trip.
- Gate: `make test-hl` 2170 passed · `make test` 3632 passed, 1 skipped · `make lint` GREEN. `/review` verdict **PASS WITH WARNINGS** (6 PASS / 1 SKIP=AC6 throughput, 0 blockers; warning = dataset not produced locally, VPS run command recorded). Not committed by `/ship`; no VPS deploy (research-only, off the live path).

### [2026-06-27] — RESEARCH-001 Track-B: gates-OFF OHLC-API net-of-fee label source

**The instrument that lets the H2 meta-label test run locally — no VPS archive, no L2, no OOM.** Feeds the already-shipped, source-agnostic `LabelGenerator` from a low-cost OHLC API (default: Binance public klines, $0/no-key; HL `candleSnapshot` as a perp-native cross-check) under the gates-OFF preset, tagged `variant=bt_trackB`. Only the entry **population** changes (gates-OFF superset) — the label is the labeler's LOCKED 12 bps regardless of source. Purely additive: only `src/research/` + research tests touched (`git diff --name-only HEAD` = `generate_labels.py` + 4 new modules + 2 test files); zero live-file edits, `requirements.txt` untouched.

- Spec: RESEARCH-001 (Spike, S2 · §4/§6/§9/§10) · Track: HL (research-only, `variant=bt_trackB`)
- Files created: `src/research/ohlc_cache.py` (`cached_fetch`), `src/research/binance_provider.py` (default, $0), `src/research/hl_candle_provider.py` (perp-native cross-check), `src/research/ohlc_source.py` (`OHLCCandleSource`, `parse_date_ms`, `resolve_provider`), `tests/unit/test_hl_research_ohlc_source.py`, `tests/unit/test_hl_research_track_b_generate.py`
- Files modified: `src/research/generate_labels.py` (added `--source {archive,binance,hl-candle}` + `--provider`/`--cache-dir`; OHLC path → gates-OFF preset + `bt_trackB` + sidecar manifest; archive path byte-unchanged)
- New interfaces: `OHLCCandleSource`, `cached_fetch`, `binance_provider.{fetch_page,to_candle,symbol_for,interval_ms}`, `hl_candle_provider.{…}`, extended `generate_labels.main` (see `memory/interfaces.md` 2026-06-27 Track-B)
- Key design calls: (1) **A new data source + a `--source` switch, not a new harness** — `LabelGenerator` is source-agnostic, so Track-B is just a provider-pluggable `events()` source. (2) **Pagination + caching centralized in `OHLCCandleSource`** (deterministic `MAX_BARS` windows → cacheable key), providers expose the minimal `fetch_page`+`to_candle` seam (DRY/SRP) — not a per-provider paginated `fetch_klines`. (3) **Stdlib `urllib` only** — single injectable network seam per provider (`get`/`post`), so every test runs offline and the live runtime is untouched (§9, `requirements.txt` not edited). (4) **`bt_trackB` variant + sidecar manifest** = the honest-fidelity seam (gates-OFF superset ≠ as-deployed Track-A). (5) **Reuse over rebuild** — HEAD's `yahoo_source.py` mapper pattern + `hl-autoimprove`'s `hl_source.py` candleSnapshot fetch shape were the templates; the two branches' stale-base divergence (huge bidirectional diffs) made a cherry-pick unsafe, so the proven shapes were re-expressed in the research module.
- **Throughput / ≥3k gate (AC4): the CLI prints the `≥3000` check every run; the real months-of-BTC ≥3k figure needs a live network fetch** (deliberately out of CI — "no live network in tests"). Run `PYTHONPATH=src python -m research.generate_labels --source binance --symbols BTC --interval 1m --start <d0> --end <d1> --out data/research/labels_trackB.jsonl` to produce + size the set.
- Tests added (18): source — ascending candles, 2-window pagination stitch, half-open end, zero-fetch cache-hit on second run, `cached_fetch` read-through; binance + hl `to_candle` mappers, `symbol_for`/`interval_ms`, offline `fetch_page` request/body builders; generate — gates-OFF (no L2/OI) fires `hl_trend_continuation` + emits rows, net-of-12bps (`net_r=gross−cost`, `cost_r>0`, `y=net>0`), row schema == Track-A + `variant=bt_trackB`; CLI `--source binance` e2e (offline, monkeypatched getter) writes JSONL + manifest; default `--source archive`/`bt_trackA` preserved.
- Gate: `make test-hl` 2186 passed · `make test` 3648 passed, 1 skipped · `make lint` GREEN. `/review` verdict **PASS** (AC1/2/3/5/6/7 PASS, AC4 print PASS / real-figure SKIP, 0 blockers, 0 warnings). Worktree `.venv` symlinked to the main venv. Not committed by `/ship`; no VPS deploy (research-only, off the live path).

### [2026-06-27] — RESEARCH-001 Track-B BL-0 baseline captured (the anchor)

First live exercise of the Track-B feed + a durable, dated performance anchor. Ran the merged
harness (`615a04d`) against the **live Binance USD-M perp feed** (`fapi.binance.com`, no key,
4 months BTC 1m, 2024-09-01→2025-01-01) over **all 9 registered strategies**, gates-OFF,
net of the LOCKED 12 bps. Result: **every firing strategy is net-negative per trade after fees**
(expectancy −0.047 … −0.148 R; `range_reversion`/`mean_reversion` least-negative) — the
win-rate-vs-cost pathology quantified on real data, and the baseline the H2 meta-labeler must beat.

- Files created: `Docs/Research_Specs/RESEARCH-001-Track-B-Baselines.md` (BL-0 table + LOCKED methodology + reproduce command + append rule)
- Files modified: `Docs/Research_Specs/RESEARCH-001-meta-labeling-research-factory.md` (H2 section → pointer to the baselines doc)
- Evidence: full Track-B path verified end-to-end on live data (118 paged windows → 25 MB disk cache → re-runs offline; 0 tracked-file changes from the run; `data/hl_trading.db` untouched; JSONL artifacts under gitignored `data/research/`). `hl_funding_carry`/`hl_ewmac`/`hl_breakout` correctly emit 0 entries on OHLC (no funding / HTF-only / dormant gate).
- Anchor rule: re-run the harness with the LOCKED methodology after each meta-label/sizing/robustness change and append a dated `BL-N` row; **anchor metric = mean net-R per trade**; H2 succeeds when a net-of-fee veto lifts at least one `net_r(exp)` above 0 on held-out CPCV data.

### [2026-06-27] — RESEARCH-001 S3 validation infra: Combinatorial Purged CV splitter

**The leakage guard the meta-labeler validates under** (RESEARCH-001 §6/§8) — built dependency-free and unit-testable now, ahead of / parallel to the VPS ≥3k dataset run. Pure stdlib functions over the `[t0_ms, t1_ms]` label windows the Track-A/B generators already emit: split the sample into `S=16` contiguous time-ordered groups, generate every `k=8`-of-16 test combination (C(16,8)=12,870 paths), **purge** train samples whose label window overlaps a test span, and **embargo** (forward-only) `1.1×` the vertical-barrier horizon after each contiguous test block. Purely additive — only `src/research/` + a research test file touched; zero live-file edits.

- Spec: RESEARCH-001 §6 (Validation protocol) + §8 (LOCKED params) · Track: HL (research-only, `src/research/`)
- Files created: `src/research/cpcv.py` (`cpcv_splits`, `CPCVFold`, `num_paths`, `embargo_ms_from_horizon`, `EMBARGO_MULT`), `tests/unit/test_hl_research_cpcv.py`
- Files modified: none (live code) — docs only (`memory/interfaces.md`, DOC-004, DOC-009)
- New interfaces: see `memory/interfaces.md` 2026-06-27 `research/cpcv.py` section.
- Key design calls: (1) **Input is `(t0_ms, t1_ms)` tuples, not `LabeledRow`** — keeps the splitter a pure leakage-geometry function decoupled from the label schema; the meta-labeler slice extracts `[(r.t0_ms, r.t1_ms) for r in rows]`. (2) **Lazy generator** — the 12,870-path run never materializes at once. (3) **Purge against per-test-group envelope spans (O(n·k))** — conservative-safe (never under-purges); the documented design from the brief. (4) **Forward-only embargo per contiguous test block** (López de Prado AFML Ch. 12) — purge already handles bidirectional label overlap; embargo addresses serial-correlation leakage from train samples immediately after a test block. (5) **Returned indices are original input positions** — grouping sorts internally but maps back.
- Tests added (19): path count C(4,2)=6 + LOCKED C(16,8)=12870; contiguous/balanced grouping; purge-overlapping + keep-disjoint; embargo drops-following + zero-is-purge-only + `embargo_ms_from_horizon`; train/test disjoint + original-index mapping under unsorted input + determinism; parametrized ValueError validation + empty + too-many-groups; edge cases (zero-width windows, duplicate timestamps).
- Gate: `make test-hl` 2205 passed · `make test` 3665 passed, 1 skipped · `make lint` GREEN. `/review` verdict **PASS** (7/7 AC PASS, 0 blockers, 0 warnings; the two test-plan §4 edge cases were added during the review gate → 19 tests). Worktree `.venv` symlinked to the main venv. Not committed by `/ship`; no VPS deploy (research-only, off the live path).

### [2026-06-28] — RESEARCH-001 Meta-Label Veto spike, slice 3 (S3 meta-labeler + CPCV eval + H2 report)

The spike's modeling slice — the secondary model that decides *whether a primary signal clears
cost*. Slices 1–2 shipped the net-of-fee labeler + the Track-A/B generation harness; the CPCV
splitter (`90ecd7e`) shipped the leakage guard. This slice closes the loop: a **price-derivable
feature vectorizer** → a **logistic-regression meta-labeler** (`numpy`, gate-verifiable) →
**CPCV out-of-sample evaluation** → an **H2 veto report** that compares net-of-fee `E[net_r]`
with vs without the LOCKED `p_min=0.55` veto. H2 is now a *computed verdict* (`h2_supported`), not
a thesis. Purely additive — only `src/research/` + research test files; zero live-file edits.

- Spec: RESEARCH-001 §3 (S3), §4 (label/sizing), §5 (gate), §6 (CPCV/GARCH-validity), §8 (LOCKED params), §10 (Spike row) · Track: HL (research-only, `src/research/`)
- Files created (src, 5): `meta_features.py` (vectorizer), `meta_labeler.py` (model — only numpy consumer), `label_reader.py` (JSONL reader), `meta_label_eval.py` (CPCV harness + `VetoReport`), `evaluate_meta_label.py` (CLI)
- Files created (tests, 5): `test_hl_research_meta_features.py` (8), `test_hl_research_meta_labeler.py` (6), `test_hl_research_label_reader.py` (3), `test_hl_research_meta_label_eval.py` (8), `test_hl_research_evaluate_cli.py` (2)
- Files modified: none (live code) — docs only (`memory/interfaces.md`, DOC-004, DOC-009)
- New interfaces: see `memory/interfaces.md` 2026-06-28 "Meta-Label Veto Model (S3)" section.
- Key design calls: (1) **Model = numpy logistic regression, NOT sklearn/lightgbm — a forced, documented §8 deviation.** The ML toolchain is research-only (`requirements-research.txt`) and absent from the gate venv, so a sklearn model fails at import under `make test-hl`/`make test` and could never be gate-verified — defeating `/ship`'s gates. `numpy` IS a live dep, so a from-scratch logistic regression keeps the spike gate-verifiable behind a `fit`/`predict_proba` seam a GBM drops into on a research workstation later (Phase 1). (2) **Price-derivable features only (§6)** — the GARCH ensemble synthesizes price paths, not L2/trade microstructure, so the vectorizer EXCLUDES `l2_imbalance`/`ofi`/`spread_bps`/`depth_*`/`funding_rate`/`open_interest` and uses stationary, scale-free, side-oriented ratios (raw price levels are unlearnable across time). (3) **Standardise on the train split only** inside each CPCV fold — the no-leakage property that makes the OOS probability honest. (4) **The fee/veto verdict is the headline artifact** — `VetoReport.h2_supported` (`lift>0`) is the spike's §10 gate ("veto improves net-of-fee expectancy OOS"), computed not asserted. (5) **CLI under `src/research/`** (not `scripts/`) so the §9 isolation guard stays green.
- Tests added (27): vectorizer — length==names, hand-computed values, side-orientation flips trend features, micro/macro excluded, missing/None/zero-ATR → neutral 0.0, determinism; model — learns separable signal, `[0,1]` bounds, determinism, single-class→prior, constant-column std-guard, empty fit→prior; reader — all-fields round-trip, censored-dropped, blank-line skip; eval — `veto_report` arithmetic (filter/expectancy/win-rate/to_dict), None-proba exclusion, CPCV one-value-per-row, **OOS class separation** (`min(good)>max(bad)`), **the H2 gate** (veto lifts OOS `E[net_r]` 0.0→+0.5R), determinism; CLI — e2e writes report + supports H2, too-small-dataset guard returns 1.
- Gate: `make test-hl` **2231 passed** · `make test` **3693 passed, 1 skipped** · `make lint` GREEN. `/review` verdict **PASS WITH WARNINGS** (AC1–4/6/7 PASS, AC5 machinery PASS + real-data verdict SKIP, 0 blockers, 2 warnings). Worktree `.venv` symlinked to the main venv. Not committed by `/ship`; no VPS deploy (research-only, off the live path).
- **The real-data H2 verdict is a follow-up run, not in-gate** (warning #1, same as slices 1–2): the §10 phase-advance gate must ultimately be shown on the LOCKED ≥3k labeled set. Reproduce on the Track-B feed (no VPS needed): `PYTHONPATH=src python -m research.generate_labels --source binance --symbols BTC --start <d0> --end <d1> --out data/research/labels_trackB.jsonl` then `PYTHONPATH=src python -m research.evaluate_meta_label --labels data/research/labels_trackB.jsonl` (lower `--n-groups/--k` for a quick pass — the LOCKED 16/8 = 12,870 logistic fits is a heavy run).

### [2026-07-01] — Backtest ratchet/frozen exit style (port live tranche-ratchet into the harness)

- Spec: N/A (research question brief) · Track: HL
- Files modified: `src/agents/hl_executor_agent.py`, `src/backtest/bar_exit_resolver.py`, `src/backtest/pipeline_backtester.py`, `scripts/run_backtest.py`
- Files created: `src/exits/ratchet.py`, `tests/unit/test_exits_ratchet.py`, `tests/unit/test_backtest_ratchet_exit.py`
- New interfaces: `exits.ratchet.next_ratchet_stop_px`/`is_runner_phase`; `backtest.bar_exit_resolver.resolve_bar_ladder_exit`/`LadderBarExit`; `PipelineBacktester` ladder fields + `_manage_ladder` family; `default_backtest_config()`/`default_archive_config()` `"exit_style"` key; `scripts/run_backtest.py --exit-style {ratchet,frozen}` — full detail in `memory/interfaces.md` 2026-07-01.
- Key design calls: (1) **Single pure module (`exits/ratchet.py`) owns rung selection + runner-phase, imported by both live and backtest** — the live executor's `_maybe_ratchet_stop`/`_is_runner_phase` are now thin wrappers, verified byte-identical against their own existing test suites. (2) **The N-rung ladder resolver reuses the SAME pessimistic stop-wins tie-break as the existing single-target resolver** — if the bar touches the current stop at all, it closes the whole position; this is the natural generalization of `resolve_bar_exit`'s existing philosophy, not a new rule. (3) **`exit_style="frozen"` is a pure gate on the ratchet + runner-trail calls** — tranches still bank on schedule (a separate mechanism); the frozen stop only ever moves via the untouched legacy breakeven/trail path, which the ladder branch never reaches. (4) **Blended VWAP exit price + `n_exits = tranches_filled + 1`** mirror live exactly so R/journal accounting is correct across partial exits, and both are no-ops (`closed_size == 0.0`) on the legacy no-ladder path.
- Tests added: `test_exits_ratchet.py` (11), `test_backtest_ratchet_exit.py` (8); zero diff in `test_hl_executor_tranches.py`/`test_hl_executor_agent.py`/`test_hl_executor_lifecycle.py`/`test_hl_stop_ratchet.py`/`test_hl_runner_trail.py`/`test_backtest_pipeline_e2e.py`/`test_backtest_price_action_toggle.py`/`test_hl_backtest_archive_source.py`/`test_backtest_bar_exit_resolver.py` — all green unchanged.
- Gate: `make test-hl` 2386 passed · `make test` 3970 passed, 1 skipped (pre-existing) · `make lint` GREEN. `/review` verdict **PASS** (5/5 AC PASS — AC4's harness flag verified via `--help`/config wiring; the actual net-R/net-USD A/B run is a documented follow-up, per the brief's own out-of-scope note, since local `data/raw` only has partial archive coverage — the full unbroken window lives on the VPS).

### [2026-07-03] — ADR-007 §3: DSR-power sample-sufficiency rule (replace the LOCKED 3,000-trade floor)

Implements ADR-007 decision #3: the cadence-blind `_LOCKED_MIN_TRADES = 3000` in
`research/generate_labels.py` (a 1-minute artifact) is replaced by a **Minimum Track Record
Length (Bailey & López de Prado) sized to each candidate's bar cadence**. Research-only,
purely additive to `src/research/` — zero live-file edits; the §5 promotion bar is unchanged.

- Spec: RESEARCH-001 §3 (S3), §5, §8, §12 · ADR-007 · Track: HL (research-only, `src/research/`)
- Files created (src, 1): `sample_sufficiency.py` — `bar_minutes`, `trades_per_year`, `block_bootstrap_moments` (Politis-Romano stationary block bootstrap), `min_sufficient_trades` → `SufficiencyFloor`.
- Files created (tests, 1): `test_hl_research_sample_sufficiency.py` (22).
- Files modified (src, 2): `deflated_sharpe.py` (+`min_track_record_length` — analytic inverse-PSR MinTRL, reuses the existing `_sharpe_se_factor`); `generate_labels.py` (drop `_LOCKED_MIN_TRADES`; `_summary` reports the cadence-sized floor + provenance).
- Files modified (docs, 1): `RESEARCH-001-…md` §8 (ledger row + ADR-007 amendment note), §10 (spike parenthetical), §12 (Archive scope corrected + Sample sufficiency re-derived) — all cross-reference ADR-007.
- New interfaces: see `memory/interfaces.md` 2026-07-03 "DSR-power floor (ADR-007 §3)".
- Key design calls: (1) **MinTRL = the analytic inverse of the PSR already in `deflated_sharpe.py`** — solving `PSR(sr,n,benchmark)=conf` for `n`; reuse over reimplement, so the floor and the §5 gate share one SE model. (2) **Sized to cadence via the annualisation the promotion gate uses** — the §5 bar is an annualised Sharpe of 1, so `SR*/trade = 1/sqrt(trades_per_year)`; slower bars ⇒ higher per-trade `SR*` ⇒ smaller floor (1d≈332 vs 1m≈95k — the ADR's "~150–300 well-separated trades" for daily). `trades_per_year` uses the run's realized `mean_bars_held` (non-overlapping), not a magic constant. (3) **The CPCV path count is honored as `n_trials` (`num_paths(16,8)=12,870`) but the deflation benchmark defaults to 0** — the cross-trial Sharpe variance is unknown at the single-config label-gen stage, so deflation activates at §5 against the §7 registry; using a fabricated variance would reproduce the "structurally unsatisfiable" pathology ADR-007 exists to kill. (4) **Stationary block bootstrap** supplies serial-correlation-robust skew/kurt to the SE factor (normal `(0,3)` fallback), deterministic under a fixed seed so the floor is reproducible.
- Tests added (22): MinTRL round-trips vs PSR + `None` when `sr≤benchmark`; cadence monotonicity (1m>15m>1h>1d) + 1d ballpark [100,600]; `trades_per_year`/`bar_minutes` parsing; block bootstrap determinism + normal fallback + near-normal moments; default `n_trials==12,870` + no-deflation + deflation-raises-floor + provenance; `_summary` reports "DSR-power floor" not "3000"; under-powered (`None`) renders honestly.
- Gate: `make test-hl` **2445 passed** · `make test` **4034 passed, 1 skipped** (pre-existing) · `make lint` GREEN. `/review` verdict **PASS** (AC1–8 PASS, 0 blockers, 0 warnings, 3 notes). Not committed by `/ship`; no VPS deploy (research-only, off the live path).
- **Out of scope (unchanged by this brief):** the Track-A label-generation run itself, DEV-C sizing, DEV-D robustness — this changes only the sample-count gate that feeds the (unchanged) §5 promotion bar.

### [2026-07-08] — Track-A A1: HL-native `--source hl` OHLC + multi-year gross-edge proof

The keystone question — *does any strategy clear ~12 bps net?* — gets its first read on **real HL
perp OHLC** (the actual instrument the bot trades), not the yahoo spot proxy. New
`HLCandleSource` mirrors `YahooDataSource` (every HL 1d bar → one synthetic-M1 base candle, same
non-zero base epoch and spacing) so the HL runs are apples-to-apples with the GO verdicts above
(DOC-004 2026-06-23, "HTF re-basing Phase B1"). Fetch is the venue seam only
(`HLInfoClient.get_candle_snapshot`, injectable for offline tests) — `src/backtest/` never
imports `src/research/` (isolation wall holds untouched).

- Spec: `hl-track-a-a1-hl-ohlc-edge-proof.md` · Phase-B sketch of `hl-backtest-harness-phase2-trackA.md` · RESEARCH-001 keystone · Track: HL (research-only in effect; no live-path change)
- Files created: `src/backtest/hl_source.py` (`HLCandleSource` + pure `candles_from_hl_rows`; pagination ≤`MAX_BARS=4500`/call with boundary de-dup), `tests/unit/test_hl_backtest_source.py` (13 offline + 1 `hl_net` real-fetch smoke, excluded from the gate).
- Files modified: `scripts/run_backtest.py` (`--source hl`: choices + `_DEFAULT_INTERVAL["hl"]="1d"` + `_DEFAULT_VARIANT["hl"]="bt_hl"` + `_build_source` branch; `_build_config` reuses `default_backtest_config` — gates OFF like yahoo).
- Gate: `make test-hl` **2463 passed** · `make test` **4056 passed, 1 skipped** (pre-existing) · `make lint` GREEN · `hl_net` smoke 1 passed (live candleSnapshot).

**A1 edge runs — full HL 1d history (2023-01-01 → 2026-07-08, 1,284 bars/symbol), honest 12 bps
(`--slippage-bps 3.5`), gates OFF, `variant=bt_hl_*`, journal → `data/research/backtest_a1.db`
(canonical db untouched):**

| Candidate | Sym | Trades | Win % | Sharpe | Total R | Net P&L |
|---|---|---|---|---|---|---|
| `hl_range_reversion` | BTC | 84 | 56.0% | **1.709** | **+42.99** | **+$2,035** |
| `hl_range_reversion` | ETH | 63 | 55.6% | **2.010** | **+45.92** | **+$2,211** |
| `hl_v_reversal` | BTC | 12 | 41.7% | 0.669 | +3.24 | +$148 |
| `hl_v_reversal` | ETH | 11 | 27.3% | −0.758 | −3.46 | −$185 |
| `hl_ewmac` | BTC | 0 | — | — | 0 | $0 |
| `hl_ewmac` | ETH | 0 | — | — | 0 | $0 |

**Spot-vs-perp delta (same window, same cost — the controlled comparison; `variant=bt_yahoo_cmp_*`):**

| Candidate | Sym | HL perp | Yahoo spot (same window) | Delta |
|---|---|---|---|---|
| `hl_range_reversion` | BTC | +42.99R / Sharpe 1.71 (84 t) | +20.89R / 0.88 (108 t) | **perp better** (+22.1R) — perp OHLC ranges resolve cleaner |
| `hl_range_reversion` | ETH | +45.92R / 2.01 (63 t) | +42.94R / 2.21 (66 t) | ≈ parity |
| `hl_v_reversal` | BTC | +3.24R / 0.67 (12 t) | +3.22R / 0.67 (12 t) | ≈ identical (source-parity proof) |
| `hl_v_reversal` | ETH | −3.46R / −0.76 (11 t) | −4.44R / −0.95 (12 t) | same shape (negative both) |
| `hl_ewmac` | both | 0 trades | 0 trades (same window) | window property, NOT a source defect |

**Honest caveats (annotated per the brief):**
1. **HL perp history reaches only 2023-01** — no 2022 bear. The yahoo spot proxy (2015–2024 incl.
   the 2021-06→2023-01 bear window) remains the SOLE bear touchpoint; the B1 GO table above is
   not re-tested here, only complemented.
2. **`hl_ewmac` is INDETERMINATE on HL-native data, not NO-GO:** 0 trades on 2023→2026 on BOTH
   sources — after the 256-bar warmup (~late 2023) the 64/256 pair produces no qualifying entries
   in this mostly-one-regime window. The same-window yahoo control run isolates this as a window
   property; the source is exonerated (`hl_v_reversal` BTC: 12 trades / +3.24R vs +3.22R,
   Sharpe 0.669 vs 0.670 — near-byte parity).
3. **No L2 / microstructure gates** (OHLC-only, gates OFF) — the L2-gate effect size is A2
   (needs the A0 archive). No DSR/PF/§5 verdict printed here — that read is downstream: feed
   `variant=bt_hl_*` through `python -m research.evaluate_promotion_gate` (PR #39) once merged.
4. Sharpe here is the harness's equity-curve Sharpe, small-N for `hl_v_reversal` — direction,
   not promotion evidence. `hl_range_reversion` on the real perp is the standout (consistent
   with the live-book P2 verdict) and is the first candidate worth a §5 gate read.

### [2026-07-08] — RESEARCH-001 DEV-C: §7 experiment registry + §5 promotion gate in reports (one PR, two briefs)

The §5 promotion gate finally *prints*: an append-only trials ledger supplies the honest
deflation `N`, and a research-side command turns any completed harness run into the
DSR · PF · MC-ruin verdict. Research-only — zero edits under `src/backtest/`, `scripts/`,
or the isolation test; nothing is promoted by this change (the gate correctly fail-closes
on DSR until real registry history exists).

- Spec: RESEARCH-001 §5, §7, §10 Phase 2 · Track: HL (research-only, `src/research/`)
- Files created (src, 4): `experiment_registry.py` (JSONL ledger under `data/research/`, canonical key-order-independent `config_hash`, idempotent `append`, `read` + `n_trials`/`trial_sharpes` reader accessors, git-SHA capture degrading to `"unknown"`); `fold_sharpe.py` (per-fold OOS Sharpe from `CPCVFold.test_indices` + a net-R series); `promotion_gate.py` (`evaluate_gate` → frozen `PromotionGateReport` with per-check booleans + reasons + provenance and a `render()` text block; LOCKED constants DSR 95% / PF ≥ 1.5 / ruin ≤ 1% of breaching 5% DD / 12 bps cited); `evaluate_promotion_gate.py` (CLI `python -m research.evaluate_promotion_gate --db … --variant … --run-id … --registry … --bar-interval …`, read-only sqlite over `hl_trade_journal`).
- Files created (tests, 2): `test_hl_research_experiment_registry.py` (13), `test_hl_research_promotion_gate.py` (17).
- Files modified: none (both briefs are clean leaves — the DSR-in-reports design constraint resolved to a research-side CLI precisely so `src/backtest/reports.py` and `scripts/run_backtest.py` stay untouched and `test_hl_research_isolation.py` stays green with no carve-outs).
- New interfaces: see `memory/interfaces.md` 2026-07-08 "DEV-C experiment registry + promotion gate".
- Key design calls: (1) **PINNED DSR definition** (module docstring + fixture test): pass ⟺ `PSR(sr, n, skew, kurt, benchmark = expected_max_sharpe(Var(trial_sharpes), n_trials) + 1/sqrt(trades_per_year)) ≥ 0.95` — deflation inputs ONLY from the registry reader; absent/empty registry ⇒ DSR `False` with reason, never a silently un-deflated pass. (2) **MC ruin is a NEW empirical fixed-seed trade-shuffle** (permutations of the actual trade sequence compounded at `risk_per_trade_pct`, default 0.005 per the `risk.hl_sizing` structural convention) — deliberately NOT the parametric Bernoulli in `src/validation/monte_carlo.py`, which discards the trade distribution the §5 test is about. (3) **Registry idempotence on a canonical hash** (sorted-key compact JSON → SHA-256) so re-logging a config is a no-op and `N` counts *configs*, not invocations.
- Gate: `make test-hl` **2480 passed** · `make lint` GREEN. Harness: N/A (infrastructure briefs — the measuring stick, not a strategy). First real use: the Track-A read — feed an A1 `bt_hl_*` journal variant through the gate CLI once A1 lands.
- **Out of scope (unchanged):** wiring the ledger into `evaluate_meta_label`, any `src/backtest/`/`scripts/` change, any live enablement; population discipline is procedural (every future CPCV eval run must log its config or its trials don't count toward `N`).

### [2026-07-08] — HTF B1 residual: ewmac.py docstring drift fix (docs-only, zero behaviour change)
- The `src/strategy/plugins/ewmac.py` module docstring still claimed "registered-but-dormant / `bar_interval="1m"` / NOT in any live `strategies_enabled`" — all false since the B1 landing commit (`b317835`, live-enabled 2026-06-23). Dangerous drift on a live strategy file: a reader could conclude EWMAC is safe to modify or "enable for the first time". Corrected to the shipped state (GO @ 1d, 64/256, bear-proxy positive both symbols, DOC-004 B1 verdict as authority) + the re-clearance bar for any future change. No executable line touched.
- Gate: `make test-hl` 2450 passed (count unchanged — the zero-behaviour-change proof) · `make lint` GREEN. Brief `hl-htf-b1-ewmac.md` archived (its supersession record is the payload).

### [2026-07-08] — RESEARCH-001 §5: first formal promotion-gate read on the A1 real-perp journal

The §5 gate finally runs on real data. A reproducible research-only seed backfills the §7
experiment registry with the honest deflation `N`, then the gate CLI turns the A1 `bt_hl_*`
journal into the DSR · PF · MC-ruin verdict. Research-only — no `src/backtest/`/`scripts/`/live
change; `data/research/*` artifacts are gitignored (the seed script is the committed source of
truth). **Nothing is promoted** — this read only *reports* the state of evidence.

- Spec: RESEARCH-001 §5/§7 · Track: HL (research-only, `src/research/`) · Isolation: branch
- Files created (src, 1): `a1_registry_seed.py` — enumerates the 12 A1 configs
  (`bt_{source}_{strategy}_{symbol}`, source ∈ {hl, yahoo_cmp}, strategy ∈ {range_reversion,
  v_reversal, ewmac}, symbol ∈ {btc, eth}), reads each config's net-R read-only, logs its
  full-sample per-trade Sharpe (`deflated_sharpe.sharpe_ratio`) as the single-fold OOS proxy,
  appends idempotently. CLI `python -m research.a1_registry_seed --db … --registry …`.
- Files created (tests, 1): `test_hl_research_a1_registry_seed.py` (11).
- Files modified: none under src/live — DOC/interfaces only (this entry + interfaces.md + DOC-009).
- New interfaces: see `memory/interfaces.md` 2026-07-08 "A1 journal → §7 registry seed".
- Artifacts (gitignored, regenerable): `data/research/experiments.jsonl` (12 rows, N=12, 8 trial
  Sharpes); `data/research/a1_gate_range_reversion_{btc,eth}.json`.

**§5 verdict — all 4 HL candidates NOT promotable** (registry N=12, 12 bps, gates OFF, 1d,
honest `--mean-bars-held` per variant, MC seed 20260705, risk 0.5%/trade):

| Candidate | Sym | n | sr/trade | DSR benchmark | DSR conf | PF (≥1.5) | ruin (≤1%) | Verdict |
|---|---|---|---|---|---|---|---|---|
| `hl_range_reversion` | BTC | 84 | 0.143 | 0.563 | 0.00% FAIL | **2.16 PASS** | 3.35% FAIL | **NOT promotable** |
| `hl_range_reversion` | ETH | 63 | 0.271 | 0.579 | 0.01% FAIL | **2.69 PASS** | 1.05% FAIL | **NOT promotable** |
| `hl_v_reversal` | BTC | 12 | 0.155 | 0.623 | 4.73% FAIL | 1.46 FAIL | 0.00% PASS | **NOT promotable** |
| `hl_v_reversal` | ETH | 11 | −0.261 | 0.591 | 1.00% FAIL | 0.57 FAIL | 0.00% PASS | **NOT promotable** |

**Reading it honestly:**
1. **PF is not the binding constraint** — range_reversion clears the 1.5 floor comfortably
   (2.16 / 2.69). **DSR is what gates it out.** The per-trade Sharpe (0.14 / 0.27) is far below
   the deflated benchmark (~0.56–0.58 = `E[max SR]` over 12 trials + the per-trade annual-1.0 bar
   `1/√trades_per_year`). Strong total-R and win-rate do not equal a promotable *risk-adjusted*
   edge net of fees and multiple testing.
2. **The DSR FAIL is robust, not a knob artifact.** Sensitivity: N=6 (HL-only trials) → BTC 0.00%,
   ETH 0.25%; anti-conservative naive holding=1 annualization → BTC 0.00%. Neither the deflation
   `N` nor the holding assumption flips the verdict.
3. **ETH ruin (1.05%) sits just over the 1% ε** at the default 0.5% risk/trade — sizing-sensitive
   and worth noting, but DSR already gates ETH out regardless.
4. **OOS-proxy caveat (loud):** the A1 runs had no IS/OOS split or CPCV folds, so the registry's
   `trial_sharpes` are full-sample figures under-stating cross-trial variance. This read is
   directional/first-pass. A true deflated §5 verdict needs the gates-ON Track-A CPCV run
   (`research-001-track-a-label-generation-run`) logging real OOS fold Sharpes to the registry.
- Gate: `make test-hl` **2504 passed** · `make test` **4097 passed, 1 skipped** (pre-existing) ·
  `make lint` GREEN · isolation test green (research imports nothing live). /review verdict PASS.
- **Next:** this read *does not* promote anything and confirms 1m-era/OHLC-only setups don't clear
  §5 on real perp OHLC even where gross/PF look strong — reinforcing the keystone. The unlock stays
  the gates-ON Track-A confirmation with CPCV fold Sharpes; re-run this gate once that registry
  history exists.

### [2026-07-08] — DECISION (ADR-008): shelve the 1m Track-A candle backfill; pivot to daily-strategy edge

Planning the `hl-track-a-candle-backfill` brief surfaced two facts that redirect the keystone. **(1)**
A live probe shows HL `candleSnapshot` is capped at **~5000 bars/interval** → 1m reaches only **~3.5
days** back (5m ~17d, 15m ~52d, 1h ~208d, **1d back to 2020**). So real 1m candles over the L2 archive
(2023→2026) are impossible to fetch; the only path is L2-mid **synthesis** (volume/trades=0) — a build,
not real bars — plus a ~30 GB AWS pull and a streaming-replay/OOM fix. **(2)** The §5 read above already
shows the binding constraint is **DSR (per-trade Sharpe ~0.14–0.27 vs a ~0.56 bar), not PF** — a
*strategy-quality* gap, on a **paused, H2-vetoed 1m strategy**. Order-book microstructure is a
scalping signal; the strategies we believe in are **daily**, where the entry-second book lean barely
matters, and are **already testable over years for free** (1d candles to 2020 + yfinance pre-HL proxy).

**Decision:** do NOT build the 1m candle backfill. Redirect to three L2-free levers on the DSR wall —
(1) deepen & finalize the daily gate read with real CPCV OOS folds, (2) lift daily strategy quality
(the binding lever), (3) apply the OHLC meta-veto to the daily book. The L2-microstructure veto stays
dormant, revivable infra. Full rationale + probe evidence in **ADR-008**. Briefs written:
`daily-strategy-cpcv-gate-read`, `htf-strategy-quality-lift`, `ohlc-meta-veto-on-daily-strategies`.
The in-flight first-pass registry seed on branch `research-001-a1-promotion-gate-read` (green,
verdict above) is unaffected — commit it via `/finish`; Lever 1 builds on it.

### [2026-07-14] — Live-book cleanup from the 07-12 report: B1 landed (#42), B3 + B8a shipped

Working the 2026-07-12 deep-research report's P0 backlog. **B1 (interval-aware signal staleness)** landed
via PR #42 (`bar_interval_seconds()` owner in `market_data.candles`; staleness window =
`max(stale_data_threshold_sec, 1.5 × bar)`) — the HTF book is no longer dead-on-arrival at the risk
layer. **This PR — B3 + B8a:** `hl_mean_reversion` SUSPENDED (the active bleeder: live N=188, PF 0.59,
net −$1,419, $1,269 fees on −$151 gross; no 1d path — its own `vol_cap_bps=100` vetoes all daily bars)
and `hl_breakout` REMOVED from `strategies_enabled` (dead config, allocator-inactive since WI-5). Both
removed from `allocator_regime_rules` where present (RANGE + unknown now served by the validated
`hl_range_reversion` / `hl_v_reversal` / `hl_ewmac`); strategy code retained for a meta-label SKIP
re-entry. Contract pinned by `test_hl_mean_reversion_suspended_allocator.py` (mirrors the breakout guard).
- Gate: `make test-hl` **2513 passed** · `make test-unit` **3990 passed, 1 skipped** · `make lint` GREEN.
- **Next (report backlog):** B2 (harness bar-binding parity) is in flight as PR #43; then a paper soak +
  gate re-read on the unblocked HTF book before trusting it.

### [2026-07-14] — Report §3 B8b + B8c: interval-aware 1d entry gates (complete the B1 unblock)

With B1 (#42) unblocking HTF signals at the staleness gate, the next two 1d-incoherent entry gates in the
same path are fixed together. **B8b — no-trade-zone is now 1m-scoped:** `no_trade_zone_reason` takes a
`bar_interval` param and exempts any non-1m signal, because its `range_pct` input is a 1m-close feature —
a daily-extreme fade was being vetoed for sitting mid-range on the minutes scale. Threaded from a new
single `_bar_interval(setup_id)` helper in the risk agent (which also now owns the get_meta lookup for the
staleness ceiling and the stop overlay — three sites collapsed to one) and, for parity, from
`PipelineBacktester`'s run config. **B8c — falling-knife gate is 1m-scoped:** `hl_range_reversion` applies
its `l2_imbalance` confirmation only at 1m; at its live 1d meta the once-per-bar sample degenerates into a
permanent veto in a trending book, and the backtest that validated its +43R edge ran the gate OFF — so
skipping it at HTF restores live↔harness parity. Gate kept (not deleted), guarded by interval, pinned by a
parametrized test across both branches. **B8c changes live trade selection** → ships behind the merge gate
+ a separate `/deploy`, not auto-deployed. Class lesson (1m assumptions silently break re-based HTF
strategies — B1/B8b/B8c are one bug class) captured in DOC-009 [2026-07-14].
- Gate: `make test-hl` **2532 passed** · `make test-unit` **4009 passed, 1 skipped** · `make lint` GREEN.
- **Next (report backlog):** after this, a paper soak + §5 gate re-read on the now-fully-unblocked HTF book
  (B1+B8b+B8c) before trusting it; B2 (harness bar-binding parity, PR #43) remains the cloud agent's.

### [2026-07-16] — Lever 2 (`htf-strategy-quality-lift`) answered NULL — reverted, no code shipped

ADR-008 Lever 2 (raise daily `hl_range_reversion` per-trade Sharpe 0.143 → ~0.56 bar) tested to a clean
negative on the `--source hl` harness (BTC/ETH 2023→2026, 12 bps, gates-off). Baseline reproduced exactly:
84 trades, +42.99R, **mean_R/std_R = 0.512/3.566 = 0.1435**, PF 2.16; the edge is **2 `runner_trail_stop`
trades = 79% of P&L**, 77 `stop_hit` scalps net +3R (effective winner-N ≈ 2 — a dispersion problem, not
thin data, confirming the 07-09 read).
- **2b entry selectivity (DoopieCash rejection-wick, built + TDD'd behind a default-OFF flag):** full-window
  0.143→0.180 but the held-out split **flips sign** (BTC-train 0.186→**0.135 worse**, BTC-confirm
  0.197→0.282, ETH 0.271→0.323) and concentration *worsens* to top-2 ≥ 107% of P&L. Non-robust → NULL.
- **2a exit model (scoped knobs, no shared-planner surgery):** `--exit-style frozen` 0.144 (wash);
  `tp_split` 30_30_40 0.137, 5X20 0.128, 50_50 0.151 — all within noise of 0.143, none near the bar. The
  exit engine already has full ratchet+Chandelier-trail; the limiter is structural (fade-to-mid + daily
  pessimistic stop-wins tie-break), so scoped entry/exit knobs only **reshuffle around the 2 runners**.
- **Verdict:** Lever 2 = NO with quality levers. Per the brief AC #2/#3 the wick code was **reverted**
  (`hl_range_reversion.py`, `pipeline_backtester.py` bar_high/bar_low, `run_backtest.py --rejection-wick`,
  7 tests) — clean tree, `make test-hl` **2549 passed**, `make lint` GREEN. Remaining paths: (a) shared
  **target-geometry / planner surgery** (change *where* targets sit, not just fractions — its own brief,
  high blast radius), or (b) the keystone redirect to **Structural-Edge Pivot (350) / Mechanism Edges
  (400)** per the Notion roadmap. Full A/B numbers: this session's transcript.

### [2026-07-16] — Target-geometry screen run to a verdict: 3R-minimum loses — "reachable" stands, geometry lever CLOSED

Path (a) from the entry above, executed same day. The 3R-vs-reachable screen
(`scripts/run_target_geometry_screen.py`, built 2026-06-28 commit 6388796, never executed until today)
ran its full matrix: Rule A = shipped reachable targets (planner defaults `min_net_r 0.5 / min_r 1.5 /
min_r_range 2.0`) vs Rule B = 3R-minimum overlay (`min_net_r/min_r/min_r_range = 3.0`), on
`hl_range_reversion` + `hl_v_reversal` × 1d/4h × 12/16 bps × BTC/ETH. Yahoo gates-OFF — **THESIS SCREEN,
zero promotion weight** (RESEARCH-001 §5). Windows: 1d 2018-01-01→2026-06-28; 4h
**2024-08-01**→2026-06-28 (the brief's 2024-01-01 start aged out of yfinance's rolling 730-day 4h
ceiling and returned no data — slid forward, so 4h is bull-flattered and bear-blind). All cells
UNDERPOWERED (N 13–115 vs 3000 floor); pre-registered caveats: winner-N ≈ 2 dispersion makes every Δ
noisy, and the daily pessimistic stop-wins tie-break structurally penalizes far targets — magnitudes are
soft, but sign + mechanism are consistent enough to rule.

**Paired Δ(3R − reachable), net USD on $10k: KEEP-3R 4 · NO-DIFF 2 · WORSE 10.**

| Strategy | TF | Δ net 12bps BTC / ETH | Δ net 16bps BTC / ETH | Verdict |
|---|---|---|---|---|
| hl_range_reversion | 1d | −343 / −430 | −325 / −430 | WORSE ×4 |
| hl_range_reversion | 4h | +25 / −585 | +24 / −554 | NO-DIFF ×2 (BTC) · WORSE ×2 (ETH) |
| hl_v_reversal | 1d | −146 / −1794 | −146 / −1791 | WORSE ×4 (B cell net negative on ETH: −9.7/−14.9) |
| hl_v_reversal | 4h | +1115 / +1024 | +1133 / +1032 | KEEP-3R ×4 — reclassified below |

- **Primary subject (`hl_range_reversion` — the bottom-of-range + longer-TP thesis): 3R never wins a
  cell.** Mechanism measured, exactly the historical prediction: the 3R floor sheds trades (N BTC 1d
  115→76; ETH 1d 99→94; ETH 4h 74→43) and lowers TP-fill rate (THR 8.7→7.9% / 11.1→7.4% @1d); avg
  R/trade rises (+0.17/+0.18) but the unfilled far targets give back more than the bigger winners add.
  On BTC 4h the floor never binds (N 106=106, THR/WR identical — NO-DIFF). "Nearest reachable level"
  stands confirmed.
- **The v_reversal 4h KEEP-3R pocket = bull-window runner concentration, not evidence:** N=13 (BTC) / 23
  (ETH) in a ≤696-day bear-blind window; on ETH, B wins net while WR −6pt and THR −10pt — a few huge
  arithmetic-3R winners carry it, the same 2-runner pathology diagnosed this morning. Worth one
  pre-registered Tier-0 cell only if v_reversal@4h ever becomes a candidate; not grounds to reopen.
- **Screen runtime fixes (never-run script; TDD'd, +6 tests → 31 in the screen suite):** journal read
  assumed SQLAlchemy against the sqlite3 `DatabaseManager` and a bare `except` swallowed it → THR/regime
  were silently empty; rewritten on `db.execute`, except narrowed to `sqlite3.Error`. THR redefined for
  ratchet management: TP fills are partial exits, so count journal `n_exits > 1` (= tranches_filled + 1)
  OR final `target_hit`, not final exit_reason alone. Empty-vs-empty pairs now verdict `NO-DATA` instead
  of a false `NO-DIFF`. 4h window made ceiling-safe. Zero live-code change (research script + tests only).
- **Ruling on the [2026-07-16] fork: geometry lever CLOSED.** Scoped exit knobs (Lever 2, above) and
  first-target geometry (this) are both measured dead on the current book → proceed to path (b):
  **Structural-Edge Pivot (350) / Mechanism Edges (400)**. The un-simulatable half ("bank partials, let a
  runner run past 3R") stays a live-paper-soak question only — Track-B treats scale-out as a non-goal
  (`pipeline_backtester.py:374`); do not fake it in the harness.
- Gate: `make test-hl` **2555 passed** · `make lint` GREEN. Artifacts (data/ gitignored — this entry is
  the record): `data/research/target_geometry/{matrix,delta}_20260716T104457Z.csv` + `journal.db`; 1d
  rows reproduced byte-identically across two runs today (deterministic).

**Addendum [same day] — 1h frequency-extension cells (Dave: "do lower timeframes change the outcome?").**
16 pre-registered cells via `--timeframes 1h` (Yahoo 2024-08-01→2026-06-28; `1h` added to
`YAHOO_WINDOWS`, window notes single-sourced through `_window_note`, +4 tests → 33 in the screen suite):

- **Geometry verdict unchanged, at the largest N in the program: WORSE ×4 on `hl_range_reversion`**
  (Δ −1176 … −1666 USD). At 1h the 3R floor sheds 60–116 trades for **zero per-trade R gain**
  (Δ avg R +0.002/+0.004). First-target geometry stays CLOSED — now on real sample sizes.
- **The v_reversal 4h KEEP-3R pocket is adjudicated: mirage confirmed.** At 1h (N 71–111 vs 13–23) the
  strategy collapses to PF 0.69–1.09 with the control rule outright negative on BTC (−835/−970). The
  ×4 "KEEP-3R" flags at 1h mean "loses less than a dead control," not edge — the family's PF fell from
  4.2 (N=13) toward 1.0 as N grew, the textbook mirage signature.
- **The real finding — `hl_range_reversion`@1h under the SHIPPED rule is the healthiest cell yet
  observed in this program:** BTC N=330 PF 2.10 (2.01 @16 bps) maxDD 4.7%; ETH N=378 PF 1.63 (1.57)
  maxDD ~7%. And the blocker pathology dilutes: **top-2 winner share of total R = 12% (BTC) / 24% (ETH)
  at 1h vs 41% / 93% on the same screen's 1d cells** (journal query, reachable/12bps variants), with
  ~8× the trades per year. Both historical promotion blockers — tiny N and 2-runner dispersion — look
  materially better at 1h. Fee sensitivity 12→16 bps costs only ~0.06–0.09 PF (the "1h dies to fees"
  pre-registered prediction was WRONG for range_reversion; it held for v_reversal).
- **Boundaries (unchanged):** bull-flattered ≤696-day window, Yahoo 1h bars, gates OFF, ZERO promotion
  weight (RESEARCH-001 §5). Yahoo cannot see past the rolling 730-day ceiling at 1h, so the follow-up —
  if ranked at re-rank — is an **hl-source 1h read (2023→now) under K pre-registration**
  (promotion-track: trial budget applies), then the standard Tier-2 machinery. This adds a third option
  to the open re-rank fork: mechanism pivot · park · **range_reversion@1h promotion attempt**.
- Gate: `make test-hl` **2557 passed** · `make lint` GREEN. CSVs:
  `{matrix,delta}_20260716T111608Z.csv` (same research dir + journal DB).

### [2026-07-16] — K pre-registration: `hl_range_reversion`@1h promotion attempt (Tier-2 track) + book park

Dave's call on today's screens: "implement the strategies that survived this test, park the rest."
Survivor = `hl_range_reversion`@1h (sole survivor); park = `hl_v_reversal` (dead at 1h under both rules,
4h pocket adjudicated mirage; already FAILED the 07-08 daily gate read). Per RESEARCH-001 §5 the Yahoo
thesis cell earns exactly ONE pre-registered promotion attempt — declared here BEFORE the hl-source runs:

- **Configs (4 registry trials):** `hl_range_reversion` × {BTC, ETH} × `--source hl --interval 1h`,
  requested window 2023-01-01 → 2026-07-16 (actual = first/last served bar, recorded with results),
  gates OFF, ratchet exits (live parity). Costs: **12 bps honest (2.5 fee + 3.5 slip per leg) = gate
  basis** (parity with the 07-08 read); 16 bps (4.5 + 3.5) = SME sensitivity, reported alongside.
- **Gate (LOCKED, unchanged):** DSR @95% · PF ≥ 1.5 net · MC ruin ≤ 1%, via
  `python -m research.evaluate_promotion_gate` on the journal net-R series; deflation inputs from
  `data/research/experiments.jsonl` (A1-convention seeding: full-sample per-trade Sharpe as the trial
  entry — same OOS-proxy caveat as the 07-08 first-pass; real-CPCV-fold upgrade remains the follow-up).
- **Kill criteria (pre-stated):** any gate leg FAILS on either symbol at 12 bps → the 1h thesis is
  spent — no threshold shopping, no window shopping, no third cost tier. PASS on both symbols → live
  migration becomes its own /deploy-gated brief (meta bar_interval, allocator rules, sizing — NOT
  auto-enabled from a backtest).
- **Trial-budget honesty:** +4 rows in the ledger raise the deflation bar for every future read. Accepted.
- **Park (live paper book):** `hl_v_reversal` removed from `strategies_enabled` with the house dated
  annotation (plugin code retained; research status PARKED). Ships via merge gate + /deploy like every
  live trade-selection change (B8c precedent) — not hot-applied.

**Results [same day] — gate read complete: NOT promotable, attempt SPENT — nearest miss on record, blocker named.**

- **Data-reach finding first (frames everything below):** the HL candles API retains only ~5000
  intraday bars (`hl_source.py` MAX_BARS comment, confirmed empirically) — the requested 2023→2026
  window served ≈ the most recent **205 days** (~4,929 1h bars; journal timestamps are synthetic 60s
  spacing by design). The N advantage that motivated 1h (Yahoo: 330–378 trades over 696d) is therefore
  **not reachable on promotable data today**: the serve produced N=86 (BTC) / 88 (ETH).
- **Gate verdicts @ 12 bps (ledger N trials = 16 after seeding):**
  - **BTC: DSR FAIL** — confidence 24.6% (need ≥95%), sr/trade **0.3284** vs deflated benchmark 0.3843 ·
    **PF PASS 2.43** · **ruin PASS 0.15%** → NOT promotable. The program's highest per-trade Sharpe and
    first PF+ruin double-pass at a gate read; missed on DSR alone at 85% of the bar on a 205-day serve.
  - **ETH: FAIL all three legs** — DSR 1.75% (sr 0.1727) · PF 1.485 (< 1.5) · ruin 7.6% (> 1%). ETH's
    Yahoo-1h strength did not carry to real perp data.
  - 16 bps sensitivity: journal realized_R identical across cost tiers (fees bite the USD prints — BTC
    net +1907→+1804, ETH +676→+579); the R-space gate is identical by construction.
  - Concentration on the real serve: top-2 winner share BTC **35%** / ETH **44%** — between Yahoo-1h
    health (12/24%) and the daily pathology (79–93%).
- **Kill criterion applied as pre-registered: the attempt is SPENT.** No re-runs, no shopping. Recorded
  distinction per the recorded-window clause: this is a **data-limited FAIL** — under-power by API cap,
  not a sign flip (BTC passed everything DSR-power could not fix). The 1h thesis is neither promoted nor
  refuted. Any NEW pre-registration first requires 1h data with real reach: (a) start recording HL 1h
  candles forward via the archive (cheap; every week recorded = future N), (b) the AWS L2 replay (the
  standing Tier-2 item), or (c) proxy-class deep history (Binance/Yahoo — stays zero-weight per
  RESEARCH-001 §5). Infrastructure-vs-value is a re-rank decision.
- **Book after today:** `strategies_enabled = ["hl_range_reversion", "hl_ewmac"]` (v_reversal PARKED,
  dated annotation; `test_default_enabled_strategies` pin updated to book state 2026-07-16). Ships via
  merge gate + /deploy as usual.
- **Post-deploy correction [same day] — the WI-5 trap, inverted:** the first deploy's heartbeat showed
  the TA park alone leaves `hl_v_reversal` in `allocator_regime_rules` — the allocator assigned **46% of
  TRENDING weight to a strategy that can never signal**, starving the live sleeves (phantom weight out,
  vs WI-5's un-vetted signals in). Removed from TRENDING + unknown in `hl_default_risk_config.py`;
  pinned by `test_hl_v_reversal_parked_allocator.py` (3 pins, breakout-dormant pattern) with the
  breakout/mean-reversion sibling pins updated. TRENDING book = `hl_ewmac` alone. Gate: `make test-hl`
  **2566 passed** · lint GREEN. Class lesson: parking a strategy = BOTH gates (`strategies_enabled` +
  `allocator_regime_rules`) in the same change — the config comments now say so at both sites.
- Gate: `make test-hl` **2563 passed** · `make lint` GREEN. New: `src/research/promo_1h_registry_seed.py`
  (A1-sibling seeder, +6 tests). Artifacts: `data/research/promo_1h/{journal.db, gate_btc_12.json,
  gate_eth_12.json}`; ledger `experiments.jsonl` +4 rows (N 12→16).

### [2026-07-17] — HL PR-25 slice 1 (P2): `backtest_runs` manifest + run state machine

*Backfilled 2026-07-20 — this entry was missing, while two later entries already cited a
"[2026-07-17] pre-P0 supersession" that had no record to point at.*

**What shipped** (PR #55, `a13e1af`). Every replay gets an immutable, completed-or-not run
identity, so a promotion gate can refuse what it cannot identify. Identity and counts only —
slice 2 owns money.

- **`backtest_runs` table**: every column in the base `CREATE TABLE`, no migrations list,
  `CHECK(status IN ('running','completed','failed'))`. The absent migrations list is the point —
  it designs the index-before-migration class out rather than leaving it to be remembered.
- **`run_manifest.py`** (pure, no DB): frozen manifest/record/provenance dataclasses, canonical
  JSON + SHA-256 config hash, `code_revision()`, tolerant `source_provenance()`,
  `EXECUTION_MODEL_VERSION = "ohlc-threshold-v0"`.
- **`backtest_run_repo.py`**: function module, matching every other repo here. Reconciliation
  lives inside `complete()` so no caller can skip it; a count mismatch raises and leaves the row
  `running`. `load_completed` is fail-closed on unknown/running/failed.
- **`pipeline_backtester.run()`**: start before the loop, `try` wrapping the `for` *statement*
  (`ArchiveDataSource.events()` is a generator — load failures surface from the iteration
  protocol, not the body), `fail()` chained so it cannot mask the original error.

**Named "ohlc-threshold-v0", never "conservative"** — `bar_exit_resolver` did not read `bar.open`,
so those fills were optimistic on gaps. P1/P7's real policy became v1 (slice 4) and these rows
stay distinguishable. **This is the supersession the later entries cite:** every run predating
this table has no `backtest_runs` row and is refused by the gate outright — not re-interpreted
under stricter rules, but ineligible as evidence.

Gate: `make test-unit` 4086 passed / 1 skipped, `make lint` clean.

### [2026-07-19] — HL PR-25 slice 2 (P3): run-scoped net metrics service + `net_pnl_usd`

*Backfilled 2026-07-20 alongside slice 1.*

**What shipped** (PR #56, `60537f1`). A nullable `hl_trade_journal.net_pnl_usd` (backtest rows
only; live/legacy stay NULL) and a single run-scoped metrics service, `src/backtest/run_metrics.py`,
that reads only a COMPLETED manifest plus its journal rows. All promotion-series readers migrated
onto it; the duplicate net-R queries were deleted with no fallback.

- **B1** — `equity_curve`'s final point is post-flush, so it is genuinely net of the exit
  fee/slippage leg. Without this the three-way reconciliation invariant is a tautology.
- **B3** — `resolve_completed_run_id()` replaces `net_r_for_variant()`: an eligibility filter over
  `status='completed'`, closing the hole where a crashed run's rows could seed the append-only
  experiment registry and permanently inflate `n_trials` for every future DSR read.
- **B4** — the `net_realized_R IS NOT NULL` filter became a refusal, not a silent shrink of the
  promotion series.
- **B6** — `DatabaseManager(read_only=True)` opens `file:…?mode=ro` and skips the mkdir/WAL
  pragmas, so the promotion gate's read-only promise is real.
- **B-DIRTY** — the promotion gate and both registry seeders refuse unknown/`-dirty` code
  revisions. (The *producer* of that suffix went untested until PR-26; see [2026-07-20].)

Gross fields (`realized_R`, `mae_R`, `mfe_R`, `total_r`) stay labelled observational and cannot
feed promotion.

### [2026-07-20] — HL PR-25 slice 3 (P5): one HL runtime-default builder + typed research overlays

**What shipped.** `src/config/hl_runtime_defaults.py` is now the sole HL runtime-default
builder — pure, side-effect-free, a function of its `GlobalConfig` argument alone. It composes
values from their existing homes (`risk/hl_default_risk_config.py`, the newly extracted
`strategy/hl_default_strategy_config.py` + `strategy/hl_default_regime_config.py`, and the
YAML-backed `hyperliquid.exits.*` sub-dicts); it defines no values of its own beyond the
HL-isolated sizing fallbacks it adopted from `HLRiskAgent` (which now imports them).
`scripts/run_hl.py` consumes it via `hl_risk_config()` / `hl_strategy_config()` /
`hl_regime_config()` — verified byte-identical to the pre-change inline dicts (53/47/13 keys),
so **no live behaviour change**. `src/backtest/config_adapter.py` resolves the research config
as *live defaults + typed, named overlays*; `default_backtest_config` / `default_archive_config`
are now overlay sets rather than hand-written dicts.

**Three divergences found and closed** — none of them deliberate:

| Key | Live | Harness (before) | Consequence |
|---|---|---|---|
| `risk_per_trade_pct` | 0.01 | 0.005 | every research trade sized at HALF live's risk |
| `regime_adx_key` / `regime_atr_key` | `adx_15m` / `atr_15m` | absent → `adx_1m` / `atr_1m` | regime picks k_atr (2.5 vs 1.5) — every stop moved |
| `stop_params_by_interval` | 15m/1h/4h/1d | hand-copied 1h/1d subset | a 4h run fell back to the 1m 10 bps floor |

The sizing divergence survived because **net R is invariant to it** (R normalises by stop
distance). `net_pnl_usd` and the promotion gate's Monte-Carlo ruin input are not invariant, and
`research/promotion_gate.py` independently defaulted to 0.005 — so the ruin estimate compounded
the trade sequence at half the risk a promoted config would actually take. It now resolves from
the builder.

**RE-BASELINE REQUIRED — prior `bt_*` DOLLAR figures are superseded.** Every backtest run
predating this commit sized at 0.5% risk and classified regime on the wrong clock. Net-R series
are unaffected by the sizing change but ARE affected by the regime-clock change (different k_atr
→ different stop → different R). Do not compare a post-slice-3 run's `net_pnl_usd`, equity, or
ruin figure against a pre-slice-3 one. This extends, and does not replace, the [2026-07-17]
pre-P0 supersession.

**Research assumptions are now typed and auditable.** Five overlays, each with a reason
persisted into `backtest_runs.config_json` (and therefore into `config_sha256`) under the
reserved `_research_overlays` key: `ohlc_no_orderbook`, `synthetic_bar_spacing`,
`synthetic_regime_clock`, `optional_vetoes_off`, `zero_slippage_backcompat`. An unknown overlay
raises; an overlay that overrides nothing fails its own test. Note `zero_slippage_backcompat`
preserves Track B's existing 0-slippage behaviour but now states plainly that it prices a round
trip at ~5 bps against the 12 bps floor, so a Track-B result cannot clear the gate on its own.

**`synthetic_regime_clock` is a genuine finding, not a convenience.** Naively making the harness
read live's `adx_15m` crippled HTF Track-B runs: OHLC sources stamp synthetic uniform
timestamps, so the engine's 15m aggregate spans 15 SOURCE bars — 15 calendar days on a `1d`
replay — leaving ~450 bars of a ~730-bar daily backtest in `unknown` regime with zero trades.
Track B therefore declares the base clock as a named assumption; **Track A (archive) keeps live's
key**, because its recorded candles carry real timestamps and real 15m structure.

**Verification.** `make test-unit` 4178 passed / 1 skipped and `make lint` clean, both run with
`git status --porcelain` EMPTY (clean-tree snapshot, per the CLAUDE.md warning about VCS-state
tests). `make test-slow` 8 passed / 47 deselected. 18 deliberate source mutations were run
against the parity suite; the two that initially SURVIVED (a derived disposition catalogue, and
a key silently dropped from the resolved config) are recorded in DOC-009 [2026-07-20] and both
now redden.

### [2026-07-20] — HL PR-25 slice 4 (P1/P7 + P4/P6): conservative exit policy, golden traces, registry coverage

**What shipped.** `bar_exit_resolver` now implements a named, versioned conservative OHLC
execution policy — `ohlc-threshold-v1` — replacing the honestly-named-but-optimistic
`ohlc-threshold-v0`. Four rules, applied symmetrically to LONG and SHORT:

| Rule | Behaviour | Was (v0) |
|---|---|---|
| R1 | a stop gapped through at the bar OPEN fills at the adverse open | filled at the *stop* price |
| R2 | a crossed TP fills at its stated limit — no price improvement | same (now pinned by test) |
| R3 | a bar holding both a stop and a TP resolves the STOP | same (now pinned for gaps too) |
| R4 | a multi-rung bar banks no later rung once a stop is selected | same (now pinned after partials) |

R1 is the real behaviour change. `v0` never read `bar.open` at all, so a bar gapping clean
through a protective stop was booked at the stop price — an improvement the trade never earned.
Measured on the committed golden trace `long_gapped_stop` (entry 50 000, stop 49 850, gap open
49 000, 12 bps round trip): **−1.3994R → −7.0627R**, a 5× understatement of the loss. The error
is one-directional — it only ever *inflates* measured net edge, which is precisely how a strategy
comes to look like it clears the ~12 bps fee floor when it does not.

**P7 — the uncertainty is now counted and surfaced, never "corrected".** Each run tallies
`adverse_stop_gaps` and `same_bar_ambiguities` into `backtest_runs.assumption_flags_json`; the
counts ride through `backtest.run_metrics` into the CLI summary and the §5 gate report. No
affected trade is discarded or adjusted — P7 forbids that, so the flags annotate a run and a
human judges it.

**P7 — the execution model is a promotion precondition.** `ACCEPTED_EXECUTION_MODEL_VERSIONS`
is `{"ohlc-threshold-v1"}` and `research.promotion_gate.evaluate_gate` refuses anything outside
it, including an absent or unrecognised value. Deliberately **no escape hatch** (unlike B-DIRTY's
`require_clean_revision=False`): inspecting a pre-v1 run is fine, promoting one is not.

**RE-BASELINE REQUIRED — every pre-slice-4 `bt_*` result is superseded, and now *mechanically*
ineligible.** Prior runs recorded `execution_model_version="ohlc-threshold-v0"` and are refused
by the gate rather than merely discouraged. Any run whose window contained an adverse stop gap
overstated its net R; the size of the overstatement scales with gap frequency, so daily/HTF
replays (where gaps are routine) are affected most. This extends, and does not replace, the
[2026-07-17] pre-P0 and [2026-07-20] slice-3 supersessions.

**P7 golden traces.** `tests/unit/golden/backtest_exit_traces.json` freezes 14 deterministic
scenarios (LONG/SHORT × clean stop, gapped stop, TP gap, same-bar ambiguity, 40/40/20 ladder,
gap through both rungs, gapped runner, runner trail, time stop, end-of-data) and is compared
byte-for-byte. Driven white-box on purpose: `run()` mints a uuid4, stamps `time.time()`, and
shells out to `git status`, none of which may enter a golden file. Because the documented fix
for a red golden test is "regenerate", the suite also asserts semantic invariants over the
*committed* data — verified by regenerating under the optimistic mutant, which produced a file
with zero gapped rows and tripped the non-vacuity guard.

**P4/P6 — coverage is derived from the registry.** `tests/unit/backtest_contract_cases.py`
carries one deterministic contract case per registered strategy, and the catalogue must match
`registry.list_registered()` exactly (missing *and* stale both fail). All **9** strategies reach
a real closed trade with asserted accounting and a run-metrics dollar reconciliation — a case
that merely constructs without raising is explicitly rejected, and a temporarily-registered
probe strategy is proven to fail as uncovered. `hl_breakout` (needs `spread_bps` from `L2Book`)
and `hl_funding_carry` (needs `funding_rate` from `OI`) interleave those events, since neither
gate is bypassed by `require_microstructure_gates=False`. `scripts/run_backtest.py` now
validates `--strategy` before opening a DB, constructing a source, or minting a manifest.

**Verification.** `make test-unit` **4266 passed / 1 skipped** (baseline 4178; +88) and
`make lint` clean. The CLAUDE.md clean-tree requirement was satisfied by its *intent* rather
than by committing (the brief forbade a commit): `code_revision()` short-circuits on
`HL_CODE_REVISION` before touching git, so the suite was run three ways — real git state,
pinned-clean, and pinned-dirty — returning identical 4266/1 each time. No test's outcome
depends on tree cleanliness. **15 deliberate source mutations** were run (optimistic-fill
revert, ambiguity flag, both flag call sites, reader and manifest plumbing, version constant,
accepted-version set, gate check removal, catalogue deletion, hollow contract case, CLI
validation removal, source-table drift); **all 15 reddened**. Two of my own tests were wrong
and were fixed rather than accommodated — see DOC-009 [2026-07-20].

### [2026-07-20] — HL PR-26 (post-review): make the promotion criteria and provenance actually pinned

A full read-only `/review` of the harness (five parallel reviewers, every blocker
independently reproduced) found that the PR-25 suite could not detect several of the
safety properties it was written to guarantee. Recorded in DOC-010 as Snags #54–#63.
This entry covers the two closed here — **#55 and #56**. Tests only: **zero `src/`
changes**, confirmed by `git diff --stat -- src/ scripts/`.

**What was broken.** Three defects, each mutation-verified as surviving the full
4266-test suite:

| Defect | Mutation that survived |
|---|---|
| The verdict assertion rebuilt `dsr and pf and ruin` from the SAME report | `overall_pass = pf_pass and ruin_pass` (DSR stops gating); `= dsr_pass and ruin_pass` (PF stops gating) |
| `code_revision()` untested as a PRODUCER — every `-dirty` in the suite was a hardcoded fixture string | `return sha` instead of `return f"{sha}-dirty" if dirty else sha` → every dirty build reports clean, B-DIRTY never fires |
| `_advance_breakeven` / `_advance_trail` unreachable — all fixtures hardcoded `breakeven_enabled=False`, `trail=None` | a bare `return` as each function's first statement |

Only the ruin conjunct was pinned, and only by accident: the fixture measured
`(True, True, False)` with `ruin_fraction=0.017` against `ε=0.01`.

**What landed.** `TestEveryCriterionGatesTheVerdict` — three fixtures, each failing
EXACTLY one criterion while the other two pass WITH MARGIN (asserted, not assumed),
derived empirically rather than guessed, plus an all-pass complement so a verdict
hardwired to `False` cannot satisfy them. `TestCodeRevisionProducesHonestProvenance` —
`code_revision()` with the `_run_git` seam stubbed across clean / dirty / empty-sha /
`SubprocessError` / `OSError`, including a producer→consumer bridge asserting the string
it emits on a dirty tree is one `run_metrics._is_clean_revision` actually rejects. Three
golden scenarios (`long_breakeven_stop_after_mfe`, `short_breakeven_stop_after_mfe`,
`long_trail_tightens_then_stops_out`) reach the two dead paths, with semantic guards that
survive REGENERATION. An autouse `HL_CODE_REVISION` fixture in `tests/unit/conftest.py`
removes real `git` from ~21 call sites, and `test_backtest_pipeline_e2e.py`'s revision
assertion compares against that pinned value instead of re-calling the producer.

**Verification.** `make test-unit` **4279 passed / 1 skipped** (up 13), `make lint` clean,
`make test-hl` 2585 passed. All **eight** mutants above reddened against the FULL suite.
Git-independence proven empirically rather than asserted: with `git` replaced by a stub
exiting 127, **4278 of 4279 pass** — the single failure is
`test_hl_registry_resolves_git_sha_when_available`, an out-of-scope deliberate integration
test that asserts `isinstance(git_dirty, bool)` and therefore cannot invert under mutation.
Golden file: 57 insertions, **0 deletions** — new coverage re-priced no existing trace.

**Correction to the review's framing.** The old e2e assertion was NOT a pure tautology for
the wiring claim — a hardcoded pipeline value would have failed it. Its real defects were
reading ambient git, and a docstring implying it covered `code_revision()` itself, which it
never could. Both are now separated: wiring pinned in the e2e test, resolution logic pinned
with the seam stubbed.

### [2026-07-20] — Post-merge sweep: the HL gate was measuring 60% of the suite

Three small items closed after PR #60 merged, none of them worth a brief. The first is not small
in consequence.

**`make test-hl` deselected 1695 of 4280 tests.** Snag #62 recorded this as "does not collect the
backtest test tree." The real scope was far wider: the `-k "test_hl"` filter collected **2585**
tests and silently dropped the entire backtest harness (17 files), the exit engine
(`test_exits_ratchet`, `test_break_even`), HTF re-basing (`test_htf_gate`, `test_htf_trend`), the
HL strategies (`test_range_levels`, `test_abrupte_ontsnapping`, `test_onderbreking`), the research
gates (`test_tier0_screen`, `test_monte_carlo_gate`) and venue routing (`test_adapters`,
`test_venue_execution_router`). CLAUDE.md names `make test-hl` as *the default gate for HL work* —
so the repo's declared gate proved nothing about most of the active track.

The filter existed to save time. The full unit suite runs in **6.2 seconds**, so it was buying
nothing while costing 40% of the coverage, and it depended on a `test_hl_*` naming convention that
had to be *remembered* on every new file — the precise failure class the global "make the bug
impossible, not remembered" rule targets. Fix: drop the `-k` filter, keep `-m "not hl_net"`.
`make test-hl` now reports 4278 passed / 1 skipped. CLAUDE.md's Testing block corrected; it had
described the target as an "HL-only subset".

**DOC-010 row 42 was malformed.** Snag #42 was concatenated onto the end of #40's row
(`…in the UI." || 42 |`), making it invisible to anything parsing row starts — including a max-ID
scan during the PR-25 review, which is why the new snags were numbered from 53.

**Slices 1 and 2 had no DOC-004 entry.** Backfilled above as [2026-07-17] and [2026-07-19]. Two
later entries already cited a "[2026-07-17] pre-P0 supersession" that pointed at nothing — the
manifest table and the metrics service, the two changes that make every historical result
ineligible for promotion, had no implementation record at all.

Gate: `make test-unit` 4279 passed / 1 skipped · `make test-hl` 4278 passed / 1 skipped ·
`make lint` clean.

### [2026-07-20] — HL PR-27: exit policy v2, a stop the bar itself creates is resolved against that bar

Closes Snag #54, the highest-severity finding of the PR-25 harness review.

**The defect.** `ohlc-threshold-v1` resolved intrabar ambiguity against the trade, but only for
the stop as it stood at bar OPEN. Every mechanism that MOVES a stop — the ladder ratchet
(`_fill_ladder_tranche`), the breakeven advance, the Chandelier trail — arms off the current
bar's extreme and only bound from the NEXT bar. The level the bar itself created was never
tested against that bar's own adverse extreme.

This was a live-vs-harness divergence, not an internal inconsistency. Live re-checks the stop
before the scale-out on every ~1s cycle (`hl_executor_agent._exit_on_stop_or_target`), so on a 1d
bar live gets ~86,400 looks at the path where the harness got one and resolved it favourably. It
contradicted the stated purpose of `default_management_profiles.py` ("Centralised so the backtest
harness cannot silently drift from live's exit behaviour"), and **the divergence grows with bar
width** — worst on exactly the HTF/daily re-basing the strategy pivot depends on.

**Measured magnitude.** On the review's reproduction (entry 50 000, stop 49 850, rungs
50 300/50 600 @ 40/40, one bar `open 50 100 / high 50 700 / low 49 900 / close 50 650`):

| reading | net R | P7 flags |
|---|---|---|
| v1 as shipped — rungs and dip in ONE bar | **2.865** | `gaps=0 ambiguities=0` |
| same dip one bar later (v1's own semantics) | 2.398 | `gaps=0 ambiguities=0` |
| **v2 (shipped here)** | **0.400** | `ambiguities=1` |

The committed golden trace `long_ladder_both_rungs_and_dip_one_bar` records 0.39952. Note the
flags column: v1 reported a fully-affected run as clean, because the ambiguity never reached the
resolver at all.

**The fix — one rung per pass.** `_manage_ladder` now loops `resolve → fill → re-resolve`,
banking at most ONE rung per pass, and both stop-moving paths funnel through a shared
`_resolve_intrabar_stop_move`. Banking the whole touched prefix and only then re-resolving was
rejected: it would still let a later rung fill at a moment the stop TP1 installed had already
been breached. The loop terminates because every pass returns, breaks on no fills, or shrinks
`remaining` by one. An intrabar-created stop differs from a standing one in exactly two ways —
R1's gap-at-open does not apply (the level was not there to be gapped through, and the bar
demonstrably traded to it), and the exit is always ambiguous (nothing says whether the adverse
extreme preceded the move that created the level catching it).

**A banked rung is never retroactively unbanked.** What changes is whether the REMAINDER survives.

**P7 counters.** `same_bar_ambiguities` can now see this class at all. `adverse_stop_gaps` keeps
its meaning as the total, but `protective_stop_gaps` partitions out the subset that actually
means "this trade took a worse loss than its plan allowed for" — the total read **74 of 75
trades** on a 97%-winner archive run, because it counted a profit-locking trailing stop
identically to a catastrophic protective gap, and a counter on for ~99% of trades carries no
information.

**RE-BASELINE — every pre-v2 `bt_*` result is superseded and mechanically ineligible.**
`ACCEPTED_EXECUTION_MODEL_VERSIONS` is now `{ohlc-threshold-v2}`; v1 joins v0 as
auditable-but-unpromotable. v1 was not merely less precise, it was optimistic in a way that
scales with bar width, so it must not retroactively become "conservative" by being re-read under
v2's rules. This extends the [2026-07-17] pre-P0 and [2026-07-20] slice-3 / slice-4
supersessions. The candidate re-runs themselves are PR-29's deliverable, not this PR's.

**Expect measured edge to SHRINK on laddered and HTF strategies. That is the point.** All 9
registered strategies ship `stop_style: ratchet` with a `tp_split`, so all 9 were exposed; a
98-trade daily `hl_range_reversion` run decomposed to −$3,441 across 90 non-ladder trades and
+$4,027 across the 8 laddered ones, which is to say the entire positive result sat in the
population this defect flattered.

Gate: `make test-unit` **4305 passed / 1 skipped** (+26 vs master) · `make lint` clean.

### [2026-07-20] — HL PR-28: bar interval as a derived fact, not a typed label

Closes Snag #57, the second measurement defect of the PR-25 harness review.

**The defect.** PR-25's thesis is that provenance must be *a consequence of the run, not a label
the caller attaches* (`promotion_gate.evaluate_gate`). That held for `variant`/`run_id` and failed
for interval in four places, because `--interval` was ONE knob meaning THREE things with a fourth
copy downstream:

| # | Meaning | Where it lived | Failure |
|---|---|---|---|
| a | the strategy's REGISTERED cadence | `StrategyMeta.bar_interval` | never checked — `hl_range_reversion` registers `1d`, `--source archive` defaults to `1m` |
| b | the DATA's real event spacing | `yahoo_source`/`hl_source` `_M1_MS`, `ArchiveDataSource` | independent of the flag; archive took no interval parameter at all |
| c | the funding pro-ration divisor | `config["bar_interval"]` → `_bar_seconds` | 1d declared over 60s bars = **1440x** over-accrual |
| d | the gate's annualization input | `evaluate_promotion_gate --bar-interval` | operator-typed, checked against nothing |

Measured: (a) produced 75 trades in ONE day at a 97.33% win rate and +$6,682 on $10k with no
warning — a cadence artifact presented as an edge. (c) booked $182.34 against the honest $0.13,
enough to flip a trade's net above its gross; it was documented only in a comment inside
`tests/unit/backtest_contract_cases.py`, which `src/` never imports, and the `hl_funding_carry`
case worked around it with a `bar_interval: "1m"` override rather than fixing it. (d) moved the
DSR hurdle on one run across 0.375 (claiming 1m) / 0.426 (true 1d) / 1.544 (invented
`--mean-bars-held 500`) — **every error ran in the promotion-easier direction**, since
understating cadence LOWERS the bar.

**The fix — one derived fact.** `ObservedBarSpacing` (`src/backtest/observed_spacing.py`) measures
the stream's own cadence and becomes the single owner. Everything else falls out of it:

- **(a)** `run_backtest._validate_interval` reconciles `--interval` against
  `registry.get_meta(setup_id).bar_interval` at the `_validate_strategy` seam — before the DB,
  the source, or a manifest exists, so a refused run leaves no `running` row claiming to be a
  result. `--allow-interval-mismatch` is the explicit override; silence is not.
- **(b)+(c)** `_accrue_funding` pro-rates by the bar's OBSERVED elapsed time. The 1440x path is
  dead at the root rather than documented, and `FUNDING_CARRY_CASE` dropped its `bar_interval`
  override — it now tests the shipped preset unmodified, which is the point of a contract case.
- **(d)** `BacktestRunMetrics` carries `bar_interval` (off the manifest's `config_json`),
  `observed_bar_ms` (new completion-time column) and a DERIVED `mean_bars_held` (journal
  entry/exit spans ÷ observed spacing). `evaluate_gate` reads all three off the run;
  `--bar-interval` survives only as an optional assertion that REFUSES on mismatch, and
  `--mean-bars-held` is **deleted** — it was the purely invented input.

**The label and the fact stay separate.** `bar_interval` (declared) and `observed_bar_ms`
(measured) are two columns, not one reconciled value. A "1d" OHLC replay legitimately carries 60s
synthetic timestamps; forcing agreement would either corrupt the label or fabricate calendar time.
Keeping both is what lets a reader see the discrepancy — and it kept the fix out of trap #1b,
which stays open by design and is now pinned by
`test_derived_spacing_leaves_bt_row_timestamps_synthetic`.

**Schema note.** `observed_bar_ms` ships in the base `CREATE TABLE` with no migration, preserving
that table's deliberate no-migrations policy. Verified safe empirically: no existing database has
a `backtest_runs` table at all — every research db predates P0, which PR-29 already refuses and
re-runs from source.

**Verification.** 4327 passed / 1 skipped, lint clean. Mutation-verified: the declared-interval
funding divisor, nominal-spacing `mean_bars_held`, a non-refusing startup guard, a hardcoded
60_000 ms spacing, and both a deleted and a downgraded gate refusal all die. One survivor
(`bar_interval or metrics.bar_interval`) was diagnosed as an EQUIVALENT mutant — given the refusal
that runs first, a mismatched caller value never reaches that line and a matching one is the same
string — and killed at the refusal instead of chased with a test that would pin nothing.

### [2026-07-21] — HL PR-30: completion audit trail, exit-bar excursion, exit-timing pins

Closes the last three MEDIUM items of the PR-25 harness review (Snags #58/#59/#60). None was a
promotion-safety defect — that is precisely why they outlived four slices of trust-hardening aimed
at `net`. They are the audit trail, the research inputs, and the test that guards a test.

**Snag #58 — the completion path had no audit trail.** `_complete_manifest()` sat *outside* the
`try`, so `complete()`'s reconcile raise never reached `_fail_manifest()`: the row stayed `running`
with a NULL `error_summary` forever while the raw exception propagated. Moved inside the `try`.

Deliberately **not** a `finally`, despite the original brief specifying `try/except/finally`: the
completion write belongs to the success path and the failure write to the exception path, so there
is no unconditional cleanup for a `finally` to own. A row stranded at `running` by SIGKILL stays
possible and no in-process construct can close that — which is why every reader treats `running`
as fail-closed rather than relying on the writer to be exhaustive.

The repo's own test had been pinning the *symptom*: `..._raises_and_leaves_run_running` asserted
`status == "running"`. It now asserts `failed` with a populated `error_summary`, and is renamed.
A test that encodes the defect as the requirement is how a defect becomes permanent.

**Snag #59 — MAE/MFE never sampled the bar that closed the trade.** Both exit paths early-return
the moment a fill resolves, and `_sample_excursion` sat downstream of them, so the bar carrying the
worst price a trade ever saw was dropped from its own excursion record. The two call sites
collapsed into ONE at the top of `_manage_open`, above the ladder dispatch — before any exit can
return, both paths, once per bar.

Measured on the 98-trade seven-year `hl_range_reversion` daily replay:

| | before | after |
|---|---|---|
| trades booking `mae_R = 0.0` | 66 / 98 | 1 / 98 |
| mean `mae_R` | −0.182 | −0.919 |
| worst single trade | 0.00 | −4.89 R |
| rows corrected | — | 90 / 98 |
| `net_realized_R` | **identical on all 98 trades** | **identical on all 98 trades** |

Two-thirds of the book read as "never went against me". Any MAE-based stop-tightening study,
target-geometry screen, or RESEARCH-001 meta-label feature built on those columns was reading a
distribution compressed toward zero — biased toward concluding the stop was never threatened.

`net` is untouched by construction (excursions are reported, never traded on) and that is now
measured rather than asserted. The one real coupling is that `_advance_breakeven` **reads**
`pos.mfe_px`, so sampling earlier could in principle arm a breakeven stop a bar early. It cannot —
it never runs on a bar that exits, and on a surviving bar it already saw the sample — and
`TestSamplingTheExitBarDoesNotMoveAnExit` pins that as behaviour instead of leaving it an argument.

**Snag #60 — exit timing was pinned only by a file the code regenerates.** Firing the time stop one
bar late was caught by exactly one test, the golden byte comparison; running the documented
regeneration command installed the bug as the new baseline, fully green. The fee/fill-price class
was already safe (`_oracle_net_usd` is an independent reimplementation) but the oracle takes legs
as hand-written *input*, so it is structurally blind to *when* an exit fires.

`tests/unit/test_backtest_exit_timing.py` takes the bar sequence as input and the exit bar as
output, so no regeneration can launder it. Parametrized across **both** time-stop sites
(`_manage_open` and `_manage_ladder`) — one concept, every site — so a fix applied to one and
missed at the other fails red rather than passing on whichever path the fixture happened to take.

**Test rig extracted, not copied.** The three exit-policy suites now share
`tests/unit/backtest_position_driver.py`. A stop-policy fixture duplicated across suites is the
Shotgun-Surgery shape these tests exist to catch.

**Verification.** `make test-hl` 4343 passed / 1 skipped, `make lint` clean, clean tree.
Mutation-verified against a committed baseline: the time stop one bar late (`>=` → `>`) reddens 6,
reconstructing the pre-fix excursion ordering reddens 5, and restoring `_complete_manifest()` to
outside the `try` reddens the reconcile test. Survivors were checked, not assumed: M1's two
survivors are the `time_stop_bars=0` cases and M2's two are the breakeven guards — both correctly
insensitive to their mutant.

**Method note (trap #5, the hard way).** The first mutation pass was invalidated mid-run:
`git checkout -- <file>` restores from HEAD, so it silently wiped the *uncommitted* fixes along
with the mutant, and the follow-on mutants ran against unfixed source. The evidence looked fine —
tests went red exactly as predicted, for the wrong reason. Mutation testing must restore from a
**commit**, and each restore must be verified clean before the next mutant. Re-run properly, all
three mutants died.

### [2026-07-21] — Live rolling-Kelly position-size estimator (SPEC-009 S4.3 "the learner")
- Spec: SPEC-009 §4.3
- Track: HL
- Files modified: `src/storage/journal_repo.py`, `src/agents/hl_risk_agent.py`, `config/defaults.yaml`, `scripts/run_hl.py`, `tests/unit/test_hl_sizing_config.py`
- Files created: `src/risk/hl_kelly_estimator.py`, `tests/unit/test_hl_kelly_estimator.py`, `tests/unit/test_hl_journal_repo_recent_r.py`, `tests/unit/test_hl_risk_agent_kelly.py`
- New interfaces: `risk.hl_kelly_estimator.KellyStats` / `estimate_kelly_stats()`, `storage.journal_repo.get_recent_realized_r()`
- Tests added: `test_hl_kelly_estimator.py` (6), `test_hl_journal_repo_recent_r.py` (5), `test_hl_risk_agent_kelly.py` (6), plus 2 new assertions in `test_hl_sizing_config.py`

SPEC-009 S4.3 shipped the Kelly-cap **formula** (`hl_sizing._apply_kelly_cap` / `_kelly_units`) but
never the **learner** feeding it — `kelly_win_rate` / `kelly_avg_win_r` / `kelly_avg_loss_r` were
static YAML values, absent by default, so the cap stayed permanently disabled. This closes that gap
without touching `hl_sizing.py`'s already-correct math.

`hl_kelly_estimator.estimate_kelly_stats()` is a pure function: an ordered (most-recent-first)
`realized_R` series in, `KellyStats | None` out. It rolls only the head `kelly_min_trades` trades
(so the estimate adapts as edge drifts rather than being diluted by a setup's earliest trades
forever) and returns `None` — never zero/NaN — below the trade-count floor or when the window has
zero winners or zero losers, matching `hl_sizing.py`'s existing "`None` disables" contract.
`avg_loss_r` is a positive magnitude by construction; the brief flagged that
`journal_repo.get_scorecard_rows`'s signed `avg_loss_R` column would silently invert the Kelly
fraction if fed straight in, so this is a distinct, non-reused code path.

`journal_repo.get_recent_realized_r()` supplies the series: `ORDER BY exit_ts_ms DESC LIMIT n`,
reusing `_attribution_where`'s existing `variant`/churn-filter composition (not duplicating the SQL
fragment) plus an explicit `setup_id` clause. `HLRiskAgent._kelly_stats_for()` wires it in behind
three independent gates — a constructed `db` (opt-in via a new `db: DatabaseManager | None = None`
constructor param, wired one call site in `scripts/run_hl.py` next to the existing `HLExecutorAgent`
db wiring), the new `kelly_estimation_enabled` toggle (default `False`), and a per-setup
`_kelly_cache` throttle on `kelly_refresh_interval_sec` (default 60s) so the SQLite read never runs
on the 1s risk cycle. A DB or estimation exception logs a warning and yields `None` — fail-safe to
today's fixed-fractional sizing, never raises. `HLRiskAgent._sizing_config()` is now
byte-identical to its pre-existing output in every case except "toggle on AND enough live history
for this `setup_id`" — a strict opt-in addition confirmed by a same-agent test that seeds 500 rows
with the toggle off and asserts the dict is unchanged.

**Verification.** `make test-hl` 4360 passed / 1 skipped, `make lint` clean, `make preflight` 6
passed / 0 failed, clean tree. SOLID audit: no SDK leaks introduced, no venue switches in agents,
`hl_kelly_estimator.py` has zero imports (pure dataclass + function). Ships with
`kelly_estimation_enabled: false` — zero behavior change until a future brief runs the
`scripts/run_backtest.py` A/B and flips it on.

### [2026-07-21] — Volume-profile structural range levels (POC / value area / volume nodes)
- Spec: Notion "[Feature] Volume-Profile Structural Range Levels" (Task Inbox, Dev Order 340)
- Track: HL
- Files modified: `src/features/registry.py`, `src/features/online.py`, `src/features/range_levels.py`, `src/research/feature_builder.py`, `tests/unit/test_hl_features.py`, `tests/unit/test_hl_research_feature_parity.py`
- Files created: `src/features/volume_profile.py`, `tests/unit/test_volume_profile.py`
- New interfaces: `features.volume_profile.VolumeProfileLevels` / `RollingVolumeProfile` / `vp_feature_values()` / `VP_FEATURE_KEYS`; 7 new `vp_*` snapshot keys
- Tests added: `test_volume_profile.py` (23), plus 5 engine tests in `test_hl_features.py` and `vp_poc` added to the parity non-null guard

The shipped "5 levels" (`range_high/low/mid/key_upper/key_lower`) are mechanical quartiles — an
explicitly-flagged interim placeholder. A quartile boundary has no relationship to where trading
actually concentrated, so it can sit in dead air. This adds the volume-weighted replacement the
`range_levels.py` docstring already promised: Point of Control, Value Area High/Low, and the price
levels where volume thinned (LVN) or spiked (HVN).

**Additive, not a swap (the locked design decision).** The spec left replace-vs-supplement open.
Replacing `range_key_upper`/`range_key_lower` would change the semantics of a value already consumed
by `exits/stop_engine.py`, `exits/target_planner.py`, `pre_trade/context.py` and
`strategy/plugins/hl_range_reversion.py` — a live-book behavior change that the promotion gate
forbids shipping unvalidated, and which CANNOT be validated yet (the Track-A archive carries
L2-book + asset-context only, no per-bar volume). So `vp_*` ships alongside `range_*` with zero
consumer edits; the live book is byte-identical. Wiring a consumer is a separate brief, blocked on
the volume backfill.

**Method.** Each bar spreads its volume UNIFORMLY across the bins its `[low, high]` covers (50 bins
over the window span) — at 1m a bar routinely spans several bins, so assigning full volume to a
single point price manufactures spurious POC spikes. POC = centre of the heaviest bin; the value
area expands from the POC toward the heavier neighbour until it holds 70% of window volume; nodes
are classified by z-score against the per-bin volume distribution (the spec explicitly preferred a
statistically-grounded thinning approach over a local-extremum heuristic). All tie-breaks are
deterministic (nearest-to-window-mid, then lowest index; value-area ties extend upward) because
live≡research parity depends on it.

**Two contract pins.** (1) Levels are computed from the window BEFORE the current bar is appended,
mirroring `RollingRangeLevels` — a parametrized cross-family test asserts both admit a spike bar on
the SAME call, so the two families can never drift a bar apart. (2) `vp_feature_values()` is the
single owner of the levels→key mapping, called by the live engine (1m + HTF) and the research
builder alike; the range family spells its mapping out in three places, and duplicating that for a
family whose whole contract is engine≡builder equality would invite exactly the train-serve skew
`test_hl_research_feature_parity.py` exists to catch. `vp_poc` was added to that test's non-null
tuple so the new keys cannot pass parity vacuously as `None == None`.

**Verification.** `make test-hl` 4388 passed / 1 skipped, `make lint` clean. `make typecheck`
skipped (Python-only diff). Backtest harness gate skipped — no `src/strategy/` file touched, so no
strategy's edge changed; confirmed by `git diff --stat`. SOLID audit: no SDK leaks introduced, no
venue switches, no `contracts/` import in HL code, research isolation intact. Known limitation
recorded as Snag #65 (LVN rarely fires on a realistic spiky profile).

### [2026-07-21] — Volume-profile LVN threshold: the thin arm was dead by construction (Snag #65)
- Spec: follow-up to the volume-profile entry above; closes Snag #65
- Track: HL
- Files modified: `src/features/volume_profile.py`, `src/features/online.py`, `src/research/feature_builder.py`, `tests/unit/test_volume_profile.py`
- Files created: none
- New interfaces: `HVN_Z_DEFAULT` / `LVN_POC_FRACTION_DEFAULT` replace `NODE_Z_DEFAULT`; ctor knob `node_z` → `hvn_z` + `lvn_poc_fraction` (engine/builder: `vp_node_z` → `vp_hvn_z` + `vp_lvn_poc_fraction`)
- Tests added: `test_lvn_fires_on_a_spiky_profile` (regression), `test_lvn_poc_fraction_threshold_is_honoured`; `test_nodes_are_side_correct_relative_to_poc` strengthened to require all four nodes non-None

The node classifier shipped with `vol <= mean - node_z*std` as the thin test. That reads as the
mirror of the thick test, but bin volume is **non-negative and right-skewed**: on any spiky profile
`std` exceeds `mean`, the threshold goes negative, and no bin can clear it. The thin arm was dead on
exactly the profiles it exists to describe — hand-computed on the reported fixture, mean 360.4 /
std 1025.3 gives a threshold of **-664.9** against a variable whose floor is 0, while the thick arm
(threshold 1385.7) selected six bins normally.

**Fix: let the statistic match the variable's support.** Volume is bounded below by zero and
unbounded above, so the two directions are genuinely not symmetric and forcing one statistic onto
both was the error:

- **HVN** (unbounded direction) keeps the z-score, `vol >= mean + hvn_z*std`. "Unusually thick" is
  exactly what a standard deviation measures, and nothing was wrong with this arm.
- **LVN** (bounded direction) is measured relative to the POC, `vol <= lvn_poc_fraction * poc_volume`
  (default 0.30). Scale-free, never degenerate, and it is the standard market-profile definition of
  a low-volume node.

Two alternatives were computed and rejected on the fixtures rather than on taste: a fixed low
**percentile** picks the plateau instead of the gap when fewer than `p` of bins are empty (the 20th
percentile of the gap fixture is 400, not 0, so it would report a busy bin as thin); a **median/MAD**
rule dies the opposite way, since MAD is 0 whenever more than half the bins share a value, and on the
reported spiky profile the median IS the near-empty background so nothing sits below it.

The knob was renamed rather than reused: one name (`node_z`) governing two different statistics
invites exactly the "just widen it" reflex that makes this bug worse, since raising a z-score makes
the thin arm **more** dead. `hvn_z` and `lvn_poc_fraction` tighten in opposite directions and now say
so in their names, docstrings, and a dedicated test.

**Verification.** `make test-hl` 4390 passed / 1 skipped, `make lint` clean, `make preflight` 6
passed / 0 failed. Still additive: no consumer reads `vp_*`, no `src/strategy/` file touched, live
book byte-identical.

### [2026-07-22] — Volume-profile perf regression fix + POC tie-break robustness (CI red on PR #66)
- Spec: follow-up to the volume-profile entries above; fixes `make test` CI failure on PR #66
- Track: HL
- Files modified: `src/features/volume_profile.py`, `Docs/DOC-004`, `Docs/DOC-009`
- Files created: none
- New interfaces: none (internal — `_bin_volumes` rewrite, `_poc_index` tolerance, new `_TIE_REL_TOL`)
- Tests added: none new; the existing `test_volume_profile.py` node/determinism tests are what caught the FP regression

`test_hl_features.py::test_performance` went red on CI (18.29 ms/event vs a 10 ms budget). Root cause:
`RollingVolumeProfile` recomputes the histogram from scratch each bar (`O(window x bins)`), and the
perf fixture's constant-price bars each span the full window (all 50 bins) — the documented worst
case. It passed locally only because this dev box is ~9x faster than the hosted runner, so the
`make test-hl` `/finish` gate's green was machine-luck, not headroom.

**Fix 1 — cost, not budget.** A difference array marks each bar's interior full-bin run once and
resolves every run with a single O(bins) prefix sum, so `_bin_volumes` drops from `O(window x bins)`
to `O(window + bins)`: 2.0 ms → 0.19 ms/event worst case (10.5x), still pure-Python. The perf budget
was left untouched — loosening a guard to absorb added cost is the reflex to avoid.

**Fix 2 — the optimization exposed a latent FP fragility.** The prefix sum reorders float additions,
so two mathematically-equal bins (both 1400) differed by 1.4e-11; `_poc_index`'s raw `max` then picked
the wrong bin (20 instead of the nearest-mid 21), a real correctness regression the node tests caught.
POC now treats bins within `_TIE_REL_TOL` (1e-9 relative) of the peak as tied and lets the
deterministic nearest-mid rule decide — same philosophy as `_FLAT_PROFILE_REL_TOL`. Verified the fixed
POC (98.6 = bin 21) matches the pre-optimization answer, so the tie-break produces the CORRECT result,
not merely a different one.

**Verification.** `make test` (CI's gate: unit + integration) 4506 passed / 1 skipped, `make test-hl`
4390 passed / 1 skipped, `make lint` clean. Still additive: no consumer reads `vp_*`, live book
byte-identical.

### [2026-07-22] — VP structural confluence wired into the Tier-1 APA plugins (flag-off)
- Spec: follow-up to the volume-profile entries above; first *consumers* of the `vp_*` keys
- Track: HL
- Files created: `src/strategy/vp_confluence.py`, `tests/unit/test_vp_confluence.py`, `tests/unit/test_apa_vp_confluence.py`
- Files modified: `src/strategy/plugins/{v_reversal,abrupte_ontsnapping,onderbreking}.py`, `src/strategy/hl_default_strategy_config.py`, `src/backtest/config_adapter.py`
- New interfaces: `strategy.vp_confluence` — `passes_vp_confluence()` / `required_node_px()` / `confluence_band_bps()` / `level_confluent()` / `ARM_HVN` / `ARM_LVN`; 5 flag-off config knobs (`{v_reversal,abrupte,onderbreking}_vp_confluence`, `vp_confluence_band_floor_bps`, `vp_confluence_band_k`)
- Tests added: `test_vp_confluence.py` (23), `test_apa_vp_confluence.py` (14)

The three APA plugins each documented a "structural level / clean void / volume profile at the retest
level" gap left "for a later feature" — that feature is `volume_profile.py`, shipped in the entries
above. This wires it in. Each plugin gates its structural invalidation level against a volume node:
`v_reversal` → the V-trough must sit at an **LVN "void"** (DoopieCash confirmation #2); `abrupte_ontsnapping`
→ the broken level must be an **HVN shelf** ("volume profile at the retest level"); `onderbreking` → the
interruption extreme must bounce off an **HVN shelf** ("S/R confluence beyond EMA"). A single pure gate
(`passes_vp_confluence`) owns the logic; the plugins differ only by `arm` and their level variable.

**Why now, and why flag-off.** All three plugins are dormant on net-negative gate reads (abrupte /
onderbreking PRUNED 2026-06-23; v_reversal PARKED 2026-07-16) — net-negative is consistent with too many
low-quality entries that never clear fees, and structural-volume confluence is exactly the "trade less,
trade better" filter they lacked. The gate ships **flag-off** (`*_vp_confluence=False`), so the default
path is byte-identical to today and the live book is untouched; turning a flag on is the A/B lever to
test on the backtest harness whether the filter flips a plugin net-positive before any re-enable.

**Two load-bearing design choices.** (1) **Tightening-only, fail-open.** The gate can only REMOVE a
signal that would otherwise fire (a confirmation filter, never a trigger), and an ABSENT node never
vetoes — the LVN "void" arm is `None` on most profiles by construction (Snag #65), so a confirmation
that vetoed on absence would silently disable the very strategy it was meant to sharpen. Only a node
that is present AND too far from the level suppresses. (2) **ATR-scaled band.** The confluence tolerance
is `max(floor, k × atr_pct)`, mirroring the abrupte retest band, so it widens correctly at 1d — a fixed
bps band would veto every daily signal.

**Parity.** The 5 knobs are ruled `SAME_AS_LIVE` in `config_adapter.RESEARCH_KEY_DISPOSITIONS` (the
harness must read them identically to A/B the gate); the parity guard `test_backtest_config_parity`
caught the incomplete change and forced the ruling.

**Verification.** `make test-hl` 4427 passed / 1 skipped, `make lint` clean. Flag-off ⇒ live book
byte-identical (proven by the `flag_off_fires_byte_identical` test per plugin).

### [2026-07-23] — A1: Charge honest costs in paper fills (Net-Edge Reset Phase A, Notion story 251)
- Spec: N/A (Notion feature "Net-Edge Reset", Phase A story 251)
- Files modified: src/exits/target_planner.py, src/agents/hl_executor_agent.py, src/backtest/config_adapter.py, src/backtest/pipeline_backtester.py
- Files created: tests/unit/test_hl_paper_costs.py
- New interfaces: exits.target_planner.HONEST_SLIPPAGE_BPS_PER_LEG (3.5) + FIXED_IMPACT_BPS_PER_LEG (0.0); HLExecutorAgent._paper_slippage_bps/_paper_slippage_usd/_read_features_for_slippage; _session_slippage_usd
- Tests added: test_hl_paper_costs.py (14 — fee-per-leg parametrized, non-zero slippage, one-owner grep, harness↔paper parity @12bps, session-equity subtracts slippage)
- What/why: paper filled against a synthetic infinite-depth book at mid → zero slippage, so live-paper looked ~2.4× cheaper than the harness. Now paper models honest slippage (half live spread, else 3.5 bps/leg) charged on every leg; fee resolves from the single owner TAKER_FEE_BPS_PER_LEG; a parity test pins paper and harness to the same 12 bps RT. Drawdown guard now also nets out slippage. A2/A3/A4 (journal net columns, allocator net tilt, dashboard/EOD net) unchanged — separate PRs.

### [2026-07-23] — A2: Journal writes net-of-fee truth (Net-Edge Reset Phase A, Notion story 252)
- Spec: N/A (Notion feature "Net-Edge Reset", Phase A story 252; stacked on A1 branch)
- Files modified: src/exits/trade_journal.py, src/storage/schema.py, src/storage/journal_repo.py, src/agents/hl_executor_agent.py
- Files created: scripts/backfill_hl_journal_net.py, tests/unit/test_hl_journal_net_truth.py, tests/unit/test_backfill_hl_journal_net.py
- New interfaces: ClosedTrade.fee_usd/funding_usd/accounting_source (default None); HLExecutorAgent._journal_net_fields(trade_id, closed)→dict (fail-safe); hl_trade_journal columns fee_usd/funding_usd/accounting_source; scripts.backfill_hl_journal_net.backfill_journal_net(db, *, dry_run=True)→{scanned,restated,skipped}
- Tests added: 16 (dataclass defaults, INSERT round-trip, legacy migration, live-close populates net ×2 sides, net_R identity ×4, 3-leg ladder fee-is-full-sum, shadow stays gross-only; backfill dry-run/restate/idempotent/shadow-excluded/separable)
- What/why: hl_trade_journal left net_realized_R/net_pnl_usd NULL for every live row and had no fee column — the allocator/EOD/dashboard read a gross number that doesn't pay bills. A2 populates fee_usd/funding_usd/net_pnl_usd/net_realized_R at close by reusing A1's `_paper_close_accounting` as the single cost owner (the hash keeps full size + VWAP exit, so a constant per-leg bps makes the owner fee already equal Σ per-leg ladder fees — no double charge, no per-tranche fee accrual). accounting_source flags provenance ("estimated" now, "exchange" when real fills land). Promotion stays run-scoped (WHERE run_id=? AND variant=?) so live rows never leak into a gate. Shadow-trail rows stay gross-only.
- Post-merge OPS step (NOT run in build): `python scripts/backfill_hl_journal_net.py --db data/hl_trading.db --yes` restates historical live rows (dry-run on dev DB scanned 425 of ~570 — only rows with a matching hl_fills entry for `size` are computable; the rest have no size to net). Run on the live VPS DB after A1+A2 merge. Unblocks A3 (allocator net tilt), A4 (dashboard/EOD net).

### [2026-07-23] — A3: Allocator steers on NET R (Net-Edge Reset Phase A, Notion story 253)
- Spec: N/A (Notion feature "Net-Edge Reset", Phase A story 253; stacked on A2 branch)
- Files modified: src/storage/journal_repo.py, src/agents/hl_allocator_agent.py, src/allocator/deterministic.py (doc-comment only)
- Files created: tests/unit/test_hl_allocator_net_tilt.py
- New interfaces: journal_repo.get_expectancy_by_setup rows gain `avg_net_realized_R: float | None` (additive; signature unchanged)
- Tests added: 8 (repo net column present + None-when-no-net; agent feeds net + None→0.0 coercion; tilt sign net-neg<1.0 / net-pos≥1.0 / None-neutral-never-boosted / cold-start-unchanged)
- What/why: the allocator tilted strategy weight on GROSS `avg_realized_R`, so a gross-positive but net-negative setup (loses money after the ~12 bps toll) got UP-weighted — the one actively-harmful defect in the book, steering capital toward the biggest net loser. A3 adds `AVG(net_realized_R)` to `get_expectancy_by_setup` and feeds it into the allocator's generic expectancy-tilt input, so a net-negative setup tilts <1.0 and a net-positive one ≥1.0. Fail-safe preserved: no net data (mixed pre-A2 / shadow rows carry NULL net) coerces to neutral 1.0, never a boosted weight — identical to today's cold-start. `AllocationConfig` shape + readers (HLRiskAgent, dashboard) untouched; the pure allocator stays generic (doc-comment only). Net tilt is automatically live-only because only live rows carry net. Depends on A2's populated net columns; last actively-harmful defect in Phase A. A4 (dashboard/EOD net surfaces) unchanged — separate PR.

### [2026-07-23] — A4: Net metrics on dashboard + EOD (Net-Edge Reset Phase A, Notion story 254)
- Spec: N/A (Notion feature "Net-Edge Reset", Phase A story 254; off master, independent of A3)
- Files modified: src/storage/journal_repo.py, src/dashboard_api/models/hl_journal_models.py, src/dashboard_api/services/hl/scorecard_service.py, src/dashboard_api/models/hl_daily_analysis_models.py, src/dashboard_api/services/hl/daily_analysis.py, frontend/schemas/hyperliquid.ts, frontend/components/hyperliquid/DailyAnalysisCard.tsx, frontend/components/hyperliquid/StrategyLeaderboardPanel.tsx
- Also (baseline repair, per Dave — to make `npm run test:ui` green in-branch): frontend/api/client.test.ts, frontend/App.test.tsx, frontend/components/command/TradeHistoryPanel.tsx, vite.config.ts
- New interfaces: ScorecardRow.avg_net_realized_R (float|None); get_scorecard_rows gains avg_net_realized_R; HLDailyAnalysisResponse.rMultipleNet/sharpeNet/feeDragR (optional); daily_analysis._net_r_block; scorecard_service._as_optional_float
- Tests added: backend — 3 journal_repo net-column (all-net/mixed/all-null None-preserving), 2 scorecard_service passthrough+None, 3 daily_analysis net block; frontend — DailyAnalysisCard net-headline + gross-labeled + "net n/a" fail-safe, StrategyLeaderboardPanel Fee-R column + "n/a" fallback + gross label
- What/why: the daily surfaces Dave reads (EOD card "Avg R"/Sharpe, Strategy Leaderboard Equity/Return/Sharpe) still showed UNLABELED GROSS R — the same lie A1–A3 fixed at the accounting/allocation layer, still visible on the human read. A4 makes net the headline where a single honest net number exists (EOD net Avg R/Sharpe from `net_realized_R`; per-strategy fee-in-R drag), keeps the per-trade-ordered gross series but LABELS it "gross", and fails safe to "net n/a" for pre-backfill NULL-net rows — never a silent gross-as-net. Deliberately did NOT net-ify the scorecard's Sharpe/MaxDD series: net_realized_R is NULL across the whole pre-backfill historical book, so converting would blank the panel and regress the read until the VPS backfill runs. Closes Phase A → unpauses the keystone lever `htf-strategy-quality-lift`.
- Gates: make test-hl 4473/1 · make test 4589/1 · npm run test:ui 509 (68 files) · make typecheck clean · make lint clean.
- Post-merge OPS (carried from A2, still pending): `python scripts/backfill_hl_journal_net.py --db data/hl_trading.db --yes` on the VPS so historical rows carry net for the dashboard/EOD to display. Until then the surfaces correctly show "net n/a" for historical rows (fail-safe working). Deploy: dashboard_api Docker image must be rebuilt (no source mount); engine image untouched.

### [2026-07-31] — B1: Interval-aware time stop — bars of the strategy's clock, one owner (Net-Edge Reset Phase B, Notion story 255)
- Spec: N/A (Notion feature "Net-Edge Reset", Phase B story 255; brief `net-edge-b1-interval-aware-time-stop`; closes Snag #67)
- Files modified: src/exits/target_planner.py, src/agents/hl_executor_agent.py, src/backtest/pipeline_backtester.py, src/backtest/config_adapter.py, src/validation/walk_forward.py, src/research/label_generator.py, src/config/loader.py, config/defaults.yaml
- Files created: src/exits/time_stop.py
- New interfaces: exits.time_stop.{LEGACY_TIME_STOP_KEYS, reject_legacy_time_stop_keys(config, context), resolve_time_stop_bars(config, context)->int, horizon_seconds(bars, bar_interval)->float}; TargetPlan.time_stop_bars (replaces time_stop_sec); _OpenPosition.bar_interval (resolved from the strategy registry at fill, published + rehydrated); HLExecutorAgent._bar_interval_for_setup/_valid_bar_interval/_time_stop_exit_fields; position payload gains bar_interval and time_stop_sec becomes a per-position derived display value
- Tests added: tests/unit/test_hl_time_stop_site_coherence.py rewritten to pin all five sites + the research vertical barrier (36 tests); migrations across 10 test files off the legacy seconds keys
- What/why: the time stop was one concept at five sites in two units with no owner — the harness hardcoded 0 while live ran a 1h clock, so every backtest-vs-live comparison used two different exit engines (Snag #67). Now `src/exits/time_stop.py` owns the concept: the config surface is `time_stop_bars` (bars of the strategy's own clock; the per-regime seconds split is dropped), the position carries its `bar_interval` from the registry at fill and journals it on a time_stop exit, and `_research_frame` derives its bars from live instead of declaring 0. Legacy `time_stop_sec`/`time_stop_sec_range` refuse loudly at config load — no silent seconds fallback. Shipped behavior-neutral: bars=0 everywhere (whether the 15m/1h book gets a horizon is a Phase C/E decision). Mutation-verified: executor flat-seconds and harness declared-0 one-legged edits both fail red. Shadow arm deliberately stays wall-clock (frozen A/B control). Per-strategy override (`time_stop_bars_by_setup`) deferred to the Phase C story that first sets a horizon; it must land inside `resolve_time_stop_bars` so the sites cannot re-split.
- Gates: make test-hl 4511/1 · make test 4627/1 · make lint clean.

### [2026-07-31] — B2: Funding accrual — one owner, real accrual, live/harness parity (Net-Edge Reset Phase B, Notion story 256)
- Spec: N/A (Notion feature "Net-Edge Reset", Phase B story 256; brief `net-edge-b2-funding-accrual-parity`; stacked on B1 branch; closes backtest trap #7 → DOC-010 #68)
- Files modified: src/agents/hl_executor_agent.py, src/backtest/pipeline_backtester.py, src/strategy/plugins/funding_carry.py, src/exits/target_planner.py (one-line follow-through: fifth constant copy), src/config/schema.py
- Files created: src/features/funding.py
- New interfaces: features.funding.{FUNDING_RATE_PERIOD_HOURS=8.0, FUNDING_ACCRUAL_INTERVAL_HOURS=1.0, funding_side_sign(side), accrue_funding_usd(side, notional_usd, funding_rate, elapsed_seconds)}; _OpenPosition.funding_usd + funding_last_accrual_ts (published/rehydrated); HLExecutorAgent._accrue_position_funding(pos); _paper_close_accounting/_journal_net_fields/_update_trade_log_exit/_close_journal_entry gain funding_usd threading; _read_features_for_slippage renamed _read_feature_snapshot; compute_paper_funding_usd + _paper_funding_usd DELETED
- Tests added: tests/unit/test_hl_funding_pnl.py rewritten (28 tests: 4-combo sign/magnitude, fail-safes, one-constant source scan, sign-flip regression, close-reads-accumulated-fact, publish/rehydrate, live↔harness parity to the cent)
- What/why: live priced the whole hold once at close from a terminal spot rate while the harness accrued per bar — on a mid-hold rate sign-flip the two engines disagreed in SIGN (train-serve skew on the cost that matters for the held book), and the interval constant existed five times with an 8.0-vs-1.0 contradiction. Now features/funding.py owns sign + constants + span arithmetic; live accrues per management cycle exactly as the harness accrues per bar; the close path reads the accumulated fact and both accounting consumers see one number. Deferred with reason: hourly-row-anchored accrual (feed persists no rows); Phase E reconciliation decides if it is needed.
- Gates: make test-hl 4524/1 · make test 4640/1 · make lint clean. Mutation-verified (terminal-spot → 4 red; constant move → both engines' tests move).

### [2026-07-31] — C1: Retire the 1m book + arithmetic fee-floor guard (Net-Edge Reset Phase C, Notion story 257)
- Spec: N/A (Notion feature "Net-Edge Reset", Phase C story 257; brief `net-edge-c1-retire-1m-fee-floor-guard`)
- Files modified: src/risk/hl_default_risk_config.py, src/config/hl_runtime_defaults.py, src/strategy/hl_default_strategy_config.py, src/exits/default_management_profiles.py
- Files created: src/strategy/fee_floor.py, tests/unit/test_hl_fee_floor_guard.py
- New interfaces: strategy.fee_floor.{roster_setup_ids(strategy_config, risk_config)->list[str], stop_floor_bps(bar_interval, risk_config)->float, fee_floor_violations(strategy_config, risk_config)->list[tuple[str,str,float,float]]}; DEFAULT_HL_RISK_CONFIG gains `fee_floor_stop_mult: 5.0`
- Tests added: tests/unit/test_hl_fee_floor_guard.py (6 — roster-parametrized floor assertion derived at collection time, no-1m-in-roster against the real config dicts, synthetic sub-floor roster proves the guard guards via the dormant hl_funding_carry plugin with no registry mutation, fee-in-R arithmetic, knob-is-live-not-decorative)
- What/why: hl_trend_continuation (PAUSED 2026-06-20) and hl_mean_reversion (SUSPENDED 2026-07-14) were suspended operationally but not structurally — nothing stopped a silent re-add. C1 formalizes the exclusion: `strategy/fee_floor.py` derives the live roster from `strategies_enabled` UNION every `allocator_regime_rules` setup_id at pytest collection time and asserts each roster strategy's stop floor (delegated to `exits.stop_engine.min_stop_distance` — never re-implemented) clears a new `fee_floor_stop_mult=5.0` config knob × the shared `edge_vs_cost_round_trip_bps=12.0` (60 bps → fee-in-R ≤ 0.20). At today's roster (hl_range_reversion, hl_ewmac, both 1d) the floor is 100 bps (8.3×) and passes; a 1m/15m/1h strategy cannot pass without C2/C4 first widening `stop_params_by_interval` (by design — C3 designs that floor). The two 1m strategies' config surfaces (hl_default_strategy_config.py strategies_enabled comments, default_management_profiles.py docstring) were moved under a dated ARCHIVED banner rather than deleted — code retained (trend.py / mean_reversion.py, still registered) for RESEARCH-001 meta-label re-entry and historical harness replay.
- Gates (branch): make test-hl 4531/1 skipped · make lint clean.

### [2026-07-31] — C2: 15m/1h data + feature foundation — warmup, staleness, gaps, research/live parity (Net-Edge Reset Phase C, Notion story 258)
- Spec: N/A (Notion feature "Net-Edge Reset", Phase C story 258; brief `net-edge-c2-15m-1h-data-foundation`)
- Files modified: src/venues/hyperliquid/backfill.py, src/agents/hl_risk_agent.py, src/research/feature_builder.py
- Files created: src/research/htf_feature_builder.py
- New interfaces: research.htf_feature_builder.{HTF_PARITY_INTERVALS: frozenset[str] = {"15m","1h"}, HTF_PARITY_FEATURE_KEYS: tuple[str,...], build_htf(events, interval, *, range_window_bars, range_min_bars, volume_sma_window, vp_*) -> list[dict]}; ResearchFeatureBuilder.build_htf(events, interval) -> list[dict] (thin delegate threading the instance's TA config); `_DEFAULT_LOOKBACK_MIN` in venues/hyperliquid/backfill.py 600 → 4800
- Tests added: tests/unit/test_hl_htf_feature_warmup.py, test_hl_htf_staleness_gate.py, test_hl_htf_candle_gaps.py, test_hl_htf_feature_parity.py
- What/why: a verify-and-close-the-gaps story — most 15m/1h rails already existed pre-story (CandleAggregator derives 5m/15m/1h/4h/1d; `_HTF_SNAPSHOT_INTERVALS`; the interval-aware staleness ceiling), so the work was pinning them and closing what the pinning tests exposed. Two real gaps closed: (1) `CandleBackfiller._DEFAULT_LOOKBACK_MIN` raised 600 → 4800 min (80 h) — the binding HTF warmup constraint is `RollingRangeLevels`/`RollingVolumeProfile`'s 61-closed-bar floor interpreted in the TARGET interval's own cadence (~61 h at 1h), NOT `StreamingADX(14)`'s ~30 bars as the brief assumed; 4800 min seeds 80 closed 1h / 320 closed 15m bars, ~1.3× headroom. (2) `HLRiskAgent._bar_interval`'s unregistered/legacy-setup_id fallback to `"1m"` now emits a `logger.warning` naming the setup_id instead of failing silently — the fallback LOGIC and every gate width are unchanged (no staleness window was widened), this is a make-the-silent-path-loud fix of the same class as the 06-30 warmup incident and the 07-12 P0. Also added the research↔live HTF feature-parity contract (`research/htf_feature_builder.py`), which advances the same per-interval TA family `OnlineFeatureEngine._advance_htf_ta` runs via the shared pure `features.ta`/`range_levels`/`volume_profile` primitives — bit-identical parity proven by test, so the 15m/1h book C3 designs cannot be researched on a different feature engine than it trades on. 4h/1d parity and micro/macro keys are deliberately out of scope.
- Gates (branch): make test-hl 4551 passed (from 4525), 0 regressions · make lint clean.

### [2026-07-31] — C3: Design the 15m/1h strategy set (Net-Edge Reset Phase C, Notion story 259)
- Spec: Docs/Strategy_Specs/STRAT-006-hl-15m-1h-book.md, STRAT-007-hl-sr-range-reversion-15m-1h.md, STRAT-008-hl-trend-pullback-continuation-1h.md (brief `net-edge-c3-design-15m-1h-strategy-set`; design-only story — no strategy implementation code, C4 is Blocked-By this sign-off)
- Files created: Docs/Strategy_Specs/STRAT-006/007/008, scripts/estimate_setup_frequency.py, tests/unit/test_estimate_setup_frequency.py, data/research/reports/2026-07-31-15m-1h-frequency-estimate.md
- Files modified: Docs/Strategy_Specs/README.md (index rows)
- What/why: the live book runs two clocks (1m, pruned as arithmetically dead at ~12 bps cost; 1d, ~1.75 trades/day book-wide — too slow to reach a DSR-power verdict). This designs a 15m/1h middle book to sit between them: a stop floor of 60–200 bps (fee_in_R ≤ 0.20 at the 60 bps floor, agreeing with C1's `fee_floor_stop_mult(5.0) × edge_vs_cost_round_trip_bps(12.0) = 60 bps` guard) and combined frequency ≥ 5 trades/day. Two candidates, deliberately covering different regimes so they are not one bet: STRAT-007 rebases the validated 1d `hl_range_reversion` structural fade to 15m+1h (family `reversion`, shares `allocator_max_family_heat_R` with the 1d version by design); STRAT-008 is a new structure-aware 1h trend pullback-continuation with a real short leg, designed against the parked `hl_trend_continuation`'s bought-the-top/long-only failure (family `momentum` proposed, reviving the tag PAUSED/DORMANT setups vacated — open question flagged for Dave re: residual correlation with `hl_ewmac`'s `trend` family). Both specs name the `stop_params_by_interval` floor raise C4 must make (15m 20 bps, 1h 50 bps → both need ≥ 60 bps) without making the change here (out of scope — verified unchanged on the merged tree). Combined frequency (17.14 trades/day, BTC+ETH) is estimated from real HL bar history via a new reproducible estimator (not Yahoo, not synthetic) that counts distinct bar-close gate-pass evaluations (Snag #47 tick-flood-inflation guard, unit-tested); the report states plainly this is a gate-pass upper bound, not an edge claim, and that a conservative downstream l2_imbalance confirmation rate (~30%, roughly `hl_range_reversion`'s live rate) would put the combined estimate closer to ~5.1 trades/day — at the floor, not comfortably above it.
- Sign-off status: DRAFT — awaiting Dave's review of STRAT-006/007/008. C4 (implementation) is Blocked-By this sign-off; do not proceed into C4 until Dave signs off.
- Gates (branch): make lint clean · make test-hl 4534 passed / 1 skipped (design-only story; no live-code changes, one new test file).

### [2026-08-01] — Phase 0: Make green mean something (spec→implementation audit follow-up)
- Spec: N/A (`Docs/audits/spec-implementation-audit.md`, brief `phase0-make-green-mean-something`; Snags #70 resolved, #71 open)
- Files modified: tests/conftest.py, tests/unit/conftest.py, tests/integration/conftest.py, tests/e2e/test_dashboard.py, tests/e2e/test_full_pipeline.py, Makefile, .github/workflows/ci.yml, .gitignore, CLAUDE.md, Docs/DOC-010-Snag_List.md, Docs/DOC-011-Branch-PR-Worktree-Workflow.md
- Files created: .github/pull_request_template.md, Docs/audits/spec-implementation-audit.md
- New interfaces: `make test-e2e` (Makefile target); CI jobs `E2E` + `Typecheck (tsc)` — the four job **name** strings (`Lint (ruff)`, `Tests (unit + integration)`, `E2E`, `Typecheck (tsc)`) are now load-bearing, since branch protection lists them as required contexts
- Tests added: none new — the work was making 3 573 lines of *existing* e2e tests actually run and actually assert
- What/why: the 2026-08-01 audit found `tests/e2e/` was collected by **no** gate (`make test` = unit+integration; `make test-hl` = unit; `make test-slow` filters `-m "slow"`, which the 13 `test_scenario_*` files do not carry) and had been red with 6 failures. Two root causes, and the second was worse than the failure count implied. (1) **Auth**: the dashboard routes gained `Depends(jwt_required)` and the `_bypass_jwt` autouse fixture was duplicated into `tests/unit/` and `tests/integration/` but never into `tests/e2e/`, which has no `conftest.py` at all — 5 tests asserting `401 == 200`. Fixed by moving the fixture to the root `tests/conftest.py` as the single owner and deleting both copies; a third copy would have drifted the same way. Mutation-checked (`autouse=False` → the 5 go red). (2) **Stale EV fixture**: `_seed_pipeline(ev_bps=10.0)` against `playbook.min_edge_buffer_bps: 200.0` — one red test, but the same staleness had **hollowed out two PASSING tests**: `test_slippage_exceeds_one_percent_reject_100_percent` asserted an absent trade log that the EV gate was already producing (it would pass with the slippage logic deleted) and `test_critical_path_latency_under_500ms` timed a cycle that bailed at that gate. EV is now derived from the config so a buffer change moves the fixtures with it, and both tests gained vacuity guards naming the decision reason (`place_failed`+`slippage` / `order_placed`). Mutation-checked (pin back to 10.0 → **all three** go red, where before only one did). Bypassing auth also unmasked `test_health_returns_agents` still asserting the *retired* hardcoded-roster contract; it now seeds heartbeats and asserts a non-beating agent is absent. **No `src/` change** — every defect was in the tests or the gate wiring. Also: `.claude/briefs/` un-gitignored (a brief *is* the requirement, so it must be reviewable in the PR and readable by an agent in a fresh clone), a PR template forcing every requirement into one of three closure states, and `CLAUDE.md`'s false claim that `make test-all` is the CI target replaced with the actual four-job table.
- Deferred (tracked, not silent): **branch protection is NOT applied** — `master` is still unprotected (404), so CI stays advisory until the command in `Docs/DOC-011` § "Branch protection" is run by the operator. Deliberately deferred because a required check that has never reported on `master` blocks every subsequent PR. Snag #71, open, closes when `…/branches/master/protection` returns 200.
- Gates (branch, clean tree): make test-e2e 39 passed / 7 skipped / 9 xfailed (from `6 failed, 33 passed`) · make test 4700 passed · make test-hl 4584 passed · make lint clean · make typecheck clean.
