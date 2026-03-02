# PolyScalper AI — Interface Registry
_Updated by /finish after each PR. Format: signature [PR/date]_

---

## contracts/__init__.py
**Enums:** MarketState, OrderIntent, TradeOutcome, ExitReasonCode, AgentStatus
**Dataclasses (all have .to_redis_hash() / from_redis_hash()):**
  CostModelInput, CostModelOutput
  LiquiditySnapshot, LiquidityConfig, SlippageRecord, LiquidityCheckResult
  StrategySignal, InvalidationRules
  TradeLog
  RiskPortfolioState
  NarrativeSignal  (constants: BIAS_YES, BIAS_NO, BIAS_NEUTRAL, SOURCE_LLM, SOURCE_FALLBACK)
  LearnerWeights  (constants: WEIGHT_TA, WEIGHT_NARRATIVE, WEIGHT_LEARNER)
  Hypothesis, HypothesisResult, HypothesisEvaluatorInput
  LatencyEvent
**Functions:** is_valid_setup_id(setup_id) → bool, should_drop_hypothesis(h) → bool
**Constants:** SETUP_IDS, SETUP_REGISTRY, HYPOTHESIS_ODDS_LAG, HYPOTHESIS_WYCKOFF_SPRING, HYPOTHESIS_WYCKOFF_UPTHRUST, HYPOTHESIS_BOS_RETEST

---

## config/schema.py
GlobalConfig  — top-level config dataclass containing:
  .risk: RiskConfig         (max_position_pct, daily_loss_cap_pct, min_confidence_threshold, drawdown_circuit_breaker)
  .liquidity: LiquidityConfig  (min_liquidity_usd, max_position_pct_of_liquidity, max_slippage_pct)
  .learning: LearningConfig    (learning_window_trades, learning_update_interval, ta_default, narrative_default)
  .system: SystemConfig        (cycle_interval_sec, critical_path_budget_ms, heartbeat_interval_sec)
  .llm: LLMConfig              (llm_daily_spend_cap_usd, llm_timeout_sec, llm_fallback)
  .redis: RedisConfig          (host, port, db, password, socket_timeout)
  .data_pipeline: DataPipelineConfig  (gamma_api_base_url, clob_api_base_url, market_ids)
  .executor: ExecutorConfig    (paper_mode, retry_max, paper_capital_usd, paper_dev_min_ticket_usd=0)  [PR-R/2026-03-02]
  .storage: StorageConfig      (sqlite_path, enabled)
  .ta: TAAgentConfig           (rsi_period, ema_fast_period, contrarian_enabled, max_latency_ms)
  .narrative: NarrativeAgentConfig  (loop_interval_sec, max_analysis_latency_ms, signal_ttl_sec, enabled)
  .strategist: StrategistConfig  (enabled, review_interval_min)

load_config(path: str | None) → GlobalConfig  [config/loader.py]

---

## redis_layer/client.py
RedisClient(config: RedisConfig)
  .connect() → None
  .disconnect() → None
  .ping() → bool
  .is_connected() → bool
  .reconnect(base_delay, max_delay) → bool
  @property .client → redis.Redis

---

## redis_layer/operations.py
RedisOperations(client: RedisClient)
  .hash_set(key, mapping: dict[str,str]) → None
  .hash_get(key) → dict[str,str]
  .hash_get_field(key, field) → str | None
  .string_set(key, value, ttl=None) → None
  .string_get(key) → str | None
  .sorted_set_add(key, mapping: dict[str,float]) → None
  .sorted_set_range(key, start, end) → list[tuple[str,float]]
  .sorted_set_trim(key, max_count) → None
  .sorted_set_rev_range_by_rank(key, start, end, withscores) → list
  .list_push(key, value) → None
  .list_range(key, start, end) → list[str]
  .stream_add(key, fields: dict, maxlen) → str
  .stream_range(key, start, end) → list[tuple[str,dict]]
  .stream_len(key) → int
  .keys_scan(pattern, count, page_size) → list[str]
  .delete(key) → None
  .exists(key) → bool
  .set_ttl(key, ttl_sec) → None

---

## redis_layer/keys.py
market_odds(market_id) → str              # market:{id}:odds
market_liquidity(market_id) → str         # market:{id}:liquidity
price_feed(symbol, interval) → str        # price:{symbol}:{interval}
signal_ta(market_id) → str                # signal:ta:{market_id}
signal_narrative(market_id) → str         # signal:narrative:{market_id}
risk_portfolio() → str                    # risk:portfolio
trade_log(trade_id) → str                 # trade:log:{trade_id}
trade_pending(market_id) → str            # trade:pending:{market_id} (hash; written at paper open, deleted at settle)  [PR-P/2026-03-02]
learner_weights_current() → str            # learner:weights:current
learner_weights_history() → str            # learner:weights:history
system_health(agent_name) → str           # system:health:{agent}
system_data_stale() → str                 # system:data_stale
pipeline_active_market_ids() → str        # pipeline:active_market_ids
paper_position(market_id) → str          # paper:position:{market_id}
latency_events_stream() → str              # latency:events:stream
metrics_latency_cycle() → str              # metrics:latency:cycle (sorted_set, capped 1000)  [PR-L/2026-03-02]
metrics_latency_settlement() → str         # metrics:latency:settlement (sorted_set, capped 1000)  [PR-L/2026-03-02]
risk_events() → str                        # risk:events (sorted_set, score=ts, capped 500)  [PR-K/2026-03-02]
executor_metrics() → str                   # executor:metrics (hash: fill_count, reject_count, slippage_sum_bps, retry_count, last_updated_ts)  [PR-K/2026-03-02]

---

## scripts/run_agent.py
_ensure_run_trace_id() → str  [PR-N/2026-03-02] — Return RUN_TRACE_ID from env or generate run_{8-hex}, set os.environ, log at startup.

---

## agents/base.py
BaseAgent(name: str, config: GlobalConfig, redis_client: RedisClient)
  .start() → None
  .stop() → None
  .run_cycle() → None  [abstract — override in subclass]
  .get_current_weights() → dict[str, float]
  @property .status → AgentStatus
COLD_START_WEIGHTS = {"ta": 1.0, "narrative": 0.0, "learner": 0.0}
NOTE: all agents must call heartbeat; BaseAgent handles this automatically

---

## agents/ta_agent.py
TechnicalAnalystAgent(config: GlobalConfig, redis_client: RedisClient)
  AGENT_NAME = "ta"
  Reads: price_feed, market_odds, market_liquidity
  Writes: signal_ta(market_id)
  SLA: < 100ms

---

## agents/risk_agent.py
RiskManagerAgent(config: GlobalConfig, redis_client: RedisClient, capital_usd: float | None)
  AGENT_NAME = "risk"
  Reads: signal_ta, trade logs
  Writes: risk_portfolio(), risk_events()
  SLA: < 50ms
  ._write_risk_event(market_id, reason, portfolio_exposure_pct, now_ts) → None  [PR-K/2026-03-02]

---

## agents/executor_agent.py
ExecutorAgent(config: GlobalConfig, redis_client: RedisClient, clob_adapter: ClobAdapter | None, storage_db: DatabaseManager | None)
  AGENT_NAME = "executor"
  Reads: signal_ta, signal_narrative, risk_portfolio, learner_weights_current, market_odds
  Writes: trade:log:{trade_id}, paper:position:{market_id}, trade:pending:{market_id} (at open; deleted at settle), executor_metrics()
  SLA: critical path < 500ms
  ._metrics: dict — {fill_count, reject_count, slippage_sum_bps, retry_count}  [PR-K/2026-03-02]
  ._flush_metrics(now_ts: float) → None  [PR-K/2026-03-02]
  ._run_smoke_test() → None  [PR-O/2026-03-02] — Write one synthetic smoke-test TradeLog via normal write path when SMOKE_TEST=1.
  Min-ticket floor (PR-R): when paper_mode=True, paper_dev_min_ticket_usd>0, risk approved, max_size_pct=0 → use size=paper_dev_min_ticket_usd (USD); never in live mode.

---

## agents/narrative_agent.py
NarrativeDetectionAgent(config: GlobalConfig, redis_client: RedisClient, openrouter_wrapper, social_search)
  AGENT_NAME = "narrative"
  Writes: signal_narrative(market_id)
  NOTE: async 30s loop — never on critical path

---

## agents/learner_agent.py
MetaLearnerAgent(config: GlobalConfig, redis_client: RedisClient, storage_db: DatabaseManager | None)
  .run_monte_carlo_cycle() → tuple[float, float, bool]
  .run_baseline_backtest_cycle() → dict
  ._append_history(w: LearnerWeights, trigger: str = "weight_update") → None  [PR-K/2026-03-02]
  NOTE: async 60s loop — never on critical path
  NOTE: _append_history writes to learner_weight_history SQLite table when storage_db provided

---

## executor/fusion.py
@dataclass FusedSignal(direction: str | None, confidence: float, probability: float)
fuse_signal(ta_signal, narrative_signal, weights: LearnerWeights, min_confidence_threshold=0.58) → FusedSignal

---

## executor/clob_adapter.py
@dataclass PlaceResult(success: bool, order_id: str | None, error_message: str | None)
ClobAdapter [abstract]: .place_order(market_id, direction, size, order_intent) → PlaceResult
PaperClobAdapter(ClobAdapter)  — paper mode, no real orders
MockClobAdapter(ClobAdapter, success, reject_slippage, slippage_pct, max_slippage_pct)

---

## executor/trade_log_writer.py
build_trade_log(market_id, direction, size, outcome, pnl_pct, timestamp_placed, expected_cost_bps, realized_cost_bps, order_intent, filled, timestamp_fill, setup_id, exit_reason_code, gas_usd, llm_usd, market_slug) → TradeLog
write_trade_log_to_redis(redis_ops, trade_id, log: TradeLog) → None
write_trade_log_to_sqlite(db, trade_id, log, btc_price_entry, btc_price_exit, volatility_regime, atr_pct, simulated, hypothesis_ids, narrative_bias, learner_weights_snapshot) → None

---

## risk/evaluator.py
evaluate_risk(*, trade_logs_24h, trade_logs_15min, proposed_size_pct, probability, available_liquidity_usd, capital_usd, open_positions, now_ts, config, max_latency_ms=50.0) → RiskPortfolioState

---

## risk/position_sizing.py
kelly_fraction(probability: float, odds_payout=0.9) → float
cap_position_pct(proposed_size_pct, capital_usd, available_liquidity_usd, max_position_pct_hard_cap=0.005, max_position_pct_of_liquidity=0.01) → tuple[float, str]

---

## playbook/playbook.py
try_playbook_signal(market_id, market_state, hypothesis_results, cost_output, fill_prob, market_odds, daily_trades_today, config, price_series, volume_series, ta_probability, ta_confidence) → StrategySignal | None
PLAYBOOK_SETUP_IDS: frozenset

---

## hypotheses/evaluator.py
evaluate_hypotheses(input_data: HypothesisEvaluatorInput, config: HypothesisConfig | None) → list[HypothesisResult]
evaluate_hypotheses_from_config(input_data: HypothesisEvaluatorInput, config: GlobalConfig) → list[HypothesisResult]

---

## edge_model/
compute_cost(...)  → CostModelOutput       [edge_model/cost.py]
p_break_even(...)  → float                 [edge_model/break_even.py]
ev_ok(...)         → bool                  [edge_model/break_even.py]
monte_carlo_gate_passed(...)  → bool       [edge_model/monte_carlo_gate.py]

---

## learner/weight_updater.py
compute_weight_update(current: LearnerWeights, logs: list[TradeLog], config, last_update_trade_count, regime) → tuple[LearnerWeights | None, int]

---

## metrics/pipeline.py
@dataclass AllMetrics(win_rate, profitability, cost_per_trade, learning_improvement, reliability, daily_trades)
compute_all_metrics(redis_ops, config, period_end_ts, *, learner_health_dict, unrecoverable_errors_count, notional_per_trade_usd) → AllMetrics

---

## storage/database.py
DatabaseManager(db_path: str)
  .initialize() → None
  @property .connection → sqlite3.Connection
  .execute(sql, params) → sqlite3.Cursor
  .commit() → None
  .close() → None

---

## storage/trade_repo.py
insert_trade(db, trade_id, log: TradeLog, btc_price_entry, ..., simulated) → None
get_trades_since(db, since_ts, limit) → list[dict]
get_win_rate(db, since_ts, regime) → float
get_trades_filtered(db, market_id, setup_id, outcome, offset, limit) → tuple[list[dict], int]
get_trade_context(db, trade_id) → dict | None
get_trades_by_market(db) → list[dict]
get_trades_by_setup(db) → list[dict]
get_trades_by_exit_reason(db) → list[dict]
get_performance_by_setup(db, since_ts) → list[dict]

---

## dashboard_api/routes/
GET /health                      → {redis, timestamp, agents}           [routes/health.py]
GET /metrics                     → {timestamp, metrics}                 [routes/metrics.py]
GET /positions                   → {risk_portfolio, status}             [routes/positions.py]
GET /learner                     → {weights, health}                    [routes/learner.py]
GET /signal/current              → live bot state snapshot              [routes/signal.py]
_get_storage_db() → DatabaseManager  (path-guard: re-creates if config.storage.sqlite_path changes; no lru_cache)  [routes/trade_log.py]  [PR-Q/2026-03-02]
GET /trade-log                   → list[TradeLogEntry]                  [routes/trade_log.py]
GET /trade-log/markets           → list[MarketSummaryRow]               [routes/trade_log.py]
GET /trade-log/setups            → list[SetupSummaryRow]                [routes/trade_log.py]
GET /trade-log/exit-reasons      → list[ExitReasonRow]                  [routes/trade_log.py]
GET /api/pending-positions      → {count,positions} (open paper positions from trade:pending:*; no SQLite)  [routes/trade_log.py]  [PR-P/2026-03-02]
GET /api/debug/trades            → {count,source,trades} (Redis trade:log:* + trade:pending:*; trades have status=open|closed)  [routes/trade_log.py]  [PR-O/2026-03-02]
GET /api/metrics/latency/stats   → {cycle:{p50_ms,p95_ms,p99_ms,max_ms,sample_count}, settlement:{...}, sla_ms, sla_breach_count_last_100}  [routes/latency.py]  [PR-L/2026-03-02]
GET /api/risk/events?limit=100&since_ts=<float> → {events:[{ts,market_id,reason,portfolio_exposure_pct}], count}  [routes/risk.py]  [PR-K/2026-03-02]
GET /api/signal/narrative/{market_id} → {bias,confidence,summary,source} | 404  [routes/signal.py]  [PR-K/2026-03-02]
GET /api/learner/weights/history?limit=50 → {history:[{ts,weights:{ta,narrative,learner},trigger}], count}  [routes/learner.py]  [PR-K/2026-03-02]
GET /api/executor/metrics → {fill_count,reject_count,fill_rate,slippage_avg_bps,retry_count,last_updated_ts}  [routes/executor_metrics.py]  [PR-K/2026-03-02]
GET /api/strategist/decisions?limit=50 → {decisions:[{ts,model,decisions,review_type,cost_usd}], count}  [routes/strategist.py]  [PR-K/2026-03-02]

---

## storage/schema.py
HYPOTHESIS_OUTCOMES_TABLE — hypothesis_outcomes: id, ts (epoch_ms), cycle_id, hypothesis_ids (JSON), market_id, outcome, pnl_usdc  [PR-L/2026-03-02]
Indexes: idx_hyp_outcomes_ts, idx_hyp_outcomes_market
LEARNER_WEIGHT_HISTORY_TABLE — learner_weight_history: id, ts REAL, weights_json TEXT, trigger TEXT DEFAULT 'weight_update'  [PR-K/2026-03-02]
Index: idx_learner_wh_ts

---

## storage/strategist_repo.py
insert_strategist_decision(db, model, prompt_tokens, completion_tokens, cost_usd, prompt_summary, response_raw, decisions: list[dict], review_type) → int
get_recent_decisions(db, limit=5) → list[dict]  (parses decisions_json → decisions key)
insert_parameter_snapshot(db, source, parameter_path, old_value, new_value, reason) → None
get_parameter_history(db, parameter_path=None, limit=50) → list[dict]
insert_regime_history(db, regime, volatility_bucket, confidence, atr_pct=None) → None
get_recent_regimes(db, limit=20) → list[dict]
