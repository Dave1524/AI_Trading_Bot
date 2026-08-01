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
  .ta: TAAgentConfig           (rsi_period, ema_fast_period, contrarian_enabled, max_latency_ms, htf_bias_max_delta=0.15, htf_sideways_threshold=0.30, htf_direction_gate_threshold=0.60)  [PR-T/2026-03-04]
  .narrative: NarrativeAgentConfig  (loop_interval_sec, max_analysis_latency_ms, signal_ttl_sec, enabled)
  .strategist: StrategistConfig  (enabled, review_interval_min)
  .playbook: PlaybookConfig    (..., min_entry_odds_distance=0.04)  [PR-S/2026-03-04]
  .hypotheses: HypothesisConfig  (wyckoff_enabled=False, odds_lag_min_move_bps=30.0, odds_lag_imbalance_min=0.42, odds_lag_imbalance_max=0.58, bos_min_break_bps=60.0, bos_min_retest_ratio=0.65)  [PR-U/2026-03-04]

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
GET /api/hl/metrics/latency/summary → {stages:[{stage_name,p50_ms,p95_ms,p99_ms,max_ms,count,budget_ms,breached}], breached_stages:[str]}  [routes/latency.py]  [HL-PR-14/2026-03-05]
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

---

## domain/types.py  [HL-PR-01/2026-03-04]
Symbol = str        # typed alias for exchange asset name e.g. "BTC"
Money = float       # USD price or amount
Bps = float         # basis points
Side(str, Enum): LONG="LONG", SHORT="SHORT"
Timeframe(str, Enum): M1="M1", M5="M5", M15="M15"

---

## domain/events.py  [HL-PR-01/2026-03-04]
All 7 dataclasses have: exchange_ts: int (ms epoch), to_dict() → dict, from_dict(cls, d) → Self

Trade(exchange_ts, market: Symbol, side: Side, price: Money, qty: float, trade_id: str)
L2Book(exchange_ts, market: Symbol, bids: list[list[float]], asks: list[list[float]])
  NOTE: bids/asks as list[list[float]] — JSON-safe, no tuples
Candle(exchange_ts, market: Symbol, timeframe: Timeframe, open, high, low, close: Money, volume: float, trades: int)
Funding(exchange_ts, market: Symbol, funding_rate: float, premium: float)
OI(exchange_ts, market: Symbol, open_interest: float)
Fill(exchange_ts, market: Symbol, side: Side, price: Money, qty: float, fee: Money, order_id: str, trade_id: str)
OrderAck(exchange_ts, market: Symbol, order_id: str, side: Side, price: Money, qty: float, status: str, error: str | None)

---

## domain/__init__.py  [HL-PR-01/2026-03-04]
Re-exports: Symbol, Money, Bps, Side, Timeframe, Trade, L2Book, Candle, Funding, OI, Fill, OrderAck
Import pattern: from domain import Trade, Side  (PYTHONPATH=src)

---

## venues/hyperliquid/config.py  [HL-PR-02/2026-03-04]
@dataclass HLConfig(mainnet_api: str, testnet_api: str, mainnet_ws: str, testnet_ws: str, testnet: bool, symbols: list[str])
  .api_url → str  (testnet_api if testnet else mainnet_api)
  .ws_url  → str  (testnet_ws  if testnet else mainnet_ws)
load_hl_config(path: str) → HLConfig  (testnet defaults False if absent from YAML)

---

## venues/hyperliquid/meta.py  [HL-PR-02/2026-03-04]
@dataclass AssetConfig(symbol: str, asset_id: int, tick_size: float, lot_size: float, decimals: int, min_notional: float)
  NOTE: tick_size=0.01 (default, not in API), min_notional=10.0 (default), lot_size=10**-szDecimals
class HLMeta
  .get(symbol: str) → AssetConfig   (raises KeyError for unknown symbol)
  .all_symbols() → list[str]        (sorted)
load_meta(api_base: str) → HLMeta   (POST /info {"type":"meta"}; RuntimeError on failure; call at startup only)

---

## venues/hyperliquid/info_client.py  [HL-PR-02/2026-03-04]
HLInfoClient(config: HLConfig)
  .get_meta() → dict               (POST api_url {"type":"meta"})
  .get_mid_prices() → dict         (POST api_url {"type":"allMids"})
  .get_l2_book(symbol: str) → dict (POST api_url {"type":"l2Book","coin":symbol})

---

## domain/clock.py  [HL-PR-11/2026-03-04]
SystemClock(redis_ops: RedisOperations | None = None)
  ALPHA: float = 0.1                              # EMA smoothing factor
  .now_ms() → int                                  # wall-clock ms; lock-free
  .update_from_exchange(exchange_ts_ms: int) → None  # EMA offset update; thread-safe
  .exchange_offset_ms() → int                      # current EMA offset
  .align(exchange_ts_ms: int) → int                # exchange_ts_ms + offset
  .skew_ok(threshold_ms: int = 500) → bool         # False + WARNING + data_stale="1" if |offset| > threshold

---

## venues/hyperliquid/ws_client.py  [HL-PR-03/2026-03-04]
MAX_SUBSCRIPTIONS = 10
PING_INTERVAL_SEC = 15.0  |  PONG_TIMEOUT_SEC = 5.0  (stale if no pong after 20s total)
RECONNECT_DELAY_MIN = 1.0  |  RECONNECT_DELAY_MAX = 30.0

HLWebSocketClient(config: HLConfig, on_message_cb: Callable)
  .connect() → None                 # start reconnect loop as background asyncio task
  .disconnect() → None              # stop loop, close WS, cancel task
  .subscribe(topic: str, coin: str) → None   # raises RuntimeError("cap") if len >= 10
  .send_ping() → None               # sends {"method":"ping"}; no-op if _ws is None
  .get_stats() → dict               # {"disconnect_count": int, "subscription_count": int}
  ._reconnect_loop() → None         # exponential backoff: 1s→2s→…→30s; reset on success; increment disconnect_count on failure
  ._message_loop(ws) → None         # recv with 1s timeout; pong tracking; ConnectionError on pong timeout
  ._dispatch_message(raw: dict) → None  # extract isSnapshot flag → normalize_message → on_message_cb(event, snapshot=bool)

_extract_snapshot_flag(raw: dict) → bool  # raw["data"]["isSnapshot"] if data is dict, else False

---

## redis_layer/keys.py additions  [HL-PR-04/2026-03-05]
hl_dedupe(stream, symbol) → str           # hl:dedupe:{stream}:{symbol} (Redis SET, TTL=3600s)
hl_stream(symbol, event_type) → str       # hl:stream:{symbol}:{event_type} (Redis Stream)
hl_latency(stage: str) → str              # hl:latency:{stage} (sorted_set, score=latency_ms, cap=1000)  [HL-PR-14/2026-03-05]

---

## redis_layer/operations.py additions  [HL-PR-04/2026-03-05]
  .set_add(key, member: str) → bool       # sadd; True if newly added, False if already present
  .set_is_member(key, member: str) → bool # sismember

---

## redis_layer/operations.py additions  [HL-PR-10/2026-03-09]
  .hash_increment(key, field, by=1) → int  # HINCRBY; atomically increments hash integer field; returns new value

---

## storage/raw_writer.py  [HL-PR-04/2026-03-05]
RawWriter(base_dir: str, redis_ops: RedisOperations)
  .write(stream, symbol, event_dict: dict) → None
    # rotate_if_needed → dedupe check (skip snapshots) → gzip.open("ab") write → sha256 update
  .rotate_if_needed() → None
    # close+manifest any stream whose UTC date changed; state removed (re-opened on next write)
  .flush_manifest() → None
    # write {schema_version:1, records, sha256, captured_at} to {base_dir}/{stream}/{symbol}/{date}.manifest.json
  .get_stats() → dict                     # {"write_count": int, "dup_count": int}
  NOTE: sha256 covers uncompressed JSONL bytes; gzip file is multiple members (one per write call)
  NOTE: snapshot events (_snapshot key present) bypass dedupe; trade_id events without _snapshot are deduped

---

## backtest/replay.py  [HL-PR-05/2026-03-05]
STREAM_PRIORITY: dict[str, int]  # trades=0, l2Book=1, bbo=2, candle=3, activeAssetCtx=4
STREAM_EVENT_CLASS: dict[str, type]  # trades→Trade, l2Book→L2Book, candle→Candle, activeAssetCtx→OI; bbo absent

ReplayRunner(data_dir: str)
  # data_dir = per-stream root (e.g. data/raw/hyperliquid/)
  # files at: {data_dir}/{stream}/{symbol}/{YYYY-MM-DD}.jsonl.gz
  .replay(symbols: list[str], date_range: tuple[date, date], on_event_cb: Callable[[DomainEvent], None]) → None
    # heap-merge all streams; emit canonical events in strict exchange_ts order
    # tie-break by stream priority; missing files → WARNING + skip; bbo silently skipped
  ._load_stream(stream: str, symbol: str, dt: date) → list[dict]
    # reads JSONL.gz; returns [] + WARNING if missing; raises on corrupt data
  NOTE: no Redis dependency — entirely file-based; _snapshot key in dicts silently ignored by from_dict()

---

## monitoring/latency.py  [HL-PR-14/2026-03-05]
VALID_STAGES: frozenset[str]  # {"ingest", "feature", "signal", "risk", "oms", "fill", "e2e"}
DEFAULT_BUDGETS: dict[str, float]  # ingest=50, feature=10, signal=20, risk=20, oms=50, fill=100, e2e=200
compute_percentiles(values: list[float]) → dict  # {p50, p95, p99, max, count}; empty→all 0.0, count=0
LatencyTracker(redis_ops: RedisOperations)
  .record(stage: str, latency_ms: float) → None   # sorted_set_add(hl:latency:{stage}, {member: score}); trim 1000
  .get_percentiles(stage: str) → dict              # returns compute_percentiles of sorted set scores
  .check_budgets(budgets: dict | None) → list[str] # returns breached stage names where P95 > budget; logs WARNING

---

## execution/errors.py  [HL-PR-13/2026-03-05]
HLError(Exception)                          — base for all HL execution errors
RetryableError(HLError)                     — transient; OMS may retry
RejectError(HLError, reason: str)           — deterministic reject; do not retry
  .reason: str                              — machine-readable code e.g. "min_notional"
RiskStopError(HLError)                      — risk circuit breaker; halt trading

---

## execution/validate.py  [HL-PR-13/2026-03-05]
PreTradeValidator(meta: AssetConfig)
  .check_min_notional(size: float, price: float) → bool
    # True if size * price >= meta.min_notional
  .check_oracle_distance(entry_px: float, oracle_px: float, max_bps: float = 200.0) → bool
    # True if |entry_px - oracle_px| / oracle_px * 10_000 <= max_bps
  .check_tick_lot(size: float, price: float) → bool
    # True if size % lot_size ≈ 0 AND price % tick_size ≈ 0 (rel_tol=1e-9)

---

## execution/paper_sim.py  [HL-PR-13/2026-03-05]
@dataclass Order(market: str, side: Side, size: float)
@dataclass PaperSimConfig(min_notional_usd=10.0, oracle_distance_bps=200.0, latency_ms=0.0)
@dataclass PaperFillResult(filled: bool, filled_size: float, avg_px: float | None, slippage_bps: float | None, reject_reason: str | None)
  reject_reason: "min_notional" | "oracle_distance" | None
PaperSim(config: PaperSimConfig = PaperSimConfig())
  .fill(order: Order, l2_snapshot: dict, oracle_px: float, mid_px: float) → PaperFillResult
    # IOC sweep; checks min_notional → oracle_distance → sleep(latency_ms) → sweep L2
    # slippage_bps = (avg_fill_px - mid_px) / mid_px * 10_000 * side_sign  (adverse = positive)
    # l2_snapshot format: {"asks": [[px, sz], ...], "bids": [[px, sz], ...]}

---

## venues/hyperliquid/normalize.py  [HL-PR-03/2026-03-04]
normalize_message(raw: dict) → Trade | L2Book | Candle | OI | None
  Channel routing:
    "trades"         → Trade (first item; None if list empty)
    "l2Book"         → L2Book (levels[0]=bids, levels[1]=asks; px/sz as float)
    "candle"         → Candle (timeframe from data["i"]: "1m"→M1, "5m"→M5, "15m"→M15)
    "activeAssetCtx" → OI (open_interest + funding_rate + mark_px + oracle_px from ctx)  [HL-PR-06/2026-03-09]
    "bbo" | "pong"   → None
    anything else    → None
  Side mapping: "B"→Side.LONG ("Buy"), "A"→Side.SHORT ("Ask/Sell")
  All field parsing wrapped in try/except (KeyError, ValueError, TypeError, IndexError) → None

---

## domain/events.py OI extension  [HL-PR-06/2026-03-09]
OI(exchange_ts, market, open_interest, funding_rate=None, mark_px=None, oracle_px=None)
  NOTE: funding_rate, mark_px, oracle_px are optional (backwards-compatible); populated from activeAssetCtx ctx dict

---

## redis_layer/keys.py additions  [HL-PR-06/2026-03-09]
hl_features(symbol: str) → str    # hl:features:{symbol}:latest (string, JSON snapshot)

---

## redis_layer/keys.py additions  [HL-PR-10/2026-03-09]
hl_trade_log(trade_id: str) → str       # hl:trade_log:{trade_id} (hash; mirrors Polymarket trade:log fields)
hl_monitoring_metrics() → str           # hl:monitoring:metrics (hash; fills_total, rejects_total, signals_total, reconnects_total, last_cycle_ts)

---

## features/ta.py  [HL-PR-06/2026-03-09]
StreamingATR(period=14)
  .update(high, low, prev_close: float | None) → float | None
    # None during warmup (< period bars); prev_close=None → TR=high-low; Wilder smoothing after warmup
StreamingEMA(period: int)
  .update(value: float) → float | None
    # None until period values seen; warmup seed = SMA; alpha=2/(period+1)
StreamingVWAP()
  .update(price, volume) → float | None  # cumulative VWAP; None if total_vol==0
  .reset() → None                         # call at start of new session/day
StreamingADX(period=14)
  .update(high, low, prev_close: float | None) → float | None
    # None until ~2*period bars; Wilder's ADX (phase0→phase1→phase2); stores prev_high/low internally
StreamingBBands(period=20, num_std=2.0)
  .update(value: float) → tuple[float, float, float] | None
    # Returns (upper, middle, lower) or None; population std dev

---

## features/microstructure.py  [HL-PR-06/2026-03-09]
spread_bps(bid, ask) → float                                  # (ask-bid)/mid*10_000; 0.0 if bid/ask<=0
l2_imbalance(bids, asks, depth_levels=5) → float             # (bid_vol-ask_vol)/(bid_vol+ask_vol); positive=bullish
ofi(prev_bids, prev_asks, curr_bids, curr_asks) → float      # delta_bid - delta_ask at best level; 0.0 if empty
depth_at_bps(side_levels, mid, bps) → float                  # sum qty within bps of mid

---

## features/registry.py  [HL-PR-06/2026-03-09]
FEATURE_NAMES: list[str]   # 30 canonical snapshot keys (all keys in OnlineFeatureEngine.get_snapshot())

---

## market_data/candles.py  [HL-PR-06/2026-03-09]
@dataclass ClosedBar(symbol, timeframe, open_ts_ms, open, high, low, close, volume, trades, bar_count)
  timeframe: "1m" | "5m" | "15m"
  bar_count: number of 1m bars aggregated (1 for 1m bars)
CandleAggregator()
  .on_1m_close(bar: Candle) → list[ClosedBar]
    # Always emits 1m bar; emits 5m bar when bucket_5m changes; emits 15m bar when bucket_15m changes
    # Wall-clock buckets: 5m = ts//300_000*300_000; 15m = ts//900_000*900_000
    # One instance per symbol

---

## market_data/orderbook.py  [HL-PR-06/2026-03-09]
OrderBook()
  .update(l2_event: L2Book) → None  # saves prev_bids/asks before updating
  .best_bid() → float | None
  .best_ask() → float | None
  .depth_at_pct(pct: float, side: "bid"|"ask") → float
  .bids, .asks, .prev_bids, .prev_asks: list[list[float]]  (properties)
  NOTE: named OrderBook (not L2Book) to avoid collision with domain.events.L2Book

---

## storage/run_store.py  [HL-PR-12/2026-03-09]
RunStore(db_path: str)
  .initialize() → None
    # CREATE TABLE IF NOT EXISTS runs; PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL
    # NOTE: WAL mode requires a real file — :memory: stays in 'memory' mode
  .start_run(config_dict: dict, code_version: str, data_hash: str) → int
    # sanitize config_dict (drops keys containing 'key'/'secret'/'token'); INSERT status='running'; returns run_id
  .end_run(run_id: int, metrics_dict: dict, equity_csv_path: str, trade_ledger_csv_path: str | None = None) → None
    # UPDATE status='complete', metrics_json, equity_csv_path, trade_ledger_csv_path
  .get_run(run_id: int) → dict
    # SELECT *; raises KeyError if not found; config_json→dict, metrics_json→dict|None
  .list_runs(limit: int = 20) → list[dict]
    # SELECT * ORDER BY started_at DESC LIMIT ?; deserializes config+metrics
  dict keys: id, started_at, config (dict), code_version, data_hash, metrics (dict|None), equity_csv_path, trade_ledger_csv_path, status
  NOTE: standalone — does NOT use DatabaseManager or schema.py

---

## features/online.py  [HL-PR-06/2026-03-09]
OnlineFeatureEngine(redis_ops: RedisOperations)
  .on_event(event: object) → None
    # Dispatch: Candle(M1)→aggregator→bar-close TA; L2Book→microstructure; OI→macro+Redis write
    # Trade events ignored (reserved)
  .get_snapshot(symbol: str) → dict
    # Returns all FEATURE_NAMES keys; None during warmup; writes to Redis on bar-close and OI events
    # Redis key: hl:features:{symbol}:latest = json.dumps(snapshot)
  Snapshot keys: atr_1m, ema9_1m, ema20_1m, ema21_1m, vwap_1m, adx_1m, bb_upper/mid/lower_1m,
    atr/ema9/ema20/ema21 for 5m and 15m; spread_bps, l2_imbalance, ofi, depth_bid/ask_50bps;
    funding_rate, open_interest, mark_px, oracle_px; symbol, updated_ts_ms

---

## backtest/simulator.py  [HL-PR-07/2026-03-09]
ExecutionKPIs(slippage_p50_bps, slippage_p95_bps, reject_rate, ioc_hit_rate, fill_latency_mock_ms)
SimResult(equity_curve: pd.Series, trade_ledger: pd.DataFrame, exec_kpis: ExecutionKPIs)
BacktestSimulator(config: dict[str, Any] | None = None)
  .run(strategy: object, events: list[object]) → SimResult
    # Replays HL events through OnlineFeatureEngine; strategy returns signed target qty per event
    # Simulates IOC taker fills against current L2 book; applies fees, funding, slippage, partial fills

---

## backtest/reports.py  [HL-PR-07/2026-03-09]
BacktestMetrics(sharpe, sortino, max_dd, win_rate, expectancy, turnover, capacity_proxy)
compute_metrics(sim_result: SimResult) → BacktestMetrics
render_report(metrics: BacktestMetrics) → str
generate(sim_result: SimResult) → BacktestMetrics  [HL-PR-10/2026-03-09]  # calls compute_metrics, prints render_report to stdout, returns metrics

---

## backtest/walkforward.py  [HL-PR-07/2026-03-09]
WalkForwardRunner(config: dict[str, Any] | None, strategy_class: type)
  .run(events: list[object], train_days: int, test_days: int, embargo_days: int) → list[SimResult]
    # Re-instantiates strategy per split; fit() sees train window only; simulator runs on embargo-separated test window


---

## redis_layer/keys.py additions  [HL-PR-08/2026-03-09]
hl_signals(symbol: str) → str      # hl:signals:{symbol} (Redis Stream, published by strategy layer)

---

## strategy/base.py  [HL-PR-08/2026-03-09]
@dataclass Signal(symbol: str, side: Side, size: float, confidence: float, setup_id: str, metadata: dict, exchange_ts: int)
  NOTE: size is placeholder 1.0 until HL-PR-09 position sizing; exchange_ts from features["updated_ts_ms"]

class BaseStrategy(ABC)
  __init__(config: dict) → None
  on_bar(features: dict) → Signal | None  [abstract]
    # features = snapshot dict from OnlineFeatureEngine; all FEATURE_NAMES keys present (may be None in warmup)
    # Returns Signal on match; None on regime reject, lockout, warmup, or missing data (never raises)

publish_signal(redis_ops: RedisOperations, signal: Signal) → None
  # stream_add(hl:signals:{symbol}, {exchange_ts, setup_id, side, confidence, symbol}, maxlen=1000)
  # All values as str for Redis Stream compatibility

---

## strategy/regimes.py  [HL-PR-08/2026-03-09]
RegimeFilter(config: dict)
  # Config defaults: adx_trend_min=25.0, adx_range_max=20.0, spread_bps_lockout=20.0, vol_lockout_atr_bps=100.0
  .volatility_lockout(features: dict) → bool
    # MANDATORY — must be called first in every on_bar(); non-disableable per §6 Risk Notes
    # True if spread_bps > lockout OR atr_1m/oracle_px*10_000 > vol_lockout_atr_bps
  .is_trend(features: dict) → bool
    # adx_1m > adx_trend_min AND ema20_15m slope > 0 (vs internal _prev_ema20_15m)
    # NOTE: using adx_1m as proxy for 15m ADX — adx_15m not computed by feature engine
    # Updates _prev_ema20_15m on every call; returns False on first call (no previous value)
  .is_range(features: dict) → bool
    # adx_1m < adx_range_max; False if adx_1m is None (warmup guard)
  NOTE: stateful — instantiate one per symbol; fresh instance per test

---

## strategy/trend.py  [HL-PR-08/2026-03-09]
SETUP_ID = "hl_trend_continuation"
TrendContinuationStrategy(config: dict)  # extends BaseStrategy
  # Config defaults: imbalance_min=0.10, confidence=0.65, default_size=1.0
  .on_bar(features: dict) → Signal | None
    # Gate order: volatility_lockout → is_trend → ema9_5m > ema21_5m → l2_imbalance > imbalance_min
    # Returns Signal(side=LONG) on pass; None otherwise

---

## strategy/mean_reversion.py  [HL-PR-08/2026-03-09]
SETUP_ID = "hl_mean_reversion"
MeanReversionStrategy(config: dict)  # extends BaseStrategy
  # Config defaults: z_threshold=1.5, vol_cap_bps=100.0, imbalance_min=0.05, confidence=0.60, default_size=1.0
  .on_bar(features: dict) → Signal | None
    # Gate order: volatility_lockout → is_range → vol check → VWAP deviation → imbalance direction
    # LONG if oracle_px < vwap_1m - z*atr_1m AND imbalance > imbalance_min
    # SHORT if oracle_px > vwap_1m + z*atr_1m AND imbalance < -imbalance_min
    # Falls back oracle_px→mark_px for current price

---

## strategy/breakout.py  [HL-PR-08/2026-03-09]
SETUP_ID = "hl_breakout"
BreakoutStrategy(config: dict)  # extends BaseStrategy
  # Config defaults: compression_ratio=0.70, atr_window=20, spread_cap_bps=15.0, imbalance_threshold=0.05, confidence=0.62, default_size=1.0
  ._atr_history: deque[float]  # maxlen=atr_window; accumulates atr_5m per bar
  .on_bar(features: dict) → Signal | None
    # Gate order: volatility_lockout → accumulate atr_5m → warmup guard (len < window) → ATR compression → spread cap → imbalance direction
    # Compressed: current atr_5m / mean(_atr_history) < compression_ratio
    # LONG if imbalance > threshold; SHORT if imbalance < -threshold; None if neutral

---

## strategy/__init__.py  [HL-PR-08/2026-03-09]
Re-exports: Signal, BaseStrategy, publish_signal, RegimeFilter, TrendContinuationStrategy, MeanReversionStrategy, BreakoutStrategy
Import pattern: from strategy import Signal, TrendContinuationStrategy  (PYTHONPATH=src)

---

## execution/oms.py  [HL-PR-10/2026-03-09]
@dataclass Position(symbol: str, side: Side, size: float, entry_px: float, entry_ts: float)
@dataclass FillResult(filled: bool, fill_px: float | None, size: float, reject_reason: str | None)
OrderManagementSystem(paper_sim: PaperSim, risk_limits: HLRiskLimits, kill_switch: HLKillSwitch, circuit_breaker: HLCircuitBreaker, redis_ops: RedisOperations, capital_usd=10_000.0)
  .open_positions: dict[str, Position]   # symbol → Position (replaced on new fill, not stacked)
  .realized_pnl_usd: float               # accumulated today; starts at 0.0 per OMS instance
  .submit(signal: Signal, l2_snapshot: dict | None, oracle_px: float | None, mid_px: float | None) → FillResult
    # Gate chain (fail-safe — never raises):
    #   1. kill_switch.is_active() → reject_reason="kill_switch"
    #   2. risk_limits.check_daily_loss(realized_pnl_usd, capital_usd)
    #   3. risk_limits.check_position_size(size_usd, capital_usd)
    #   4. risk_limits.check_exposure(open_positions_sizes, size_usd, capital_usd)
    #   5. circuit_breaker.is_tripped() → reject_reason="circuit_breaker"
    #   6. l2_snapshot is None → reject_reason="no_market_data"
    #   7. paper_sim.fill(order, l2_snapshot, oracle_px, mid_px)
    # On fill: updates open_positions, writes hl:trade_log:{trade_id} hash, records CB success/slippage
    # Trade log hash fields: trade_id, symbol, side, size, fill_px, slippage_bps, reject_reason,
    #   setup_id, confidence, exchange_ts, filled_ts, capital_usd
    # Trade ID format: f"hl_{signal.symbol}_{int(time.time()*1000)}"

---

## execution/router.py  [HL-PR-10/2026-03-09]
ExecutionRouter(config: dict)
  # config keys: paper_mode (bool, default True)
  .get_adapter() → PaperSim
    # Returns PaperSim() when paper_mode=True; raises NotImplementedError for live mode

---

## execution/__init__.py  [HL-PR-10/2026-03-09]
Re-exports: FillResult, OrderManagementSystem, Position

---

## monitoring/metrics.py  [HL-PR-10/2026-03-09]
MetricsEmitter(redis_ops: RedisOperations)
  .increment(field: str, by: int = 1) → None   # HINCRBY hl:monitoring:metrics field by; fail-safe
  .set(field: str, value: int | float | str) → None  # HSET hl:monitoring:metrics field str(value); fail-safe
  .get_all() → dict                              # HGETALL hl:monitoring:metrics; {} on error

---

## monitoring/health.py  [HL-PR-10/2026-03-09]
HealthChecker(ws_client, redis_ops: RedisOperations, kill_switch: HLKillSwitch)
  # ws_client duck-typed: must have .get_stats() → dict with "subscription_count"
  .check() → dict
    # Returns: ws_connected (subscription_count>0), data_fresh (system:data_stale!="1"),
    #          kill_switch_active (kill_switch.is_active()), last_event_age_sec (float)
  .record_event() → None   # Update internal _last_event_ts = time.time()

---

## monitoring/__init__.py  [HL-PR-10/2026-03-09]
Re-exports: HealthChecker, LatencyTracker, MetricsEmitter

---

## risk/hl_limits.py  [HL-PR-09/2026-03-10]
@dataclass(frozen=True) RiskDecision(approved: bool, reason: str)

HLRiskLimits(config: dict)
  # Config keys: daily_loss_cap_pct (default 0.03), max_position_pct (default 0.05),
  #              max_total_exposure_pct (default 0.20)
  .check_daily_loss(realized_pnl_usd: float, capital_usd: float) → RiskDecision
    # approved=False + reason="daily_loss_cap" if realized_pnl <= -(daily_loss_cap_pct * capital)
  .check_position_size(size_usd: float, capital_usd: float) → RiskDecision
    # approved=False + reason="position_too_large" if size_usd > max_position_pct * capital
  .check_exposure(open_positions: list, new_size_usd: float, capital_usd: float) → RiskDecision
    # approved=False + reason="exposure_limit" if total > max_total_exposure_pct * capital
  NOTE: all methods are fail-safe — never raise; default approved=True on unexpected error

---

## risk/hl_kill_switch.py  [HL-PR-09/2026-03-10]
HLKillSwitch(redis_ops: RedisOperations)
  .activate(reason: str) → None    # string_set(hl:kill_switch, "1"); string_set(hl:kill_switch_reason, reason)
  .deactivate() → None              # string_set(hl:kill_switch, "0")
  .is_active() → bool               # string_get(hl:kill_switch) == "1"; default False on error
  .get_reason() → str | None        # string_get(hl:kill_switch_reason)

---

## risk/hl_circuit_breakers.py  [HL-PR-09/2026-03-10]
HLCircuitBreaker(redis_ops: RedisOperations, config: dict)
  # Config keys: cooldown_sec (default 300), max_consecutive_rejects (default 5),
  #              max_slippage_breaches_in_window (default 3)
  # State stored in Redis hash hl:circuit_breaker:state; persists across restarts
  .is_tripped() → bool              # True if trip_reason set and not yet cooled down
  .record_reject() → None           # increments consecutive_rejects; trips if >= max
  .record_success() → None          # resets consecutive_rejects to 0
  .record_slippage_breach() → None  # appends timestamp to slippage_history; trips if >= max in window
  .record_ws_disconnect() → None    # appends timestamp to ws_disconnect_times; trips if >= 3 in 60s
  .reset() → None                   # clears all state fields in Redis hash
  NOTE: all methods fail-safe; auto-reset after cooldown_sec on is_tripped() check

---

## risk/hl_sizing.py  [HL-PR-09/2026-03-10]
compute_size(signal: Signal, capital_usd: float, atr: float | None, config: dict) → float
  # Signal protocol: requires .price: float
  # Formula: raw_size = (risk_pct * capital) / (k_atr * atr * price); capped at capital * max_position_pct
  # Returns 0.0 if atr is None/<=0, price<=0, or on any error
  # Config keys: risk_pct (default 0.01), k_atr (default 2.0), max_position_pct (default 0.05)

---

## redis_layer/keys.py additions  [HL-PR-09/2026-03-10]
hl_kill_switch() → str              # hl:kill_switch ("1"=active, "0"=inactive)
hl_kill_switch_reason() → str       # hl:kill_switch_reason (human-readable string)
hl_circuit_breaker_state() → str    # hl:circuit_breaker:state (hash with state fields)

---

## agents/hl_agent.py  [HL-PR-16/2026-03-10]
HLTradingAgent(config: HLConfig, meta: HLMeta, redis_ops: RedisOperations,
               risk_config: dict, strategy_config: dict,
               capital_usd: float = 10_000.0, paper_mode: bool = True)
  # Raises NotImplementedError immediately if paper_mode=False
  # Builds: HLKillSwitch, HLCircuitBreaker, HLRiskLimits, PaperSim, OrderManagementSystem,
  #         OnlineFeatureEngine, per-symbol strategy instances (Trend+MeanRev+Breakout),
  #         HLWebSocketClient, MetricsEmitter, LatencyTracker, HealthChecker
  .run() → None  (async)
    # Subscribes WS to l2Book + candle per symbol; starts reconnect loop + health_loop task
    # Loops until kill_switch.is_active() or CancelledError/KeyboardInterrupt
    # Cleanup: health_task.cancel(); ws.disconnect()
  ._on_message(raw_event, snapshot: bool = False) → None
    # WS callback: feature_engine.on_event() → _on_bar_close if Candle(M1)
    # Records e2e latency via LatencyTracker.record("e2e", ms)
  ._on_bar_close(symbol: str) → None
    # feature_engine.get_snapshot(symbol) → each strategy.on_bar(features)
    # For non-None signals: compute_size() overrides Signal.size (0.0 during ATR warmup)
    # publish_signal() → OMS.submit() → metrics.increment(fills/rejects)
    # If reject_reason=="circuit_breaker": kill_switch.activate("circuit_breaker_tripped")
  ._health_loop() → None  (async)
    # HealthChecker.check() every 60s; logs WARNING if ws_connected=False or data_fresh=False

## scripts/run_hl.py  [HL-PR-16/2026-03-10]
CLI entry point: python scripts/run_hl.py [--testnet] [--symbols BTC ETH] [--config PATH] [--capital USD]
  # Loads HLConfig, bootstraps HLMeta, creates RedisClient + HLTradingAgent, runs asyncio.run(agent.run())
  # Default: testnet=True, capital=10_000.0

---

## monitoring/alerts.py  [HL-PR-18/2026-03-10]
@dataclass AlertThresholds(daily_loss_pct_warn=0.015, daily_loss_pct_critical=0.025, ws_disconnect_count_warn=3)

HLAlertSender (ABC)
  .send(level: str, event: str, message: str, context: dict) → None  [abstract; never raises]

HLLogAlertSender(HLAlertSender)  — always active; logs at WARNING
HLWebhookAlertSender(HLAlertSender)  — fires POST to HL_ALERT_WEBHOOK_URL if set; fail-safe

AlertManager(thresholds: AlertThresholds | None = None)
  # Auto-adds HLWebhookAlertSender if HL_ALERT_WEBHOOK_URL env var set at construction time
  .alert_daily_loss(pct: float, capital: float) → None   # "warning" if < daily_loss_pct_critical, else "critical"
  .alert_circuit_breaker(reason: str) → None             # level="critical"
  .alert_kill_switch(reason: str) → None                 # level="critical"
  .alert_ws_disconnects(count: int) → None               # level="warning"
  .alert_data_stale(age_sec: float) → None               # level="critical"

---

## pre_trade/  [HL Pre-Trade Framework 2026-03-15]
HL track only; 9-question pre-trade checklist upstream of OMS.

**pre_trade/context.py**
  PreTradeContext  — dataclass: narrative, bias, key_level, setup_type, trigger, fta_zone, stop_loss, entry_rules, exit_rules, symbol, timeframe, confidence_score, generated_at, agent_sources
  EntryPlaybook     — size_pct, confirmations, scale_in; to_dict() / from_dict()
  ExitPlaybook      — targets, partials, invalidation_price; to_dict() / from_dict()
  build_context_from_signal(symbol, setup_id, side, confidence, exchange_ts, features=None) → PreTradeContext
  PreTradeContext.to_dict(), .to_json(), .from_dict(), .from_json()

**pre_trade/framework_gate.py**
  PreTradeContextValidator(min_completeness_fields=5, blocking=False)
    .validate(ctx: PreTradeContext) → tuple[bool, float, str | None]  # (passed, score, block_reason)
  completeness_count(ctx) → int   # 1–9 non-placeholder fields
  completeness_score(ctx) → float  # count/9.0

---

## execution/oms.py  [HL-PR-18/2026-03-10 — updated]
OrderManagementSystem.__init__ gains:
  alert_manager: AlertManager | None = None  (optional last param)
  # When set: calls alert_manager.alert_kill_switch() on Gate 1 trip
  #           calls alert_manager.alert_circuit_breaker() on Gate 5 trip

OrderManagementSystem.submit(signal, l2_snapshot=..., oracle_px=..., mid_px=..., pre_trade_context: PreTradeContext | None = None, pre_trade_score: float | None = None) → FillResult
  # When pre_trade_context provided, written to hl:trade_log hash and hl_fills (pre_trade_context, pre_trade_score, pre_trade_blocked, pre_trade_block_reason)

---

## venues/hyperliquid/exchange_client.py  [HL-PR-17/2026-03-10]
HLExchangeClient(config: HLConfig, private_key: str, nonce_allocator: NonceAllocator, meta: HLMeta)
  # Raises ValueError if config.testnet=False and HYPERLIQUID_ALLOW_MAINNET not set
  .place_order(symbol, side: Side, size, price, order_type="Limit", reduce_only=False, cloid=None) → OrderAck
  .cancel_order(symbol: str, order_id: str) → bool
  .cancel_all(symbol: str | None = None) → int
  NOTE: testnet-only; private_key from env HYPERLIQUID_PRIVATE_KEY; eth-account dep required

## execution/nonce.py  [HL-PR-17/2026-03-10]
NonceAllocator(redis_ops: RedisOperations)
  REDIS_KEY = "hl:nonce:counter"
  .next() → int   # atomic INCR; monotonically increasing; bootstrapped to max(counter, now_ms)

## execution/retry.py  [HL-PR-17/2026-03-10]
RetryOrchestrator(max_retries=3, base_delay_sec=0.5, kill_switch=None)
  .run(fn: Callable, *args, **kwargs) → Any
    # RetryableError → retry up to max_retries with base*2^attempt backoff
    # RejectError → re-raise immediately (0 retries)
    # RiskStopError → kill_switch.activate(reason) + re-raise (0 retries)

## venues/hyperliquid/meta.py  [HL-PR-17/2026-03-10 — updated]
load_meta(api_base: str) → HLMeta
  # Now makes 2 POST calls: "meta" (universe) + "allMids" (price tick inference)
  # tick_size inferred via _infer_tick_size(mid_price): ≥10k→0.1, ≥100→0.01, else 0.001
_infer_tick_size(mid_price: float) → float

---

## venues/hyperliquid/ws_client.py  [Fix/2026-03-15 — updated]
HLWebSocketClient.subscribe(topic: str, coin: str, interval: str | None = None) → None
  # interval required for "candle" subs (e.g. "1m"); omit for trades/l2Book/bbo
  # Without interval, HL WS silently drops candle subs → no candle data → strategies never run
HLWebSocketClient._dispatch_message(raw: dict) → None
  # Now handles list result from normalize_message: iterates and calls callback once per event

---

## venues/hyperliquid/normalize.py  [Fix/2026-03-15 — updated]
normalize_message(raw: dict) → list[Trade] | L2Book | Candle | OI | None
  # trades channel now returns list[Trade] (all items in batch, not just data[0])
  # all other channels unchanged: single event or None

---

## monitoring/health.py  [Fix/2026-03-15 — updated]
HealthChecker.check() → dict
  # Now also writes hl:ws:connected = "1"|"0" to Redis after computing ws_connected
  # Previously only returned in-memory dict; /monitor hl was always reading nil

## agents/hl_agent.py  [Fix/2026-03-15 — updated]
HLTradingAgent.run() → None
  # Now subscribes to "activeAssetCtx" for each symbol (added after l2Book/trades/candle)
  # Required to receive oracle_px, mark_px, open_interest, funding_rate via OI domain events
HLTradingAgent._on_message(raw_event, snapshot: bool = False) → None
  # snapshot=True: feature_engine receives event (seeds initial state); StreamWriter.write() SKIPPED
  # snapshot=False: both feature_engine and StreamWriter called (normal live data path)
  # Previously ignored snapshot flag → reconnect snapshot replays flooded trade stream
HLTradingAgent._on_bar_close(symbol) → None  [Pre-Trade Framework 2026-03-15]
  # After signal: build PreTradeContext via build_context_from_signal(); PreTradeContextValidator.validate()
  # If blocking and not passed: skip OMS.submit, log, increment rejects_total
  # If passed: OMS.submit(..., pre_trade_context=ctx, pre_trade_score=score)
  # strategy_config: pre_trade_min_fields (default 5), pre_trade_blocking (default False = LOG-ONLY)

## features/online.py  [Fix/2026-03-15 — updated]
OnlineFeatureEngine._on_l2book(event: L2Book) → None
  # Now calls _write_snapshot(symbol) after updating self._micro
  # Previously: microstructure only persisted on bar close or OI event
  # Now: spread_bps/l2_imbalance always fresh in hl:features:{symbol}:latest on every book update

---

## storage/hl_fills_repo.py  [2026-03-15]
initialize(db: DatabaseManager) → None
  # Creates hl_fills table + indexes + HL_FILLS_MIGRATIONS (pre_trade columns); safe on every startup
insert_hl_fill(db: DatabaseManager, fill_dict: dict) → None
  # INSERT OR IGNORE; keys: trade_id, symbol, side, size, fill_px, slippage_bps,
  # setup_id, confidence, exchange_ts, filled_ts (→ts), capital_usd
  # Optional: pre_trade_context (JSON str), pre_trade_score, pre_trade_blocked, pre_trade_block_reason
  # Does NOT commit — caller is responsible
get_hl_fills(db: DatabaseManager, since_ts: int | None = None, limit: int = 100) → list[dict]
  # SELECT * ORDER BY ts DESC LIMIT limit; optional WHERE ts >= since_ts
get_hl_fills_by_symbol(db: DatabaseManager, since_ts: int | None = None) → list[dict]
  # GROUP BY symbol → {symbol, fills, avg_slip, pnl}
get_hl_fills_by_setup(db: DatabaseManager, since_ts: int | None = None) → list[dict]
  # GROUP BY setup_id → {setup_id, fills, avg_slip, pnl}
get_hl_performance_summary(db: DatabaseManager, since_ts: int | None = None) → dict
  # {total_fills, avg_slippage_bps, total_pnl_usd, by_symbol, by_setup}

## dashboard_api/routes/hyperliquid.py  [2026-03-15 — additions]
GET /api/hl/fills?since_ts=<int>&limit=<int>  → list[dict]
GET /api/hl/fills/summary?since_ts=<int>       → dict

## dashboard_api/routes/hyperliquid.py  [2026-03-15 — additions: /hl/status, /hl/meta]
GET /api/hl/status?symbol=<str>  → dict  [2026-03-15]
  # automationStatus, halted, feedLatencyMs, circuitBreaker fields
  # Reuses _system_status() + _latest_feature_snapshot() helpers
GET /api/hl/meta  → dict  [2026-03-15]
  # {symbols: list[str], timeframes: list[str], paperMode: bool, liveModeEnabled: bool}
  # Reuses _load_symbols() + _DEFAULT_TIMEFRAMES

## features/online.py  [Fix/2026-03-19 — BUG-1 cache fix]
OnlineFeatureEngine.get_l2_snapshot(symbol: str) → dict | None
  # UPDATED BEHAVIOUR: now returns last cached non-empty snapshot when current book is
  # empty (e.g. between L2Book messages at bar-close, or after reconnect with empty book).
  # Returns None only when NO L2Book has ever been received for this symbol.
  # Internally: writes to self._last_l2_snapshot[symbol] when book has valid bids+asks;
  # falls back to self._last_l2_snapshot.get(symbol) when book is empty/missing.
  # Prior behaviour: returned None any time book.bids or book.asks was empty → all OMS fills
  # rejected as no_market_data.

## agents/hl_agent.py  [Fix/2026-03-19 — BUG-2 SystemClock wired]
HLTradingAgent.__init__: now builds self._clock = SystemClock(redis_ops)
  # SystemClock is called in _on_message for every domain event with exchange_ts.
  # _on_message now: update_from_exchange(exchange_ts) + skew_ok() after feature engine call.
  # skew_ok() writes system:data_stale="1" to Redis when |offset| > 500ms.
  # list[Trade] handled: uses raw_event[0].exchange_ts if event is a list.

## scripts/run_hl.py  [Fix/2026-03-19 — BUG-3 testnet default]
CLI --testnet: default changed from True → False
  # Previously: --testnet defaulted to True, always overriding YAML's testnet: false.
  # Now: --testnet is an opt-in flag; YAML config's testnet field is respected by default.

## config/schema.py + config/loader.py  [2026-03-20 — PR-Unified-Agents-01]
TradingConfig(venues: list[str])  # default ["polymarket"]
GlobalConfig.trading: TradingConfig
load_config: POLYSCALPER_TRADING_VENUES env → trading.venues (comma-separated, strip tokens)

## adapters/  [2026-03-20 — PR-Unified-Agents-01]
MarketListSource (Protocol): get_active_ids() → list[str]
SignalSource (Protocol): get_signals() → list[UnifiedSignal]
RiskSource (Protocol): get_risk_state() → RiskDecision  # adapters.types.RiskDecision, not risk.hl_limits
ExecutionAdapter (Protocol):
  submit_order(order: UnifiedOrder) → OrderResult
  cancel_order(order_id: str) → bool
  get_positions() → list[UnifiedPosition]
UnifiedSignal, UnifiedPosition, UnifiedOrder, OrderResult — frozen dataclasses
RiskDecision (approved: bool, reason: str, max_size: float) — frozen; unified scope only

## adapters/venue_router.py  [UA-Phase-5/2026-05-19]
VenueExecutionRouter(enabled_venues: list[str])
  .register(venue: str, adapter: ExecutionAdapter) → None
  .submit(order: UnifiedOrder) → OrderResult
    # reject_reason="venue_disabled" if order.venue not in enabled (normalized lower)
    # reject_reason="no_adapter" if enabled but no registration for that venue

## executor/poly_execution_adapter.py  [UA-Phase-5/2026-05-19]
PolymarketExecutionAdapter(clob: ClobAdapter)  # implements ExecutionAdapter
  .submit_order(order) → OrderResult  # symbol→market_id, order_type→intent; reject "wrong_venue" if venue≠polymarket
  .cancel_order(order_id) → bool  # delegates to clob
  .get_positions() → []  # Polymarket positions remain trade:pending / paper tracker — not unified here

## agents/executor_agent.py  [UA-Phase-5/2026-05-19]
ExecutorAgent(..., hl_executor: HLExecutorAgent | None = None)
  # run_cycle: shared system:data_stale gate; Polymarket leg only if polymarket ∈ trading.venues AND lifecycle ok;
  # if polymarket+hyperliquid and lifecycle blocks Poly, HL delegate still runs; risk veto on Poly skips Poly markets but allows HL when hyperliquid enabled;
  # _place_with_retry uses VenueExecutionRouter.submit(UnifiedOrder(venue=polymarket,...))

## agents/hl_data_pipeline.py  [2026-03-20 — PR-Unified-Agents-02]
HLDataPipelineAgent(config: GlobalConfig, hl_config: HLConfig, meta: HLMeta, redis_client: RedisClient, raw_data_dir: str = "data/raw")
  extends BaseAgent(name="hl_data_pipeline", …); heartbeat → system:health:hl_data_pipeline
  .start() → None  (BaseAgent)
  ._on_ws_event(event: object, snapshot: bool = False) → None
  # Daemon-thread asyncio WS; StreamWriter + OnlineFeatureEngine + RawWriter + SystemClock; run_cycle staleness + raw rotate; M1 Candle → redis_ops.publish(hl_bar_close(symbol), "")

## redis_layer/keys.py  [2026-03-20 — PR-Unified-Agents-02]
hl_bar_close(symbol: str) → str  # pub/sub channel hl:bar_close:{symbol}; KEY_REGISTRY type pubsub

## redis_layer/operations.py  [2026-03-20 — PR-Unified-Agents-02]
RedisOperations.publish(channel: str, message: str) → int

## venues/hyperliquid/adapters.py  [2026-03-20 — PR-Unified-Agents-02]
HLMarketListSource(hl_config: HLConfig)
  .get_active_ids() → list[str]  # list(hl_config.symbols); isinstance(..., MarketListSource) OK

## agents/hl_agent.py  [2026-03-20 — PR-Unified-Agents-02]
HLTradingAgent(..., use_pipeline: bool = False)
  # use_pipeline=True (Mode B): _ws/_feature_engine/_stream_writer/_clock None; async run() polls hl:bar_close:* via pubsub + asyncio.to_thread(get_message); _on_bar_close loads hl:features:{symbol}:latest via json.loads; OMS l2_snapshot=None

## scripts/run_hl.py  [2026-03-20 — PR-Unified-Agents-02]
CLI --use-pipeline  → load_config() + HLDataPipelineAgent in daemon thread + sleep(2) + HLTradingAgent(use_pipeline=True)

## agents/hl_ta_agent.py  [2026-03-22 — PR-Unified-Agents-03]
HLTAAgent(config: GlobalConfig, hl_config: HLConfig, redis_client: RedisClient, strategy_config: dict)
  extends BaseAgent(name="hl_ta"); heartbeat → system:health:hl_ta; _get_cycle_interval_sec() → 1.0
  .run_cycle() → hl:features:{symbol}:latest JSON; skip until updated_ts_ms advances; publish_signal (no compute_size)

## strategy/base.py  [2026-03-22 — PR-Unified-Agents-03]
publish_signal(redis_ops, signal) → None  # stream fields + "price" str(getattr(signal, "price", 0.0))

## redis_layer/stream_utils.py  [2026-03-22 — PR-Unified-Agents-04]
exclusive_stream_start(stream_id: str) → str  # XRANGE lower bound strictly after last id; "0-0" reads from stream start

## venues/hyperliquid/adapters.py  [2026-03-22 — PR-Unified-Agents-03 / 04]
HLSignalSource(redis_ops: RedisOperations, symbols: list[str])
  .get_signals() → list[UnifiedSignal]  # XRANGE hl:signals:{symbol} via exclusive_stream_start per symbol
HLRiskSource(redis_ops, capital_usd: float, risk_config: dict).get_risk_state() → adapters.types.RiskDecision
HLExecutionAdapter(redis_ops, symbols: list[str])  # paper submit_order / cancel_order / get_positions from hl:executor:positions

## agents/hl_agent.py  [2026-03-22 — PR-Unified-Agents-03]
HLTradingAgent(..., use_ta_agent: bool = False)  # requires use_pipeline=True; Mode C skips in-process strategies
  ._consume_signals_and_execute(symbol: str) → None  # new stream entries → Signal → compute_size → pre-trade → OMS (l2_snapshot=None)
  # use_ta_agent=True: run() asyncio.sleep(1.0) loop over symbols calling _consume_signals_and_execute (no hl:bar_close pub/sub)

## scripts/run_hl.py  [2026-03-22 — PR-Unified-Agents-03]
CLI --use-ta-agent → forces use_pipeline; HLTAAgent.start in daemon thread + sleep(2); HLTradingAgent(use_ta_agent=True)

## redis_layer/keys.py  [2026-03-22 — PR-Unified-Agents-04]
hl_risk_approved(symbol: str) → str  # stream hl:risk_approved:{symbol}
hl_executor_realized_pnl() → str
hl_executor_positions() → str

## agents/hl_risk_agent.py  [2026-03-22 — PR-Unified-Agents-04]
HLRiskAgent(config: GlobalConfig, hl_config: HLConfig, redis_client: RedisClient, risk_config: dict, strategy_config: dict, capital_usd=10_000.0)
  extends BaseAgent(name="hl_risk"); _get_cycle_interval_sec() → 1.0; HLSignalSource → gates → stream hl:risk_approved:{symbol}

## agents/hl_executor_agent.py  [2026-03-22 — PR-Unified-Agents-04]
HLExecutorAgent(config: GlobalConfig, hl_config: HLConfig, redis_client: RedisClient, risk_config: dict, capital_usd=10_000.0, db=None)
  extends BaseAgent(name="hl_executor"); _get_cycle_interval_sec() → 1.0; hl:risk_approved:* via exclusive_stream_start; PaperSim + HLCircuitBreaker + HLKillSwitch; hl:trade_log, hl_executor_positions(), hl_executor_realized_pnl()

## agents/hl_agent.py  [2026-03-22 — PR-Unified-Agents-04]
HLTradingAgent(..., use_risk_executor: bool = False)  # requires use_ta_agent=True; Mode D: no OMS/PaperSim/HLRiskLimits/HLCircuitBreaker/PreTradeContextValidator; _KillSwitchReader; run() idle until kill switch (fully decomposed shell)

## scripts/run_hl.py  [2026-03-22 — PR-Unified-Agents-04]
CLI --fully-decomposed → use_ta + pipeline; HLRiskAgent + HLExecutorAgent daemon threads + sleep; HLTradingAgent(use_risk_executor=True)

---

## tests/integration/test_hl_unified_pipeline_e2e.py  [UA-Phase-5/2026-05-19]
test_hl_signal_risk_executor_paper_fill_chain — fakeredis; seeds hl:features:BTC:latest; publish_signal → HLRiskAgent._initialize+run_cycle → hl:risk_approved:BTC; HLExecutorAgent._initialize+run_cycle → hl:trade_log:* with fill_px

NOTE: `market_data/collector.py` (`MarketDataCollector`) removed in UA Phase 5 — superseded by `HLDataPipelineAgent`; staleness covered in `tests/unit/test_hl_data_pipeline.py`.

## agents/hl_executor_agent.py  [2026-05-19 — Cleanup-02]
HLExecutorAgent._initialize() now seeds `_last_ids[symbol]` from `redis_ops.stream_rev_range(hl_risk_approved(symbol), count=1)` so cold start skips the stale `hl:risk_approved` backlog (paper rejects on stale approvals trip the consecutive-rejects circuit breaker and latch `hl:kill_switch`). Bytes ids are decoded; any exception during seeding logs a warning and leaves the cursor at `"0-0"` (fail-safe). Constructor signature unchanged.
  Regression test: `tests/unit/test_hl_executor_agent.py::test_init_skips_stale_risk_approved_backlog`

## storage/hl_fills_repo.py  [2026-05-19 — Cleanup-03]
clear_all_hl_fills(db: DatabaseManager) → int  # DELETE all rows from hl_fills; commits; returns rowcount. Used by scripts/clean_hl_paper_state.py.
  Regression test: `tests/unit/test_hl_fills_repo.py::test_clear_all_hl_fills`

## scripts/run_hl.py  [2026-05-19 — Cleanup-03]
CLI `--pipeline-only` → runs HLDataPipelineAgent only (no monolith, TA, risk, or executor); mutually exclusive with `--use-pipeline` / `--use-ta-agent` / `--fully-decomposed` (argparse error). Keeps `hl:features` fresh between sessions without an active executor.

## scripts/ operator tooling  [2026-05-19 — Cleanup-03]
scripts/hl-stack {show|set <mode>}  # persists HL stack mode to .hl/stack_mode; modes: decomposed|unified|monolith|legacy. Resolution: POLYSCALPER_HL_STACK env → .hl/stack_mode → default decomposed.
scripts/include/polyscalper_hl_stack.inc.sh  # sourced by start.sh / start_hl.sh; exposes polyscalper_hl_stack_mode_resolve / polyscalper_hl_stack_run_extra_args (decomposed/unified → --fully-decomposed; monolith/legacy → no extra flag).
scripts/reset_hl_trading_halt.py  # HLKillSwitch.deactivate() + HLCircuitBreaker.reset(); run automatically by `scripts/start.sh --stop` so next start does not see a latched halt.
scripts/clean_hl_paper_state.py [--yes] [--redis-only|--sqlite-only] [--db-path PATH]  # wipes hl:trade_log:*, hl:executor:positions/realized_pnl, hl:monitoring:metrics, hl:circuit_breaker:state, and SQLite hl_fills; dry-run default (mutates only with --yes).

## frontend/api/client.ts  [2026-05-19 — Cleanup-05]
apiGet<T>(endpoint: string, schema?: ZodType<T>) → Promise<T>  # validates payload with safeParse; throws "API response shape mismatch at {endpoint}: {zod error}" on schema mismatch, "API error: {status} - …" on non-OK responses
apiPost<T>(endpoint: string, body?: unknown, schema?: ZodType<T>) → Promise<T>  # JSON body + Content-Type: application/json header; same parse/error semantics as apiGet
withQuery(path: string, params: Record<string, string | number | boolean | null | undefined>) → string  # ad-hoc query-string builder; omits null/undefined; URL-encodes values
API.*  # every method that has a matching schema now passes it through apiGet/apiPost — returns the z.infer'd type directly (callers drop redundant `as TypeXxx` casts)

## frontend/schemas/  [2026-05-19 — Cleanup-05]
13 Zod schema modules own the canonical shape of every dashboard API response; each exports both the schema constant(s) and a `z.infer`-derived type:
  agent-observability.ts  → riskEventsResponseSchema, weightHistoryResponseSchema, executorMetricsSchema
  bot.ts                  → botStatusResponseSchema
  docker.ts               → dockerStatusResponseSchema
  health.ts               → healthSchema
  hl-latency.ts           → hlLatencySummaryResponseSchema
  latency.ts              → latencySummaryResponseSchema, latencyEventsResponseSchema
  market-data.ts          → marketDataResponseSchema
  metrics.ts              → metricsSchema
  polymarket.ts           → polymarketMarketsResponseSchema
  signal.ts               → currentSignalResponseSchema, narrativeSignalDataSchema
  system-logs.ts          → systemLogsResponseSchema
  trade-events.ts         → tradeEventsResponseSchema
  trade.ts                → tradeSchema, tradeLogDataSchema, tradeLogDiagnosticsSchema, tradeContextSchema, marketSummarySchema, setupSummarySchema, exitReasonsResponseSchema
`frontend/types/index.ts` is gutted to re-exports of the inferred types — no more hand-rolled duplicates.
Regression test: `frontend/api/client.test.ts` (vitest + mocked fetch) — parse success, schema mismatch, non-OK response, POST body+headers.

## domain/clock.py  [2026-05-19 — Followup-07]
`SystemClock.skew_ok(threshold_ms: int = 500) → bool` now performs a symmetric clear of `system:data_stale`:
- On `False` (skew exceeds threshold): writes `"1"` and latches `_skew_set_stale = True` on the instance.
- On `True` after `_skew_set_stale` was latched: writes `"0"` and clears the latch.
- On `True` from a cold start (latch not set): leaves the key untouched — does not stomp Polymarket `PipelineAgent`'s authoritative writes.
Constructor signature unchanged (`redis_ops=None`). New instance field: `_skew_set_stale: bool` (False at init).
Regression tests: `tests/unit/test_hl_clock.py::test_fix_trading_halted_data_stale_skew_recovery_clears_redis`, `::test_fix_trading_halted_data_stale_skew_does_not_clear_foreign_stale`

## src/agents/executor_agent.py  [2026-05-20 — Audit #3 cross-track fix]
`ExecutorAgent.__init__(config, redis_client, clob_adapter=None, storage_db=None)` — the `hl_executor: HLExecutorAgent | None = None` parameter has been removed. The agent no longer imports `agents.hl_executor_agent` and no longer co-drives the HL executor; HL execution runs in its own process via `scripts/run_hl.py` (`--fully-decomposed`). `VenueExecutionRouter` remains the venue-neutral dispatch point and continues to register the `polymarket` adapter only — no HL `ExecutionAdapter` is registered.

## src/domain/events.py  [2026-05-20 — Audit #5 Pydantic migration]
All seven canonical HL event types are now Pydantic v2 `BaseModel` subclasses (frozen) instead of `@dataclass`. External field names, types, defaults, and module-level exports are unchanged — `from domain import Trade, L2Book, Candle, Funding, OI, Fill, OrderAck` still works.
- `Trade(BaseModel)` — `exchange_ts, market, side, price, qty, trade_id`
- `L2Book(BaseModel)` — `exchange_ts, market, bids, asks` (lists of `[price, size]`)
- `Candle(BaseModel)` — `exchange_ts, market, timeframe, open, high, low, close, volume, trades` (`trades: int` count, not a list)
- `Funding(BaseModel)` — `exchange_ts, market, funding_rate, premium`
- `OI(BaseModel)` — `exchange_ts, market, open_interest, funding_rate=None, mark_px=None, oracle_px=None`
- `Fill(BaseModel)` — `exchange_ts, market, side, price, qty, fee, order_id, trade_id`
- `OrderAck(BaseModel)` — `exchange_ts, market, order_id, side, price, qty, status, error=None`
**Serialization API change (callers updated):** the hand-rolled `to_dict()` / `from_dict(d)` methods are gone. Use the Pydantic methods instead:
- `obj.model_dump(mode="json")` — JSON-friendly dict (enum values as strings; replaces `to_dict()`).
- `Type.model_validate(d)` — reconstruct from dict (accepts both enum members and value strings; replaces `from_dict(d)`).
- `obj.model_dump_json()` / `Type.model_validate_json(s)` — direct JSON round-trip.
- `frozen=True` on every event — `event.field = x` now raises `ValidationError` (the existing call graph already treated them as immutable; this enforces it).
- Equality is structural: `Type.model_validate(obj.model_dump(mode="json")) == obj` for all seven types.
Production call-site replacements: `src/venues/hyperliquid/stream_writer.py:49`, `src/backtest/simulator.py:221`, `src/agents/hl_data_pipeline.py:114` use `model_dump(mode="json")`; `src/backtest/replay.py:80` uses `model_validate`.

## tests/unit/_helpers/  [2026-05-21 — Audit #11 test fixture dedup]
Shared test-only factories. Pytest's default `python_files = test_*.py` collector skips the package (leading underscore in directory name). Not for production import.

`tests.unit._helpers.hl_factories`
- `make_candle(symbol: str, ts_ms: int, close: float = 100.0, *, open_: float | None = None, high: float | None = None, low: float | None = None, volume: float = 100.0, trades: int = 10, timeframe: Timeframe = Timeframe.M1) → Candle` — OHL default to close-relative (`open=close`, `high=close+1.0`, `low=close-1.0`) when omitted.
- `make_l2book(symbol: str, ts_ms: int | None = None, *, bids: list[list[float]], asks: list[list[float]]) → L2Book` — `ts_ms` defaults to current wall-clock when omitted.
- `make_oi(symbol: str, ts_ms: int, *, funding_rate: float, mark_px: float, oracle_px: float, open_interest: float = 1_000.0) → OI`

`tests.unit._helpers.trade_log_factories`
- `make_trade_log(*, outcome: TradeOutcome = TradeOutcome.WIN, ts: float = 1_700_000_000.0, **overrides) → TradeLog` — `pnl_pct` auto-derived from outcome unless overridden (WIN=+0.01, LOSS=−0.01, ABSTAIN=0.0); accepts any `TradeLog` field as a keyword override.
- `make_trade_logs(n_wins: int, n_losses: int, *, base_ts: float = 1_700_000_000.0) → list[TradeLog]` — evenly interleaved wins/losses so hold-out validation splits get representative class balance.

Redis-ops setup boilerplate (`_make_redis_ops`, `make_redis_ops`, `_make_ops`, `_make_redis_and_ops`) previously duplicated across 14 test files has been removed — all tests now consume the existing `redis_ops` / `redis_client` / `fake_redis_server` fixtures from `tests/conftest.py`.

## src/dashboard_api/deps.py  [2026-05-22 — Audit #9 HL routes DI]
Three new FastAPI dependency providers + `_load_hl_config_safe` migrated here (was in `routes/hyperliquid.py`). `get_redis_client` / `get_redis_ops` unchanged.
- `get_hl_symbol_source() → list[str]` — uppercased HL symbols from `config/hyperliquid.yaml`; falls back to `["BTC", "ETH"]` when config missing.
- `get_hl_remote_info() → HLRemoteInfo` — constructs the REST client with the loaded HL config (or `None` → no-op client).
- `get_clock_ms() → int` — wall-clock ms; override via `app.dependency_overrides[get_clock_ms]` to freeze time in tests.

## src/dashboard_api/hl_remote_info.py  [2026-05-22 — Audit #9 HL routes DI]
`class HLRemoteInfo(config: HLConfig | None)` — REST client for the Hyperliquid Info API (`l2Book` / `allMids` / `candleSnapshot`). All three methods return empty/None when `config is None`.
- `fetch_order_book(symbol: str) → dict[str, Any] | None` — bids/asks normalized to `{price, size, total}`, with `spread`, `spreadBps`, `lastUpdated`.
- `fetch_mid(symbol: str) → float | None` — coin mid from `allMids`.
- `fetch_candles(symbol: str, timeframe: str, limit: int) → list[dict[str, Any]]` — OHLCV; `timeframe` must be one of `1m | 5m | 15m | 1h`.

## src/dashboard_api/routes/hyperliquid.py  [2026-05-22 — Audit #9 HL routes DI]
All 11 route handlers now declare `ops` / `symbols` / `remote` / `now_ms` via `Depends(...)` (subset per route), matching the pattern already used by `routes/lifecycle.py`, `routes/risk.py`, `routes/executor_metrics.py`, `routes/strategist.py`. Public response shapes unchanged.
- `GET /api/hl/bootstrap` / `account` / `event-log` — full quartet (`ops`, `symbols`, `remote`, `now_ms`).
- `GET /api/hl/market/{symbol}/candles` — same quartet; `lastUpdated` now reads `now_ms` (was `int(time.time() * 1000)` inline).
- `GET /api/hl/status` — `ops`, `symbols`, `now_ms` (no remote needed).
- `GET /api/hl/meta` / `open-orders` — `symbols` only.
- `POST /api/hl/orders` — full quartet; order `createdAt` / `updatedAt` use injected `now_ms`.
- `POST /api/hl/orders/{order_id}/cancel` — `now_ms` only.
- `GET /api/hl/fills` / `fills/summary` — `ops` only.
- `GET /api/hl/stream` (SSE) — `ops`, `symbols`, `remote` injected once at request time; generator computes `now_ms` per tick.
**Removed (private shims and helpers folded into the dependency providers / `HLRemoteInfo`):**
- `_get_redis_ops()`, `_load_symbols()`, `_fetch_remote_order_book()`, `_fetch_remote_mid()`, `_fetch_remote_candles()`, `_load_hl_config_safe()`, `_hl_config_paths()`, `_HL_INFO_HEADERS`, `_TIMEFRAME_TO_MS`, `_DEFAULT_SYMBOLS`.
**Helper-signature changes (callers all in-module):**
- `_ensure_symbol(symbol: str | None, symbols: list[str]) → str` (was `(symbol)`).
- `_build_snapshot(symbol, ops, symbols, remote, now_ms)` (was `(symbol)`).
- `_load_candles(symbol, timeframe, limit, ops, remote)` — `ops` now required (was `ops=None`), `remote` added.
- `_load_order_book(ops, symbol, remote)` — `remote` added.
- `_latest_signal(ops, symbol, feature_snapshot, now_ms)` — `now_ms` added.
- `_is_halted(ops, feature_snapshot, now_ms)` — `now_ms` added.
- `_system_status(ops, feature_snapshot, now_ms)` — `now_ms` added.
Tests inject fakes via `app.dependency_overrides`; `tests/unit/test_hl_dashboard_api.py` contains zero `@patch` / `mock.patch` calls.

## src/dashboard_api/services/hl/_safe.py  [2026-05-22 — Audit #1 HL routes decompose PR1]
Shared type-coercion helpers consumed by both `routes/hyperliquid.py` and `hl_remote_info.py` (DRY consolidation — both previously held their own copies).
- `safe_float(value: Any) → float | None` — returns `None` for `None`, `""`, or non-numeric input; otherwise `float(value)`.
- `safe_int(value: Any) → int | None` — `None` for `None`/`""`/non-numeric; otherwise `int(float(value))` (truncates).
- `safe_json(raw: str | None) → dict[str, Any]` — returns `{}` for `None`, empty string, invalid JSON, or any non-dict top-level JSON value.

## src/dashboard_api/models/hl_request_models.py  [2026-05-22 — Audit #1 HL routes decompose PR1]
HL dashboard request bodies. camelCase field names match the existing wire shape 1:1 — no alias config required.
- `class HLOrderRequest(BaseModel)` — `symbol: str`, `side: Literal["buy","sell"]`, `orderType: Literal["market","limit"]`, `size: float (>0)`, `leverage: float (>0, default 1.0)`, `mode: Literal["paper","live"] (default "paper")`, `limitPrice: float | None (>0)`. Moved verbatim from `routes/hyperliquid.py`.

## src/dashboard_api/models/hl_market_models.py  [2026-05-22 — Audit #1 HL routes decompose PR1]
Market-data response models — candles, order book, top bar, market snapshot. camelCase fields.
- `class HLCandle(BaseModel)` — `time: int`, `open: float`, `high: float`, `low: float`, `close: float`, `volume: float`.
- `class HLCandleResponse(BaseModel)` — `symbol: str`, `timeframe: str`, `candles: list[HLCandle]`, `count: int`, `lastUpdated: int`.
- `class HLOrderBookLevel(BaseModel)` — `price: float`, `size: float`, `total: float`.
- `class HLOrderBook(BaseModel)` — `bids: list[HLOrderBookLevel]`, `asks: list[HLOrderBookLevel]`, `spread: float | None`, `spreadBps: float | None`, `lastUpdated: int | None`.
- `class HLRecentTrade(BaseModel)` — `id: str`, `price: float`, `size: float`, `side: str`, `timestamp: int`.
- `class HLTopBarState(BaseModel)` — `symbol`, `price`, `oraclePrice`, `change24hPct`, `change24hUsd`, `high24h`, `low24h`, `volume24h`, `openInterest`, `fundingRate` (all nullable floats except `symbol`), `mode: Literal["paper","live"]`, `automationStatus: str`.
- `class HLMarketSnapshot(BaseModel)` — `symbol: str`, `lastPrice`, `spreadBps`, `l2Imbalance`, `vwap1m`, `ema20`, `ema50`, `updatedTs` (all nullable).

## src/dashboard_api/models/hl_account_models.py  [2026-05-22 — Audit #1 HL routes decompose PR1]
Account/position/order/fills response models. camelCase for terminal-facing fields; snake_case for SQLite-backed `HLFillRow` to mirror existing wire/DB shape. `HLAccountResponse` references `HLSystemStatus` from `hl_terminal_models` via late-import + `model_rebuild()` (cycle-safe in either load order).
- `class HLPositionState(BaseModel)` — `symbol`, `side`, `size`, `entryPrice`, `markPrice`, `unrealizedPnlUsd`, `unrealizedPnlPct`, `marginUsedUsd`, `leverage`, `lastUpdated`, `source`.
- `class HLOpenOrder(BaseModel)` — `orderId`, `symbol`, `side: Literal["buy","sell"]`, `orderType: Literal["market","limit"]`, `size`, `leverage`, `mode: Literal["paper","live"]`, `limitPrice: float | None`, `status`, `createdAt`, `updatedAt`, `executedPrice: float | None`, `source`.
- `class HLOpenOrdersResponse(BaseModel)` — `orders: list[HLOpenOrder]`, `count: int`.
- `class HLAccountState(BaseModel)` — `symbol`, `paperMode`, `liveModeEnabled`, `equityUsd`, `availableUsd`, `marginUsedUsd`, `unrealizedPnlUsd`, `realizedPnlUsd`, `openPositionCount`, `killSwitchActive`, `automationStatus`.
- `class HLAccountResponse(BaseModel)` — `account: HLAccountState`, `position: HLPositionState | None`, `systemStatus: HLSystemStatus`.
- `class HLFillRow(BaseModel)` — `id: int | None`, `trade_id`, `ts`, `symbol`, `side`, `size`, `fill_px`, `slippage_bps`, `setup_id`, `confidence`, `exchange_ts`, `capital_usd`, `pnl_usd: float | None`, `created_at`, `pre_trade_context: str | None`, `pre_trade_score: float | None`, `pre_trade_blocked: int`, `pre_trade_block_reason: str | None`.
- `class HLFillsResponse(RootModel[list[HLFillRow]])` — serializes as a bare JSON array (matches existing `list[dict]` return from `GET /api/hl/fills`).
- `class HLFillsSummaryBySymbol(BaseModel)` — `symbol`, `fills: int`, `avg_slip: float | None`, `pnl: float | None`.
- `class HLFillsSummaryBySetup(BaseModel)` — `setup_id`, `fills: int`, `avg_slip: float | None`, `pnl: float | None`.
- `class HLFillsSummary(BaseModel)` — `total_fills: int`, `avg_slippage_bps: float | None`, `total_pnl_usd: float | None`, `by_symbol: list[HLFillsSummaryBySymbol]`, `by_setup: list[HLFillsSummaryBySetup]`.

## src/dashboard_api/models/hl_terminal_models.py  [2026-05-22 — Audit #1 HL routes decompose PR1]
Terminal-domain response models — system status, signals, events, snapshot, hints. `HLSnapshotResponse` references models from `hl_market_models` + `hl_account_models` via forward refs + late-import + `model_rebuild()` (cycle-safe).
- `class HLCircuitBreaker(BaseModel)` — `active: bool`, `reason: str | None`, `consecutiveRejects: int`.
- `class HLSystemMetrics(BaseModel)` — `signalsTotal: int`, `fillsTotal: int`, `rejectsTotal: int`, `feedLatencyMs: int | None`.
- `class HLSystemStatus(BaseModel)` — `automationStatus`, `paperMode`, `liveModeEnabled`, `stale`, `hlFeedStale`, `polyDataStale`, `halted`, `warning: str | None`, `killSwitchActive`, `circuitBreaker: HLCircuitBreaker`, `metrics: HLSystemMetrics`.
- `HLStatusResponse = HLSystemStatus` — alias for the `GET /api/hl/status` response model (same shape).
- `class HLSignalMetrics(BaseModel)` — `spreadBps: float | None`, `l2Imbalance: float | None`, `riskUtilizationPct: float | None`, `executionQueue: int`.
- `class HLSignalSummary(BaseModel)` — `setupId: str | None`, `side: str | None`, `confidence: float | None`, `signalAgeSec: float | None`, `feedLatencyMs: int | None`, `riskState: str`, `executionStatus: str`, `regime: str`, `metrics: HLSignalMetrics`.
- `class HLEventLogEntry(BaseModel)` — `id: str`, `timestamp: int`, `kind: Literal["signal","fill","order","system"]`, `level: Literal["info","success","warn","error"]`, `title: str`, `detail: str | None`, `status: str | None`.
- `class HLEventLogResponse(BaseModel)` — `events: list[HLEventLogEntry]`, `count: int`.
- `class HLChartMarker(BaseModel)` — `id: str`, `time: int`, `label: str`, `text: str`, `color: str`.
- `class HLMetaResponse(BaseModel)` — `symbols: list[str]`, `timeframes: list[str]`, `paperMode: bool`, `liveModeEnabled: bool`.
- `class HLTerminalHintFillsOnOtherSymbols(BaseModel)` — `kind: Literal["fills_on_other_symbols"]`, `symbols: list[str]`, `counts: dict[str, int]`, `message: str`.
- `class HLTerminalHintStaleFeatures(BaseModel)` — `kind: Literal["stale_features"]`, `feedLatencyMs: int`, `message: str`.
- `class HLTerminalHintStaleSignal(BaseModel)` — `kind: Literal["stale_signal"]`, `signalAgeSec: float`, `message: str`.
- `HLTerminalHint = Annotated[Union[...three variants...], Field(discriminator="kind")]` — discriminated union; consumers parse via `TypeAdapter(HLTerminalHint)`.
- `class HLSnapshotResponse(BaseModel)` — top-level bootstrap/stream payload: `symbol`, `symbols`, `timeframes`, `topBar: HLTopBarState`, `market: HLMarketSnapshot`, `orderBook: HLOrderBook`, `recentTrades: list[HLRecentTrade]`, `signals: HLSignalSummary`, `account: HLAccountState`, `position: HLPositionState | None`, `openOrders: list[HLOpenOrder]`, `eventLog: list[HLEventLogEntry]`, `chartMarkers: list[HLChartMarker]`, `systemStatus: HLSystemStatus`, `terminalHints: list[HLTerminalHint]`.

## src/dashboard_api/routes/hyperliquid.py  [2026-05-22 — Audit #1 HL routes decompose PR1]
Every route decorator now declares `response_model=` against a Pydantic model from the four new model modules; every handler wraps its dict return in `Model.model_validate(...)` at the boundary (helpers like `_build_snapshot` stay untouched — PR2 extracts them). Local `HLOrderRequest` + `_safe_float` / `_safe_int` / `_safe_json` deleted; imported from `models/hl_request_models` and `services/hl/_safe`.
- `GET /api/hl/bootstrap → HLSnapshotResponse`
- `GET /api/hl/market/{symbol}/candles → HLCandleResponse`
- `GET /api/hl/account → HLAccountResponse`
- `GET /api/hl/open-orders → HLOpenOrdersResponse`
- `GET /api/hl/event-log → HLEventLogResponse`
- `POST /api/hl/orders → HLOpenOrder`
- `POST /api/hl/orders/{order_id}/cancel → HLOpenOrder`
- `GET /api/hl/status → HLStatusResponse` (= `HLSystemStatus`)
- `GET /api/hl/meta → HLMetaResponse`
- `GET /api/hl/fills → HLFillsResponse` (RootModel — bare JSON array)
- `GET /api/hl/fills/summary → HLFillsSummary`
- `GET /api/hl/stream → StreamingResponse` (SSE; each tick yields `HLSnapshotResponse.model_validate(snapshot).model_dump_json()` — replaces prior `json.dumps(...)`).

## src/dashboard_api/hl_remote_info.py  [2026-05-22 — Audit #1 HL routes decompose PR1]
Local `_safe_float` / `_safe_int` removed — now imports `safe_float`, `safe_int` from `dashboard_api.services.hl._safe`. Public surface (`HLRemoteInfo.fetch_order_book` / `fetch_mid` / `fetch_candles`) unchanged.

## frontend/schemas/hyperliquid.ts  [2026-05-22 — Audit #2 HL Zod schemas]
Zod schemas for the HL frontend API surface (boundary validation). Every schema co-exports a derived TypeScript type via `z.infer`. Mirrors the existing `trade.ts` / `latency.ts` / `agent-observability.ts` pattern. Consumers import types from `../schemas/hyperliquid` (replaces the deleted `../types/hyperliquid`). Discriminated-union schemas + their three variants live in the co-located `frontend/schemas/hyperliquid-hints.ts` and re-export through this module, so the public import surface stays one file.
- `hlTimeframeSchema` → `HLTimeframe` (`z.union([z.literal('1m'), ..., z.literal('1h')])`).
- `hlCandleSchema` → `HLCandle` — `time`, `open`, `high`, `low`, `close`, `volume` (all `number`).
- `hlTopBarStateSchema` → `HLTopBarState` — nullable price/oracle/24h-stats; `mode: 'paper'|'live'`; `automationStatus: 'active'|'halted'`.
- `hlMarketSnapshotSchema` → `HLMarketSnapshot` — nullable spread / l2-imbalance / vwap / ema / updatedTs.
- `hlOrderBookLevelSchema` → `HLOrderBookLevel`; `hlOrderBookSchema` → `HLOrderBook` (nullable spread/spreadBps/lastUpdated).
- `hlRecentTradeSchema` → `HLRecentTrade` — `side: z.string()` (wire shape preserved; not narrowed to a literal union).
- `hlSignalMetricsSchema` → `HLSignalMetrics`; `hlSignalSummarySchema` → `HLSignalSummary`.
- `hlPositionStateSchema` → `HLPositionState` — `side: 'long'|'short'`.
- `hlOpenOrderSchema` → `HLOpenOrder` — `side: 'buy'|'sell'`; `orderType: 'market'|'limit'`; `mode: 'paper'|'live'`; `status: 'open'|'pending'|'filled'|'cancelled'|'rejected'`; nullable `limitPrice` / `executedPrice`.
- `hlEventLogEntrySchema` → `HLEventLogEntry` — `kind: 'signal'|'fill'|'order'|'system'`; `level: 'info'|'warn'|'error'|'success'`; nullable `status`.
- `hlCircuitBreakerSchema` → `HLCircuitBreaker`; `hlSystemMetricsSchema` → `HLSystemMetrics`.
- `hlSystemStatusSchema` → `HLSystemStatus` — optional `polyDataStale` / `hlFeedStale` (truly absent, not nullable); nullable `warning`.
- `hlChartMarkerSchema` → `HLChartMarker`; `hlAccountStateSchema` → `HLAccountState`.
- `hlSnapshotResponseSchema` → `HLSnapshotResponse` — top-level bootstrap + SSE-tick payload. Optional `terminalHints`. Nullable `position`.
- `hlBootstrapResponseSchema = hlSnapshotResponseSchema` — alias (same wire shape).
- `hlCandleResponseSchema` → `HLCandleResponse`; `hlAccountResponseSchema` → `HLAccountResponse`; `hlOpenOrdersResponseSchema` → `HLOpenOrdersResponse`; `hlEventLogResponseSchema` → `HLEventLogResponse`.
- `hlOrderRequestSchema` → `HLOrderRequest` — outbound payload for `POST /hl/orders`; `limitPrice` is `z.number().optional()` (request side; the response field of the same name is nullable).

## frontend/schemas/hyperliquid-hints.ts  [2026-05-22 — Audit #2 HL Zod schemas]
Discriminated union for in-app terminal hints (split from `hyperliquid.ts` to keep the main file under the brief's LOC budget; re-exported from `hyperliquid.ts`).
- `hlTerminalHintFillsSchema` → `HLTerminalHintFills` — `kind: 'fills_on_other_symbols'`, `symbols: string[]`, `counts: Record<string, number>`, `message`.
- `hlTerminalHintStaleSignalSchema` → `HLTerminalHintStaleSignal` — `kind: 'stale_signal'`, `signalAgeSec`, `message`.
- `hlTerminalHintStaleFeaturesSchema` → `HLTerminalHintStaleFeatures` — `kind: 'stale_features'`, `feedLatencyMs`, `message`.
- `hlTerminalHintSchema` → `HLTerminalHint` — `z.discriminatedUnion('kind', [fills, staleSignal, staleFeatures])`. Wrong-`kind` payloads rejected.

## frontend/api/hyperliquid.ts  [2026-05-22 — Audit #2 HL Zod schemas]
Rewritten (70 → 53 LOC). Local `request<T>` helper deleted; all eight endpoints now route through `apiGet` / `apiPost` from `frontend/api/client.ts` with the appropriate response schema. No raw `as` casts on JSON. `createHLStream` wraps `hlSnapshotResponseSchema.parse(JSON.parse(...))` in try/catch — schema mismatch logs `console.error` and the listener returns without invoking `onSnapshot` or closing `EventSource`. Public exports unchanged from caller perspective.
- `getHLBootstrap(symbol: string) → Promise<HLBootstrapResponse>` (validates against `hlBootstrapResponseSchema`)
- `getHLCandles(symbol: string, timeframe: HLTimeframe) → Promise<HLCandleResponse>`
- `getHLAccount(symbol: string) → Promise<HLAccountResponse>`
- `getHLOpenOrders(symbol: string) → Promise<HLOpenOrdersResponse>`
- `getHLEventLog(symbol: string) → Promise<HLEventLogResponse>`
- `createHLOrder(payload: HLOrderRequest) → Promise<HLOpenOrder>` (response shape; request body is `HLOrderRequest`)
- `cancelHLOrder(orderId: string) → Promise<HLOpenOrder>`
- `createHLStream(symbol, onSnapshot) → EventSource` (SSE; validates per tick, swallows + logs schema-mismatch ticks)

## src/executor/ev_rejector.py  [2026-05-25 — Audit #4 executor decomposition]
EV-after-costs gate extracted from `ExecutorAgent._process_market`. Wraps `executor.consumption_rule.passes_consumption_rule` with a structured rejection payload so the caller writes one `executor:decisions` event without branching.
- `EV_REJECT_REASON = "ev_below_buffer"` (module constant — verbatim match for the existing decision-event `reason`).
- `check_ev_after_costs(ev_after_costs_bps: float, min_buffer_bps: float) → tuple[str, dict[str, float]] | None` — `None` on pass; on reject returns `(EV_REJECT_REASON, {"ev_after_costs_bps": ..., "min_edge_buffer_bps": ...})`. The extra-payload field names match what the dashboard already reads from `executor:decisions` — do not rename.

## src/executor/slippage_gate.py  [2026-05-25 — Audit #4 executor decomposition]
Slippage gate extracted from `ExecutorAgent._process_market`. Wraps `executor.slippage_check.slippage_reject` with the same `(reason, extra)` shape as `ev_rejector` so both gates compose into one decision-event call site.
- `SLIPPAGE_REJECT_REASON = "slippage_reject"` (module constant — verbatim match for the existing decision-event `reason`).
- `check_slippage(slippage_pct: float, max_slippage_pct: float) → tuple[str, dict[str, float]] | None` — `None` on pass; on reject returns `(SLIPPAGE_REJECT_REASON, {"estimated_slippage_pct": ..., "max_slippage_pct": ...})`. Dashboard reads the extra fields verbatim.

## src/executor/size_resolver.py  [2026-05-25 — Audit #4 executor decomposition]
Position-size resolver extracted from `ExecutorAgent._process_market`. Computes `max_size_pct × paper_capital_usd`, applies the PR-R paper-mode min-ticket floor when configured, and surfaces a `size_zero` rejection with the same structured shape as the EV / slippage gates.
- `SIZE_ZERO_REASON = "size_zero"` (module constant).
- `@dataclass(frozen=True) SizeResolution(size_usd: float, rejection: tuple[str, dict[str, float]] | None, floor_applied: bool)` — `floor_applied=True` only when the PR-R floor produced the size so the caller can emit `event=min_ticket_floor_applied`.
- `resolve_size(*, max_size_pct: float, paper_capital_usd: float, paper_mode: bool, risk_status: str, floor_usd: float) → SizeResolution` — keyword-only. Floor applies iff `paper_mode and risk_status == "approved" and floor_usd > 0`. Rejection payload is `{"max_size_pct": max_size_pct}`.

## src/executor/paper_settlement.py  [2026-05-25 — Audit #4 executor decomposition]
Per-cycle paper settlement orchestration extracted from `ExecutorAgent._settle_open_positions`. Each concern (mid lookup, settle decision, trade-log build, Redis write, SQLite write, `trade:pending` delete, calibration bucket increment, `hypothesis_outcomes` insert) is a named step on the class.
- `MidReader = Callable[[str], Optional[float]]`, `SlugReader = Callable[[str], Optional[str]]` — collaborators injected as functions (allows `executor_agent._read_market_mid` / `_read_market_slug` to remain agent-private).
- `PaperSettlementService(*, redis_ops: RedisOperations, position_tracker: PaperPositionTracker, market_mid_reader: MidReader, market_slug_reader: SlugReader, ta_calibration_enabled: bool, ta_calibration_window: int, storage_db=None)` — keyword-only constructor.
  - `.settle_cycle(now_ts: float, active_market_ids: list[str]) → int` — public entry point. Iterates markets, returns settled count (replaces `self._settled_this_cycle += 1` accumulation).
- Redis read/write contract unchanged: reads `paper:position:{market_id}` via `PaperPositionTracker`, deletes `trade_pending(market_id)` on settle, increments `ta_calibration(market_id)` buckets, writes `trade:log:{trade_id}` hash + SQLite `trades` row + `hypothesis_outcomes` row (when `storage_db` provided). Stale-odds warning preserved (`current_mid == entry_odds`).

## src/agents/executor_agent.py  [2026-05-25 — Audit #4 executor decomposition]
Public surface unchanged. `_process_market` / `_settle_open_positions` / `run_cycle` now thin orchestrators that delegate to the four extractions above. New module-private helpers (`_check_consumption`, `_check_slippage`, `_resolve_position_size`, `_passes_order_validation`, `_collect_market_context`, `_is_signal_actionable`, etc.) keep each function to ≤1 nesting level and a single abstraction level. Latency stage names (`signal_fusion`, `order_validation`, `execution`), settlement-latency writes, decision-event reason strings, and `_metrics` counters bit-identical to pre-refactor — verified by the unchanged `tests/integration/test_executor_agent.py` suite.
- `self._settlement_service: PaperSettlementService | None` — constructed in `_initialize`, used by `_settle_open_positions`.

## src/monitoring/latency.py  [Fix/2026-05-25 — dashboard schema drift]
`compute_percentiles(values)` now emits a `min` key alongside `p50/p95/p99/max/count`. The frontend `latencySummaryResponseSchema` and `criticalPathStatsSchema` require `min`; previous omission caused a Zod parse error on `/latency` (Polymarket tab → "API response shape mismatch" wall of text). Empty input returns `min=0.0`. HL `compute_percentiles` callers are unaffected — the HL Zod schema (`hlLatencyStageSchema`) does not require `min`.
- `compute_percentiles(values: list[float]) → dict` — keys `{p50, p95, p99, min, max, count}`. Empty list → all `0.0` (count=0).

## src/monitoring/health.py  [Fix/2026-05-25 — staleness halt gate]
`HealthChecker` gains a side-effecting sibling to `check()` that enforces CLAUDE.md's "data staleness >30s → halt" rule. `check()` remains a pure observation (dashboard reads); `check_and_halt_if_stale()` activates the kill switch when `system:data_stale == "1"` or `last_event_age_sec > max_event_age_sec`. Kill-switch activation failures are logged at WARNING and do not propagate — keeps the health loop alive even when Redis is degraded.
- `HealthChecker.check_and_halt_if_stale(max_event_age_sec: float = 30.0) → dict` — returns the same dict shape as `check()`; activates `self._ks` with reason `"data_stale"` when stale.

## src/dashboard_api/models/trade_log_models.py  [Fix/2026-05-25 — exit-reasons wrapper]
- `ExitReasonsResponse(exit_reasons: list[ExitReasonRow])` — new Pydantic model wrapping the existing `ExitReasonRow` list. Matches the frontend `exitReasonsResponseSchema` (`z.object({ exit_reasons: z.array(exitReasonRowSchema) })`) so the AgentObservabilityView `ExitReasonPieChart` can parse the payload through `apiGet`.

## src/dashboard_api/routes/trade_log.py  [Fix/2026-05-25 — exit-reasons wrapper]
- `GET /trade-log/exit-reasons` — `response_model` and return type changed from `list[ExitReasonRow]` to `ExitReasonsResponse`. Wire shape is now `{"exit_reasons": [...]}` (was a bare JSON array). Empty DB returns `{"exit_reasons": []}`. Other `/trade-log/*` aggregation routes (`/markets`, `/setups`) keep their bare-array shape because their frontend schemas are `z.array(...)` directly — only exit-reasons had the wrapping schema.

## src/agents/hl_agent.py  [Fix/2026-05-25 — staleness halt gate]
`_health_loop` now calls `self._health.check_and_halt_if_stale()` (instead of `check()`) when the agent owns a real `HLKillSwitch` (Modes A/B/C). Mode D (`_KillSwitchReader`, read-only) still calls `check()` — it does not own the kill switch and cannot activate it. Detection latency is bounded by `HEALTH_LOG_INTERVAL_SEC` (currently 60s); tightening that constant is tracked separately.

## frontend/lib/pnlTone.ts  [2026-05-25 — Audit #7 frontend primitives migration]
Single source of P&L → tone-literal mapping. Replaces ad-hoc `value >= 0 ? '#10b981' : '#ef4444'` ternaries scattered across CommandCenter / PolymarketView / TradeDetailModal. Tone literal feeds `StatTile` `tone` prop and `Badge` `variant` prop unchanged.
- `type PnlTone = 'neutral' | 'success' | 'danger'`
- `pnlTone(value: number | null | undefined) → PnlTone` — `'neutral'` for nullish or `NaN`; `'success'` for `value >= 0`; `'danger'` for `value < 0`.

## frontend/lib/signedFormatters.ts  [2026-05-25 — Audit #7 frontend primitives migration]
Shared signed-number formatters. Hoisted from the file-local `formatSignedUsd` / `formatSignedPct` previously private to `PositionCard.tsx`; behavior preserved (existing `PositionCard.test.tsx` passes unchanged).
- `formatSignedUsd(value: number) → string` — `"+$108.03"` / `"-$12.00"` / `"+$0.00"`; en-US thousand separators; 2 fixed decimals.
- `formatSignedPct(value: number, digits = 2) → string` — `"+0.38%"` / `"-1.20%"` / `"+2%"` (digits=0).

## frontend/lib/displayTimezone.ts  [addition — 2026-05-25 — Audit #7 frontend primitives migration]
- `formatDisplayTimeFromSec(timestampSec: number | null | undefined) → string` — siblings to `formatDisplayTimeFromMs`. Multiplies by 1000 then delegates; eliminates the inline `* 1000` footgun previously duplicated across CommandCenter / PolymarketView / TradeDetailModal. Nullish / NaN → `"—"`.

## frontend/components/hyperliquid/formatters.ts  [addition — 2026-05-25 — Audit #7 frontend primitives migration]
- `formatTimeFromSec(timestampSec: number | null | undefined) → string` — view-level shortcut re-export of `formatDisplayTimeFromSec`, mirroring the existing `formatTime = formatDisplayTimeFromMs` re-export. Keeps imports symmetric in views that already pull from `formatters`.

## frontend/components/ui/section-label.tsx  [2026-05-25 — Audit #7 frontend primitives migration]
Tiny uppercase tracking-tight label primitive that mirrors `CardTitle`'s default styling but renders without the `<h2>` semantics. Used as the left-of-header text in `PanelHeader`, and directly in `TradeDetailModal` for the `<DetailSection>` titles. Replaces inlined `fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 1.5` blocks.
- `<SectionLabel as?: 'span'|'div'|'h2'|'h3'|'h4'|'p' className?: string {...rest}>` — defaults to `<span>`; merges `className` after the default `text-[11px] font-semibold uppercase tracking-[0.22em] text-[var(--color-text-faint)]`.

## frontend/components/ui/panel-header.tsx  [2026-05-25 — Audit #7 frontend primitives migration]
Header bar for any panel whose outer container is `<Card>` but whose content can't yet use `<CardHeader>` + `<CardTitle>` directly. Renders a `<SectionLabel>` on the left, optional subtitle next to it, and an optional right-slot for actions / pill tabs / timestamps. Standardizes the `flex items-center justify-between border-b px-4 py-3` bar duplicated 14× across CommandCenter / PolymarketView / LatencyView / ChartsView / TradeDetailModal.
- `<PanelHeader title: string right?: ReactNode subtitle?: string className?: string />`

## frontend/components/ui/pill-tabs.tsx  [2026-05-25 — Audit #7 frontend primitives migration]
Generic uppercase pill-style toggle group for tab selectors. Replaces hand-rolled `<button>` groups in CommandCenter (timeframe + trade-tab), ChartsView (asset + timeframe), PolymarketView (BTC/ETH/SOL/All filter), and LatencyView (Polymarket / HL Pipeline tabs). Active option styled via `aria-pressed="true"`; click on the active option is a no-op (does not re-fire `onChange`).
- `type PillTabOption<T extends string> = { value: T; label: string }`
- `<PillTabs<T extends string> value: T onChange: (next: T) ⇒ void options: ReadonlyArray<PillTabOption<T>> size?: 'sm' | 'default' className?: string />`

## frontend/components/PerformanceTab.tsx  [2026-05-25 — Audit #7 frontend primitives migration]
Generic sortable table that replaces the ~95%-identical `PerformanceByMarketTab` and `SetupPerformanceTab`. Owns the `useFetch` polling, sort state (default desc by `columns[1]?.key`; new-column click defaults desc, repeat click toggles), loading / error / empty states. Cell-level formatting and tone-coloring is column-driven via optional `format(row)` and `tone(row)` callbacks — keeps domain styling out of the generic.
- `type PerformanceColumn<Row> = { key: keyof Row; label: string; align: 'left' | 'right'; format?: (row: Row) ⇒ ReactNode; tone?: (row: Row) ⇒ PnlTone }`
- `<PerformanceTab<Row extends Record<string, unknown>> columns: ReadonlyArray<PerformanceColumn<Row>> fetcher: () ⇒ Promise<Row[]> rowKey: (row: Row) ⇒ string loadingLabel: string refreshIntervalMs?: number />` — `refreshIntervalMs` defaults to `30000`. Empty-state copy is `"No trades recorded yet."`; loading copy comes from `loadingLabel`. Fetcher must be referentially stable across renders (consumers pass a module-level `API.foo` reference).

## frontend/components/AppShell.tsx  [2026-05-25 — Audit #7 frontend primitives migration]
Single layout shell that replaces `HyperliquidLayout` + `DashboardShell` in App.tsx — the two prior shells differed only by an extra `height: calc(100vh - 62px)` on `<main>`. Wraps `<AppHeader>` (sticky top bar with brand mark, `<PrimaryNav>`, theme toggle, clock, bot-state pill), `<main>{children}</main>`, and `<GlobalOverlays>` (the error toast + confirm-start modal). `data-testid` on the root is `'dashboard-layout'` when `fixedHeight=true`, `'hyperliquid-layout'` otherwise (preserves App.test.tsx assertions unchanged).
- `type Theme = 'light' | 'dark'`
- `type NavItem = { to: string; label: string }`
- `<AppShell botState: BotState currentTime: string theme: Theme showConfirm: boolean error: string | null navItems: readonly NavItem[] onThemeToggle: () ⇒ void onConfirmStart: () ⇒ Promise<void> onDismissConfirm: () ⇒ void onDismissError: () ⇒ void fixedHeight?: boolean>{children}</AppShell>` — `fixedHeight` defaults to `false`. Power-button on/off, `dockerStatus`, and `paperMode` are NOT part of the shell — they belong to the routes that consume them (CommandCenter, PolymarketView).

## frontend/components/PerformanceByMarketTab.tsx  [2026-05-25 — Audit #7 frontend primitives migration]
Rewritten as a 36-line thin wrapper around `PerformanceTab`. The five columns are declared once at module scope (`MARKET_COLUMNS`); `win_rate` uses a manual format + `success/danger` tone based on `>= 0.5`; `total_pnl_usdc` / `avg_pnl_usdc` use `formatSignedPct(value * 100)` + `pnlTone(value)`. Fetcher is `API.tradeLogMarkets`; row key is `market_slug`. Exit-state copy ("Loading market data…", "No trades recorded yet.") preserved verbatim.

## frontend/components/SetupPerformanceTab.tsx  [2026-05-25 — Audit #7 frontend primitives migration]
Same shape as `PerformanceByMarketTab` — 36 lines, declares `SETUP_COLUMNS` at module scope, fetches `API.tradeLogSetups`, row key is `setup_id`, loading copy is "Loading setup data…".

## frontend/components/hyperliquid/PositionCard.tsx  [2026-05-25 — Audit #7 frontend primitives migration]
File-local `formatSignedUsd` / `formatSignedPct` removed (moved to `frontend/lib/signedFormatters.ts`); P&L tone now read through `pnlTone(value)` from `frontend/lib/pnlTone.ts`. No external API change — existing `PositionCard.test.tsx` (5 tests) passes unchanged.

## frontend/stores/hyperliquid.ts  [extension — 2026-05-28 — Audit #8 HL terminal view decomposition]
- `ConnectionState` is now `export`ed (previously file-local) so hooks and panel components can type their props against the same union the store owns.
- `SessionStore.symbols: string[]` + `SessionStore.setSymbols(symbols: string[]): void` — the available-symbols list now lives in the session store instead of being a piece of view-local `useState`. Default `[]`. Reset to `[]` in `resetHyperliquidStores()`.
- `applyHyperliquidSnapshot(snapshot)` now also writes `snapshot.symbols` into `useSessionStore` when present — preserves the prior view-local `setSymbols(snapshot.symbols)` behavior for both the bootstrap and the SSE-stream code paths via the single existing apply entry point.

## frontend/hooks/useHLBootstrap.ts  [2026-05-28 — Audit #8 HL terminal view decomposition]
- `useHLBootstrap(selectedSymbol: string) → { bootstrapping: boolean; refreshSnapshot: () => Promise<void> }`
  - On mount and on `selectedSymbol` change: writes `useSessionStore.setConnection('connecting')`, fetches `getHLBootstrap`, then `applyHyperliquidSnapshot(snapshot)` + `setConnection('live')` on success, `setConnection('error')` on rejection. `bootstrapping` flips false in `.finally`.
  - `refreshSnapshot()` is a stable `useCallback` that re-runs `getHLBootstrap` + `applyHyperliquidSnapshot` for the current `selectedSymbol`. Passed down to action hooks so writes can invalidate the snapshot without coupling them to the bootstrap effect.
  - Uses the "synced state during render" pattern (`if (selectedSymbol !== prevSymbol)` block) to reset `bootstrapping=true` on symbol change instead of calling `setBootstrapping(true)` synchronously inside the effect body — keeps `react-hooks/set-state-in-effect` lint clean.

## frontend/hooks/useHLCandles.ts  [2026-05-28 — Audit #8 HL terminal view decomposition]
- `useHLCandles(selectedSymbol: string, selectedTimeframe: HLTimeframe) → { candles: HLCandle[]; candlesLoading: boolean; candlesError: string | null }`
  - On mount and on `(selectedSymbol|selectedTimeframe)` key change: fetches `getHLCandles`. On rejection, clears `candles` and stores the message in `candlesError`. Never throws.
  - Uses a `${symbol}|${timeframe}` key + `prevKey` "synced state during render" reset to clear `candlesLoading=true`/`candlesError=null` on input change without the lint-flagged synchronous `setState` in the effect body.

## frontend/hooks/useHLStream.ts  [2026-05-28 — Audit #8 HL terminal view decomposition]
- `useHLStream(selectedSymbol: string) → void`
  - Wraps `createHLStream`. Snapshot handler applies `applyHyperliquidSnapshot(snapshot)` + `setConnection('live')`. `onopen` sets `'live'`. `onerror` escalates to `'reconnecting'` when previous connection state was `'live'`, else `'error'` — reads current state through `useSessionStore.getState().connection` (no state subscription, no re-render trigger).
  - Cleanup calls `source.close()`.

## frontend/hooks/useFundingCountdown.ts  [2026-05-28 — Audit #8 HL terminal view decomposition]
- `useFundingCountdown() → string` — returns `MM:SS` countdown to the top of the next hour; 1 s `setInterval`; cleared on unmount. Pure extract of the inline hook previously in `HyperliquidTerminalView.tsx`. No deps.

## frontend/hooks/useOrderTicket.ts  [2026-05-28 — Audit #8 HL terminal view decomposition]
- `type TicketState = { side: 'buy'|'sell'; orderType: 'market'|'limit'; size: string; leverage: string; limitPrice: string }`
- `type TicketStatusKind = 'idle'|'pending'|'filled'|'rejected'`
- `type TicketStatus = { kind: TicketStatusKind; message: string }`
- `useOrderTicket({ selectedSymbol: string; liveMode: boolean; refreshSnapshot: () => Promise<void> }) → { ticketState: TicketState; setTicketState: (next: TicketState | ((prev: TicketState) => TicketState)) => void; ticketStatus: TicketStatus; submitOrder: () => Promise<void>; flatten: (side: 'buy'|'sell', size: number, leverage?: number) => Promise<void> }`
  - `submitOrder()` calls `createHLOrder` with the current ticket fields and `mode: liveMode ? 'live' : 'paper'`, awaits `refreshSnapshot()`, then sets `ticketStatus` to `filled`/`pending`/`rejected` derived from the response.
  - `flatten(side, size, leverage=1)` issues a market `createHLOrder` for the given side/size and reports `"Position flattened."` (filled) or `"Flatten order accepted."` (pending) through the same `ticketStatus` channel.
  - `ticketStatus` is the shared display state for both submit and flatten — both end up in the same status line in `<OrderTicketPanel>`.

## frontend/hooks/useHaltReset.ts  [2026-05-28 — Audit #8 HL terminal view decomposition]
- `type ResetState = 'idle'|'pending'|'ok'|'error'`
- `useHaltReset(refreshSnapshot: () => Promise<void>) → { resetState: ResetState; resetHalt: () => Promise<void> }`
  - `resetHalt()`: `idle → pending → ok | error`. `error` covers both `result.ok=false` (treating `result.reason` as the thrown message) and a thrown exception. Awaits `refreshSnapshot()` only on the `ok` path.

## frontend/hooks/useOrderCancel.ts  [2026-05-28 — Audit #8 HL terminal view decomposition]
- `useOrderCancel(refreshSnapshot: () => Promise<void>) → { cancellingOrderId: string | null; cancelOrder: (orderId: string) => Promise<void> }`
  - `cancelOrder(id)` is single-flight: if `cancellingOrderId` is set, the call is a no-op. Otherwise sets `cancellingOrderId = id`, calls `cancelHLOrder(id)`, awaits `refreshSnapshot()`, and clears the id in `finally`. Re-throws on API rejection (the id is still cleared via `finally`).

## frontend/components/hyperliquid/TerminalHeader.tsx  [2026-05-28 — Audit #8 HL terminal view decomposition]
- `<TerminalHeader topBar: HLTopBarState | null  selectedSymbol: string  symbols: string[]  onSymbolChange: (symbol: string) ⇒ void  liveMode: boolean  automationStatus: 'active'|'halted'|'loading'  connection: ConnectionState  fundingCountdown: string />`
  - Pure props. Three file-local helpers: `_Identity` (logo + Hyperliquid Terminal label + symbol display + mode/automation/connection badges), `_SymbolSelect` (`<label>Symbol<select aria-label="Symbol">`), and `_StatsRow` (6 `<StatTile>`s for mark / oracle / 24h change / 24h volume / open interest / funding). 24h Change tone tracks `topBar.change24hPct >= 0`. Funding sublabel is `"Next ${fundingCountdown}"`. No data fetching, no store subscriptions, no `useEffect`.

## frontend/components/hyperliquid/TerminalHints.tsx  [2026-05-28 — Audit #8 HL terminal view decomposition]
- `<TerminalHints hints: HLTerminalHint[] />`
  - Returns `null` when `hints` is empty. Maps each hint to a banner div: `stale_signal` → `AlertTriangle` + "Stale strategy signal" (warning tone); `stale_features` → `AlertTriangle` + "Stale feature feed" (warning tone); `fills_on_other_symbols` → `Info` + "Activity on other symbols" (accent tone). Variant resolution lives in `_resolveVariant` (file-local).

## frontend/components/hyperliquid/MobilePanelNav.tsx  [2026-05-28 — Audit #8 HL terminal view decomposition]
- `<MobilePanelNav<Id extends string> panels: ReadonlyArray<{ id: Id; label: string }>  current: Id  onChange: (id: Id) ⇒ void  className?: string />`
  - Generic on the panel-id literal union so the view's `MobilePanelId = 'chart'|'orderBook'|…` type-checks at the call site. Active button uses `variant="default"`, others `variant="secondary"`. `className` is appended onto the root `<div class="flex gap-2 overflow-x-auto …">` for the view to apply `lg:hidden`.

## frontend/components/hyperliquid/ChartPanel.tsx  [2026-05-28 — Audit #8 HL terminal view decomposition]
- `<ChartPanel selectedSymbol: string  selectedTimeframe: HLTimeframe  onSelectTimeframe: (timeframe: HLTimeframe) ⇒ void  candles: HLCandle[]  candlesLoading: boolean  candlesError: string | null  market: HLMarketSnapshot | null  chartMarkers: HLChartMarker[]  className?: string />`
  - Renders the timeframe pill row (`_TIMEFRAMES = ['1m','5m','15m','1h']` const), the `<TradingViewTerminalChart>` (consumes the candles/loading/error props), and the 4-tile micro grid below (Spread / VWAP / EMA 20 / Imbalance — all derived from `market`). `_TIMEFRAMES` is file-local; no view-level state.

## frontend/components/hyperliquid/OrderTicketPanel.tsx  [2026-05-28 — Audit #8 HL terminal view decomposition]
- `<OrderTicketPanel ticketState: TicketState  onTicketChange: (next: TicketState) ⇒ void  ticketStatus: TicketStatus  liveMode: boolean  disabled: boolean  onSubmit: () ⇒ void  className?: string />`
  - Pure presentation. Buy/Sell toggles call `onTicketChange({...prev, side})`; Market/Limit toggles same shape; Size / Leverage / Limit-Price `<Input>`s pipe through `_Field` (file-local) for label + input pairing. Limit-price field is hidden unless `orderType === 'limit'`. Submit button variant: `liveMode ? 'live' : ticketState.side === 'buy' ? 'default' : 'danger'`; copy is derived through `_submitLabel(kind, liveMode)` (`'Submitting…'` while pending, else `'Confirm Live Order'` / `'Submit Paper Order'`). Status line via `_StatusLine` (file-local) renders heading `'Filled' | 'Rejected' | 'Status'` based on `ticketStatus.kind` and the prose message below it.

## frontend/components/hyperliquid/EventLogPanel.tsx  [2026-05-28 — Audit #8 HL terminal view decomposition]
- `<EventLogPanel events: HLEventLogEntry[]  className?: string />`
  - Card title `"Event Log"` + neutral count badge (`{events.length} events`). Each row rendered through `_EventRow` (file-local): timestamp via `formatTime(event.timestamp)`, title bolded, optional `humanizeEnum(event.status)` badge, detail line below. Status badge variant resolved via `_statusVariant`: `event.status === 'halted'` → `'danger'`; else `event.level === 'error'` → `'danger'`, `'success'` → `'success'`, else `'neutral'`.

## frontend/components/hyperliquid/OrderBookPanel.tsx  [2026-05-28 — Audit #8 HL terminal view decomposition]
- `<OrderBookPanel orderBook: HLOrderBook | null  className?: string />`
  - Card title `"Order Book"` + spread badge (`{N bps}` or `'No book'`). Body is a 3-row grid: `_LevelRows` (file-local; asks above, bids below — `bids` rendered in success color, `asks` in danger color), and `_SpreadTile` (file-local) in the middle showing the absolute spread. `orderBook=null` → empty rows + `'No book'` badge + `'—'` spread tile.

## frontend/components/hyperliquid/SignalsMetricsPanel.tsx  [2026-05-28 — Audit #8 HL terminal view decomposition]
- `<SignalsMetricsPanel signals: HLSignalSummary | null  systemStatus: HLSystemStatus | null  className?: string />`
  - Card title `"Signals & Metrics"` + side badge (`signals.side === 'buy' → success`, `'sell' → danger`, else `neutral`). Two grids stacked: a 6-row metric block (Setup / Confidence / Signal Age / Feed Latency / Risk Utilization / Circuit Breaker) via `_MetricRow` (file-local — icon + label + value), and a 4-tile `<StatTile>` summary (Signals / Fills / Rejects / Queue). Confidence formatted `${(c*100).toFixed(1)}%`; Signal Age `${s.toFixed(1)}s`; Risk Utilization `${rup.toFixed(1)}%`; Circuit Breaker `"Active" | "Ready"`.

## frontend/components/hyperliquid/OpenOrdersPanel.tsx  [2026-05-28 — Audit #8 HL terminal view decomposition]
- `<OpenOrdersPanel openOrders: HLOpenOrder[]  cancellingOrderId: string | null  onCancel: (orderId: string) ⇒ void  symbol: string  className?: string />`
  - Card title `"Open Orders"` + neutral count badge. Empty state renders `"No open orders for {symbol}."` (uses the prop, not the store, so reads in isolation). Otherwise maps each order to `<OrderRow>` and propagates `cancellingOrderId === order.orderId` into its `cancelling` prop.

## frontend/components/hyperliquid/AccountStatePanel.tsx  [2026-05-28 — Audit #8 HL terminal view decomposition]
- `<AccountStatePanel account: HLAccountState | null  className?: string />`
  - Card title `"Account State"` + badge `accent: 'Paper capital' | live: 'Live capital'` (driven by `account.paperMode`). Body grid of 4 `<StatTile>`s: Equity / Available / Margin Used / Open Positions. `account=null` → three `'—'` tiles + `'0'` for Open Positions.

## frontend/views/HyperliquidTerminalView.tsx  [refactor — 2026-05-28 — Audit #8 HL terminal view decomposition]
- View is now layout + wiring only (139 LOC, down from 652). Composes `<TerminalHeader>` → `<SafetyBanner>` → `<TerminalHints>` → `<MobilePanelNav>` → `<PositionCard>` → three-column grid of (`<ChartPanel>` + `<OrderTicketPanel>` + `<EventLogPanel>`) / (`<OrderBookPanel>` + `<RecentTradesPane>`) / (`<SignalsMetricsPanel>` + `<OpenOrdersPanel>` + `<AccountStatePanel>`).
- Hook composition: `useHLBootstrap(selectedSymbol)` (owns `refreshSnapshot`), `useHLCandles(...)`, `useHLStream(...)`, `useFundingCountdown()`, `useOrderTicket({ selectedSymbol, liveMode, refreshSnapshot })`, `useHaltReset(refreshSnapshot)`, `useOrderCancel(refreshSnapshot)`. No `useState` / `useEffect` / inline handlers in the view file.
- Behavior change: bootstrap rejections no longer set `ticketStatus.message` — they surface via the existing `setConnection('error')` → `<SafetyBanner>` "Realtime degraded" tone. The order ticket is no longer the channel for connection errors.

## src/agents/concerns/  [2026-05-28 — Audit #6 compose BaseAgent]

### HeartbeatPublisher
- `HeartbeatPublisher(agent_name: str, redis_ops: RedisOperations, status_callback: Callable[[], AgentStatus], interval_sec: float, ttl_sec: int)`
  - `.start() → None` — spawns one daemon thread named `{agent_name}-heartbeat`; idempotent (no-op if already alive). The thread loops `string_set(system_health(agent_name), json.dumps({status, timestamp, agent}), ttl=ttl_sec)` then `_stop_event.wait(interval_sec)`. Write failures log at WARNING; never raise.
  - `.stop() → None` — sets the stop event and joins the thread with a 2s timeout. Safe to call before `.start()` (no-op).

### SafeStateManager
- `SafeStateManager(agent_name: str, redis_ops: RedisOperations, ttl_sec: int)`
  - `.enter(reason: str) → None` — `logger.critical([{agent}] SAFE STATE entered — reason: {reason})` then best-effort writes `json.dumps({status: AgentStatus.HALTED.value, timestamp, agent, reason})` to `system_health(agent_name)` with the given TTL. Redis failures are swallowed; the critical log always emits.

### LatencyGuard
- `LatencyGuard(agent_name: str, budget_ms: int)`
  - `.check(cycle_start: float) → bool` — pure compute. Returns `True` if `elapsed_ms(cycle_start) <= budget_ms`. When over budget, logs `[{agent}] Latency {ms:.1f}ms exceeds budget {budget}ms — abstaining` at WARNING and returns `False`. No Redis access.

### RedisHealthGuard
- `RedisHealthGuard(agent_name: str, redis_client: RedisClient, base_delay_sec: float, max_delay_sec: float)`
  - `.is_healthy() → bool` — proxies `redis_client.ping()`.
  - `.wait_until_reconnected(shutdown_event: threading.Event) → bool` — loops `redis_client.reconnect(base_delay_sec, max_delay_sec)` until it returns `True` (→ `True`) or `shutdown_event.is_set()` (→ `False`). The guard owns no thread; the caller invokes from its own loop (typically `SyncCycleLoop`).

### CycleLatencyRecorder
- `CycleLatencyRecorder(redis_ops: RedisOperations, agent_name: str, sla_ms: int = 500)`
  - `.record(cycle_start: float) → None` — appends `int(elapsed_ms(cycle_start))` to `metrics_latency_cycle()` (score = `time.time()`), then trims to 1000 entries. When `cycle_latency_ms > sla_ms`, also logs `[{agent}] event=sla_breach latency_ms={ms}` at WARNING. Redis failures are swallowed at WARNING. **Polymarket-only** — HL agents do not wire this (HL latency lives in `hl:latency:{stage}` via `monitoring/latency.py`).

### SyncCycleLoop
- `SyncCycleLoop(agent_name: str, shutdown_event: threading.Event, run_cycle: Callable[[], None], interval_sec_callable: Callable[[], float], safe_state: SafeStateManager, redis_health: RedisHealthGuard | None = None, latency_guard: LatencyGuard | None = None, cycle_recorder: CycleLatencyRecorder | None = None, running_callback: Callable[[], bool] | None = None, pause_resume_callbacks: tuple[Callable[[], None], Callable[[], None]] | None = None)`
  - `.run() → None` — the standard sync-agent loop. While not shut down and `running_callback()` is `True` (if set): (1) if `redis_health` is wired and `.is_healthy()` is `False`, call `pause_resume_callbacks[0]()`, `redis_health.wait_until_reconnected(shutdown_event)`, then `pause_resume_callbacks[1]()` and `continue`; (2) if `latency_guard` is wired and `.check(cycle_start)` is `False`, sleep remaining and `continue`; (3) call `run_cycle()` — on any exception, `safe_state.enter(f"cycle_error: {e}")` and `break`; (4) if `cycle_recorder` is wired, `.record(cycle_start)`; (5) sleep `interval_sec_callable() - elapsed`, woken early by `shutdown_event.set()`.

## src/agents/base.py  [refactor — 2026-05-28 — Audit #6 compose BaseAgent]
- `BaseAgent(name: str, config: GlobalConfig, redis_client: RedisClient)` — slimmed from 280 → 100 LOC. Lifecycle orchestration only.
  - `.status → AgentStatus` — read-only property.
  - `.start() → None` — STARTING → install signal handlers → `_initialize()` (on exception: status HALTED, return) → RUNNING + `_running=True` → `_run_loop()` (on exception: status HALTED) → `stop()` in `finally`.
  - `.stop() → None` — idempotent. Sets `_running=False`, runs `_cleanup()` in try/except, transitions to STOPPED.
  - `._pause() → None` / `._resume() → None` — small status-mutator helpers (kept on BaseAgent so HL agents do not need to import `contracts.enums.AgentStatus` and break the track boundary). Wired into `SyncCycleLoop.pause_resume_callbacks`.
  - **Abstract:** `_initialize()`, `_run_loop()`, `_cleanup()`.
  - **Removed:** `_start_heartbeat` / `_stop_heartbeat` / `_heartbeat_loop` (→ `HeartbeatPublisher`), `_check_redis_health` / `_wait_for_redis` (→ `RedisHealthGuard`), `_check_latency_budget` (→ `LatencyGuard`), `_enter_safe_state` (→ `SafeStateManager`), default `_run_loop` implementation + `_sleep_remaining` + `_get_cycle_interval_sec` (→ `SyncCycleLoop`), `metrics:latency:cycle` write (→ `CycleLatencyRecorder`), `get_current_weights` + `COLD_START_WEIGHTS` (deleted — confirmed dead code).
- Behavior change landed deliberately: HL agents (`HLDataPipelineAgent`, `HLTAAgent`, `HLRiskAgent`, `HLExecutorAgent`, `PipelineAgent` for Polymarket) no longer write to `metrics:latency:cycle` (HL doesn't wire `CycleLatencyRecorder`). HL latency is observable via `hl:latency:{stage}` and `/api/hl/metrics/latency/summary`.
- Behavior change landed deliberately: on init failure, BaseAgent only sets in-process `_status = HALTED` and returns — the Redis-side HALTED heartbeat write is the subclass's responsibility via `self._safe_state.enter("init_failure: ...")` inside its `_initialize` try/except.

## RETIRED — agents/hl_agent.py + multi-mode HL tooling  [2026-05-28 — Audit #14]

The legacy `HLTradingAgent` monolith and the dual-mode HL operator tooling were removed. **Every historical section above that references `agents/hl_agent.py`, `HLTradingAgent`, `_KillSwitchReader`, `_PipelineTradingWsStub`, Modes A/B/C/D, `--use-pipeline`, `--use-ta-agent`, `--fully-decomposed`, `scripts/hl-stack`, `scripts/include/polyscalper_hl_stack.inc.sh`, or `POLYSCALPER_HL_STACK` is now historical — those classes / flags / files no longer exist.** The HL track now runs through the decomposed stack only: `HLDataPipelineAgent` + `HLTAAgent` + `HLRiskAgent` + `HLExecutorAgent` (see their entries above).

### Files deleted
- `src/agents/hl_agent.py` (539 LOC — `HLTradingAgent`, `_KillSwitchReader`, `_PipelineTradingWsStub`).
- `tests/unit/test_hl_agent.py` (501 LOC) and `tests/integration/test_hl_agent_loop.py` (270 LOC).
- `scripts/hl-stack` (89 LOC) and `scripts/include/polyscalper_hl_stack.inc.sh` (37 LOC). `scripts/include/` directory removed (was empty after the `.inc.sh` deletion).

### scripts/run_hl.py — new shape
```
python scripts/run_hl.py [--testnet] [--symbols BTC ETH] [--config PATH] [--capital USD] [--pipeline-only]
```
- No-arg form is the decomposed HL stack: spawns `HLDataPipelineAgent` + `HLTAAgent` + `HLRiskAgent` + `HLExecutorAgent` as daemon threads, then blocks in the main thread on `time.sleep(3600)` loop with a `KeyboardInterrupt` exit. SQLite DB (`data/hl_trading.db`) + `hl_fills_repo.initialize(db)` retained; `db` is wired into `HLExecutorAgent(db=db)`.
- `--pipeline-only` unchanged: spawns `HLDataPipelineAgent` only (no trading); useful for a quiet terminal between sessions.
- Removed argparse flags: `--use-pipeline`, `--use-ta-agent`, `--fully-decomposed`. The mutual-exclusion check between those and `--pipeline-only` was also removed (there is nothing left to be mutually exclusive with).

### scripts/start.sh + scripts/start_hl.sh — simplifications
- Both scripts no longer `source scripts/include/polyscalper_hl_stack.inc.sh`.
- Both scripts no longer call `polyscalper_hl_stack_run_extra_args` / `polyscalper_hl_stack_mode_resolve`. `run_hl.py` is invoked directly with no mode flag.
- `start.sh --help` and `start_hl.sh --help` no longer mention `scripts/hl-stack`, `POLYSCALPER_HL_STACK`, or monolith mode.

### Snags closed by this retirement
- `Docs/DOC-010-Snag_List.md` row 37 (`HEALTH_LOG_INTERVAL_SEC = 60.0` staleness latency in `src/agents/hl_agent.py:48`) → moot. Staleness now lives in `HLDataPipelineAgent._check_staleness()` and is invoked from the 5s `run_cycle()`; detection latency upper bound is ~35s (30s threshold + 5s poll), inside the SLA.

### Operator notes
- `.hl/stack_mode` is gitignored and may exist on operators' machines pointing at `decomposed` or `monolith`. After this PR it has no effect; operators can delete it.

---

## src/agents/staleness_gate.py  [2026-06-01 — issue #15]
`is_data_fresh(redis_ops: RedisOperations) → bool` — shared fail-safe HL data-staleness gate. Reads `system_data_stale()` via the passed ops **at call time** (never cached, so a rebind of `agent.redis_ops` is honored). Returns `False` on an explicit `"1"` OR any Redis read error (fail-safe HALT); `True` for `"0"`/missing. Mirrors the Polymarket inline gates (`executor_agent._data_is_fresh`, `risk_agent`, `ta_agent`); Polymarket agents are not yet migrated onto it (deferred DRY follow-up).
- Now called at the top of `HLExecutorAgent.run_cycle` (after the kill-switch check), `HLRiskAgent.run_cycle` (after the kill-switch check), and `HLTAAgent.run_cycle` (first statement). While `system:data_stale=="1"` the HL critical path abstains: no `hl:signals` publish, no `hl:risk_approved` publish, no fill / `hl:trade_log:{id}` write / `hl:executor:positions` mutation / `fills_total` increment.

---

## src/executor/market_processor.py  [2026-06-01 — issue #17]
- `MarketProcessor(..., *, data_fresh_check: Callable[[], bool], logger)` — new keyword-only ctor param `data_fresh_check` (type alias `DataFreshCheck = Callable[[], bool]`). Injected by `ExecutorAgent._initialize_core` as `lambda: is_data_fresh(self.redis_ops)` (deferred read so a `redis_ops` rebind is honored). All 3 construction sites updated (prod + 2 test helpers).
  - `.process_market(cycle_id, market_id, now_ts, risk_state, weights, min_conf, min_buffer_bps, max_slip) → bool` — **was `→ None`**. Returns `False` ONLY when a mid-cycle data-staleness flip is detected (the recheck runs immediately after `MarketContextReader.collect`, the earliest observable point) and the caller must halt the remaining per-market loop; `True` otherwise (traded or per-market skip). On the halt path the processor records NO decision — the cycle-level `skip_cycle`/`data_stale` event is the agent's responsibility.

## src/agents/executor_agent.py  [2026-06-01 — issue #17]
- `ExecutorAgent._process_market(...) → bool` — **was `→ None`**; propagates `MarketProcessor.process_market`'s halt signal. `_run_signal_processing_phase` breaks the per-market loop and records `skip_cycle`/`data_stale` when it returns `False`. (`_data_is_fresh()` top-of-cycle gate now also delegates to the shared `is_data_fresh` — signature unchanged.)

## src/executor/market_context_reader.py  [2026-06-02 — issue #18]
- `MarketContext` dataclass — new 4th field `liquidity: LiquiditySnapshot | None = None` (defaulted, placed LAST so existing positional 3-arg construction stays valid). Carries the per-market liquidity snapshot alongside ta/narrative/calibration.
- `MarketContextReader.read_liquidity(market_id: str) → LiquiditySnapshot | None` — reads the `market:{id}:liquidity` STRING (`json.loads` → `LiquiditySnapshot.from_dict`). Returns `None` when the key is missing OR parsing fails (swallows `json.JSONDecodeError, KeyError, TypeError, ValueError`). Never defaults a missing snapshot to a zero-liquidity snapshot — `None` is what lets the executor guard stay lenient. `collect()` now populates `liquidity` via this reader.

## src/executor/market_processor.py  [2026-06-02 — issue #18]
- `MarketProcessor._apply_liquidity_guard(market_id, market_ctx, size, settlement_start_ms) → float | None` (private) — per-market liquidity gate wired into `process_market` AFTER size resolution, BEFORE submit. Lenient when `market_ctx.liquidity is None` (returns `size` unchanged). Else runs `check_eligibility(market_ctx.liquidity, size, self._config.liquidity, market_id=market_id)`; on `not allowed` records an `executor:decisions` `skip_market` event with `reason="liquidity"` (+`extra={detail, available_liquidity_usd}`), writes settlement latency, and returns `None` to block. Never caps size (risk already applied the liquidity cap). Closes the issue-#18 cross-market leak: an illiquid market can no longer trade off the single global `risk:portfolio` approval derived from a different, liquid market. `process_market` signature unchanged.

---

## src/strategy/feedback.py  [2026-06-02 — Story 213 / AGT-03]
`compute_feedback_threshold(base: float, delta: float, cap: float) → float` — pure stdlib helper for the Risk → TA confidence-threshold nudge. Returns `min(base + delta, base + cap)`; never raises. `base = config.risk.min_confidence_threshold`, `delta = config.risk.risk_feedback_threshold_delta`, `cap = config.risk.risk_feedback_threshold_cap`.
- `FEEDBACK_TTL_SEC = 300` — TTL on the `hl:risk:feedback:{symbol}` hash. Fixed by the AC, lives in code (not config).
- `FEEDBACK_WINDOW_SEC = 60` — "recent rejection" window; a rejection older than this no longer raises the threshold.

## src/redis_layer/keys.py — hl_risk_feedback  [2026-06-02 — Story 213 / AGT-03]
`hl_risk_feedback(symbol: str) → str` → `"hl:risk:feedback:{symbol}"`. Type `hash`; TTL 300s. KEY_REGISTRY entry `"hl:risk:feedback:{symbol}": "hash"` (registry count 43 → 44; `test_redis_keys.py::test_registry_count` bumped to 44). One-way A2A contract: WRITER `HLRiskAgent` writes `{reason, confidence, ts_ms}` on every reject; READER `HLTAAgent` reads at cycle start. TA never writes it; Risk never reads it.

## src/config/schema.py — RiskConfig  [2026-06-02 — Story 213 / AGT-03]
- `risk_feedback_threshold_delta: float = 0.02` — per-rejection confidence-threshold nudge.
- `risk_feedback_threshold_cap: float = 0.10` — max raise above `min_confidence_threshold`.

## src/agents/hl_ta_agent.py  [2026-06-02 — Stories 212 + 213]
- AGT-02 (publication / cycle TAIL): when >1 strategy fires in a cycle, only the highest-confidence signal is published to `hl:signals:{symbol}`. Ranking `sorted(signals, key=lambda s: (-s.confidence, s.setup_id))` (confidence desc, `setup_id` asc — deterministic tie-break). Suppressed signals logged at INFO with strategy + confidence delta. `signals_total` still counts every firing signal; only publication is gated. Private: `_select_top_signal`, `_publish`.
- AGT-03 (cycle HEAD): `run_cycle` reads `hl_risk_feedback(symbol)` per symbol; within `FEEDBACK_WINDOW_SEC` of a rejection the effective confidence threshold is raised via `compute_feedback_threshold`. Sub-threshold signals are dropped BEFORE the `signals_total` increment and BEFORE the AGT-02 prioritization. Private: `_read_feedback_threshold`. Reads `self.config.risk` (BaseAgent stores config as `self.config`, never `self._config`).

## src/agents/hl_risk_agent.py  [2026-06-02 — Story 213 / AGT-03]
- On every rejection (`pre_trade_block` / `daily_loss` / `position_size` / `exposure`), `_write_feedback(symbol, reason, confidence)` writes the `hl_risk_feedback(symbol)` hash `{reason, confidence, ts_ms}` then sets TTL 300s. Wrapped in try/except — a feedback-write failure can never block the reject path. Approval path writes nothing.

## src/agents/learner_agent.py  [2026-06-02 — Story 211 / AGT-01]
- `learner:health` JSON now carries `resolved_trade_count` — cumulative count of filled, non-ABSTAIN trade logs (same predicate as `weight_updater._win_rate`). Emitted on EVERY `run_cycle` (read-modify-write of `learner:health`) BEFORE the no-logs early-return, so it advances from trade #1 — unlike `last_update_trade_count`, which only moves at the 50-trade weight-update boundary. Threaded into all `_write_health` call sites via new private kwarg `resolved_trade_count: int = 0`.

## src/agents/narrative_agent.py  [2026-06-02 — Story 211 / AGT-01]
- `_is_narrative_activated()` gates on `learner:health.resolved_trade_count` (fallback to `last_update_trade_count` for health written by an older learner) vs `config.narrative_agent.narrative_min_trades_for_activation` (default lowered 10 → 5; config-driven, not hard-coded). Fail-open preserved (returns `True` on missing/unreadable health).

## src/redis_layer/keys.py — HL executor keys  [2026-06-03 — HL Sprint 2 / Story 221]
- `hl_executor_paused() → str` → `"hl:executor:paused"`. Type `string`; value `"1"` = HL trading paused on session-drawdown breach; TTL = seconds to next 00:00 UTC. WRITER `HLExecutorAgent`; READER `HLRiskAgent` (vetoes new entries with reject reason `executor_paused`). Open-position exits never traverse risk.
- `hl_executor_session_baseline() → str` → `"hl:executor:session_baseline"`. Type `string`; value `"YYYY-MM-DD|<equity_usd>"`; TTL = seconds to next 00:00 UTC. WRITER + READER `HLExecutorAgent`.
- KEY_REGISTRY count 44 → 46 (`test_redis_keys.py::test_registry_count` bumped to 46).

## src/risk/hl_position_anomaly.py  [2026-06-03 — HL Sprint 2 / Story 222]
New pure module (stdlib only; never raises).
- `median_position_size(sizes: list[float]) → float`
- `is_size_anomalous(proposed: float, sizes: list[float], multiplier: float, window: int) → bool`

## src/config/schema.py — RiskConfig  [2026-06-03 — HL Sprint 2 / Story 223 / AGT-06]
- `contrarian_signal_delta: float = 0.05` — TA raises its effective confidence threshold by this delta for a candidate contradicting the open position.

## src/venues/hyperliquid/normalize.py — candle snapshot mapper  [2026-06-05 — HL startup backfill]
- `candle_from_snapshot_row(row: dict) → Candle` — maps a `/info candleSnapshot` row (same `t/T/s/i/o/h/l/c/v/n` shape as the WS candle `data` payload) to a 1m `Candle`; `exchange_ts = t` (bar open). The `T` (close ms) is not part of `Candle` — callers use it to drop the still-forming bar. Shares the private `_candle_from_data` mapper with the WS path (`_normalize_candle`).

## src/venues/hyperliquid/info_client.py — HLInfoClient.get_candle_snapshot  [2026-06-05 — HL startup backfill]
- `get_candle_snapshot(symbol: str, interval: str, start_ms: int, end_ms: int) → list[dict]` — POSTs `{"type":"candleSnapshot","req":{coin,interval,startTime,endTime}}` to `/info`; returns raw candle rows oldest-first (`[]` if the response is not a list).

## src/venues/hyperliquid/backfill.py — CandleBackfiller  [2026-06-05 — HL startup backfill]
New module (HL track; imports `domain.events`, never `contracts`).
- `CandleBackfiller(info_client: HLInfoClient, lookback_min: int = 360)`
  - `fetch(symbol: str, now_ms: int) → list[Candle]` — fetches 1m rows in `[now_ms - lookback, now_ms]`, drops the still-forming bar (close time `T > now_ms`), returns Candles oldest-first. 360 min (6 h) warms the slowest indicator (ema20_15m = 20 closed 15m bars ≈ 5 h).

## src/agents/hl_data_pipeline.py — startup feature backfill  [2026-06-05 — HL startup backfill]
- `_initialize` builds an `HLInfoClient` + `CandleBackfiller` and calls `_backfill_features()` BEFORE the WS thread starts, so 5m/15m StreamingATR/EMA are warm within seconds of a restart (not 105 min–5 h). Private `_backfill_features()` / `_backfill_symbol(symbol, now_ms)` replay history ONLY through `feature_engine.on_event` — never the stream writer, raw writer, clock-skew gate, or bar-close pub/sub. Best-effort: a fetch failure logs and degrades to cold warmup (no halt).

## src/redis_layer/keys.py — HL regime key  [2026-06-05 — Sprint 3 / Story 231]
- `regime_current(symbol: str) → str` → `"hl:regime:current:{symbol}"`. Type `string` (JSON: `{regime, adx, atr_pct, atr_percentile, confidence, symbol, ts_ms}`). WRITER `RegimeClassifierAgent` (HL, publish-only). READERS: none on first ship. Namespace locked to the HL `hl:` convention (NOT the gold-standard no-prefix default) — consistent with all other HL keys + the `hl_regime` heartbeat. KEY_REGISTRY count 49 → 50 (`test_redis_keys.py::test_registry_count` bumped to 50).

## src/strategy/regime_classifier.py  [2026-06-05 — Sprint 3 / Story 231]
New pure module (stdlib + `strategy.regimes.RegimeFilter` only; never `contracts`). Per-symbol stateful — ONE instance per symbol (`RegimeFilter` tracks the 15m-EMA slope; this also tracks the ATR window).
- Constants `REGIME_TRENDING="TRENDING"`, `REGIME_RANGE="RANGE"`, `REGIME_VOLATILE="VOLATILE"`.
- `RegimeDecision` dataclass: `regime: str`, `adx: float`, `atr_pct: float` (bps), `atr_percentile: float` (0..100; `-1.0` until `regime_atr_min_samples` accumulate), `confidence: float` (bounded [0,1]).
- `RegimeClassifier(config: dict)` — wraps `RegimeFilter(config)` + `deque(maxlen=regime_atr_window)`. Config (all optional): `adx_trend_min=25`, `adx_range_max=20`, `spread_bps_lockout=20`, `vol_lockout_atr_bps=100`, `vol_atr_percentile=80`, `regime_atr_window=100`, `regime_atr_min_samples=20`.
  - `classify(features: dict) → RegimeDecision | None` — `None` during warmup (missing `adx_1m`/`atr_1m`/`oracle_px`; NO window push on that path). Else VOLATILE if `RegimeFilter.volatility_lockout` OR `atr_pct` ranks ≥ `vol_atr_percentile` within the filled window; else TRENDING if `RegimeFilter.is_trend` (ADX>`adx_trend_min` AND rising 15m-EMA); else RANGE (safe default). Percentile computed on the post-append window INCLUDING the current sample, only once `len(window) ≥ min_samples` (else `-1.0`).

## src/agents/regime_classifier_agent.py  [2026-06-05 — Sprint 3 / Story 231]
New HL agent (mirrors `HLTAAgent` scaffolding exactly; never imports `contracts`).
- `RegimeClassifierAgent(config: GlobalConfig, hl_config: HLConfig, redis_client: RedisClient, regime_config: dict)` — name `"hl_regime"`; builds `HeartbeatPublisher`/`SafeStateManager`/`RedisHealthGuard`/`SyncCycleLoop` from `config.system`. 60s cadence (`_get_cycle_interval_sec → 60.0`).
  - `run_cycle()` — gates on `is_data_fresh` (stale → writes NOTHING); per symbol reads `hl_features(symbol)`, change-detects on `updated_ts_ms`, `classify()`, and on a non-`None` decision writes `regime_current(symbol)` JSON via `string_set`. Warmup decision (`None`) → no write. Private: `_classify_symbol`, `_publish`.
  - Heartbeat `system:health:hl_regime` published on `_initialize` / stopped on `_cleanup`. Publish-only: zero coupling to TA/Risk/Executor.

## OpenRouter tool-calling primitive + tool registry  [2026-06-05 — Sprint 3 / Story 233a]
Behavior-neutral foundation for the 233b NarrativeAgent RAG loop. `complete()` and every caller untouched; nothing invokes the new primitive yet (ZERO runtime change). SDK (`requests`) stays inside `src/openrouter/*`.
- `OpenRouterClient.complete_with_tools(model_id, messages, tools, *, tool_choice="auto", max_tokens=1024, temperature=0.3) → tuple[dict, float]` — body is `complete()`'s body plus `{"tools": tools, "tool_choice": tool_choice}`; returns `(data["choices"][0]["message"], cost_usd)` verbatim (preserves `tool_calls`); empty choices → `({"role":"assistant","content":""}, 0.0)`. Helper `_extract_message(data)`. Reuses `_extract_cost`. Raises `ValueError`/`requests.Timeout`/`requests.HTTPError` like `complete()`.
- `OpenRouterWrapper.complete_with_tools(task_type, messages, *, tools, tool_choice="auto", max_tokens=1024, temperature=0.3, decision_id=None, feature=None) → tuple[dict | None, float, bool]` — mirrors `complete()`: per-feature `is_at_cap(feature_for_task_type(task_type))` short-circuits to `(None, 0.0, True)` with NO HTTP call; identical retry/backoff; `spend_tracker.add(cost, budget_feature)` on success; Story-227 `_emit_llm_call` on success + cap paths. Shared retry skeleton extracted as private `_run_with_retries(call, budget_feature) → (payload | None, cost, from_fallback)`; both public methods delegate to it (cap-check + emit stay per-method). `complete()`'s observable behavior unchanged (existing tests pass unmodified).
- `narrative/tools.py` — PURE registry/dispatch (imports only `json`, `collections.abc.Callable`, and `narrative.social_search` types; no `requests`/Redis/agent/wrapper).
  - `build_tool_definitions() → list[dict]` — static OpenRouter function-tool JSON for `fetch_news` (`required:["keywords"]`, array-of-string) + `get_market_context` (no args; `market_id` bound by caller). OCP: new tool = one entry + one `execute_tool` branch.
  - `execute_tool(name, args, *, social_search: SocialSearchInterface, context_reader: Callable[[str], dict], market_id: str) → str` — compact JSON. `fetch_news` → `social_search.search(args.get("keywords",[]), market_id)` serialized as `{"posts":[{text,source,timestamp,velocity_score}]}`; `get_market_context` → `context_reader(market_id)`; unknown → `{"error":"unknown tool: {name}"}` (never raises).
- `redis_layer.keys.system_metrics_llm_cost_per_decision() → str` → `"system:metrics:llm_cost_per_decision"` (KEY_REGISTRY `"hash"`, count 52 → 53). Hash fields `{last_cost_usd, last_market_id, last_turns, decisions, cumulative_usd, ts}`. NO writer in 233a (233b writes it). `test_redis_keys.py::test_registry_count` bumped to 53.

## Regime-aware MetaLearner — per-regime weight profiles  [2026-06-05 — Sprint 3 / Story 232]
Storage-routing only; `weight_updater.py` math (`REGIME_BASELINES` + `regime` param) unchanged. The learner reads/writes weights keyed by the active Polymarket regime (`system:regime:current.regime`) while **unconditionally mirroring every update to `learner:weights:current`** so all existing consumers (Executor, strategist, dashboard) need zero edits. Per-setup weights and weight history stay GLOBAL (not per-regime); history remains the (global) revert source.
- `redis_layer.keys.learner_weights_current_regime(regime: str) → str` → `"learner:weights:current:{regime}"` (KEY_REGISTRY `"hash"`, `LearnerWeights` shape). `regime` ∈ the 5 Polymarket labels `trending_up | trending_down | ranging | volatile | unknown` (NOT the HL 3-state set).
- `redis_layer.keys.learner_weights_default() → str` → `"learner:weights:default"` (KEY_REGISTRY `"hash"`) — cold-start seed copied into each regime key. KEY_REGISTRY count 50 → 52 (both entries); `test_redis_keys.py` registry assertion bumped accordingly.
- `agents.learner_agent.REGIME_LABELS = ("trending_up", "trending_down", "ranging", "volatile", "unknown")` — module constant; matches `weight_updater.REGIME_BASELINES` keys and the labels `system:regime:current.regime` emits.
- `LearnerAgent._weights_key_for_regime(regime: str | None) → str` — per-regime key when `regime` is a known label, else the legacy aggregate `learner_weights_current()` (back-compat / failure-safe: a malformed regime never creates a junk key).
- `LearnerAgent._get_weights_for_regime(regime: str | None) → LearnerWeights` — reads the per-regime key; falls back to `learner_weights_default()`, then to cold-start `LearnerWeights(ta_default, narrative_default, learner_default)`. Replaces `_get_current_weights`.
- `LearnerAgent._revert_weights(current, regime: str | None = None) → None` — gains a `regime` kwarg; reverts from the GLOBAL history, writes the regime-scoped key, then mirrors `learner_weights_current()`. `regime=None` → aggregate-only (legacy behaviour).
- `LearnerAgent._initialize()` — additionally seeds `learner_weights_default()` and each `learner_weights_current_regime(r)` (`r ∈ REGIME_LABELS`) from the default profile when empty; still seeds `learner_weights_current()` (back-compat). Idempotent; guarded so a Redis hiccup never blocks heartbeat start.
- `LearnerAgent.run_cycle()` — reads via `_get_weights_for_regime(regime)` (regime read moved above the weights read); on an update writes `learner_weights_current_regime(regime)` then unconditionally mirrors `learner_weights_current()` (the mirror is load-bearing). Per-setup writes and `_append_history` stay GLOBAL.

## Bounded RAG tool-use loop + NarrativeAgent wiring  [2026-06-05 — Sprint 3 / Story 233b]
Builds on the 233a primitives. `_analyze_market` branches on `narrative_agent.rag_enabled` (default true → multi-turn; false → existing single-shot `analyze_sentiment`). `_build_market_context` is passed as the shared `context_reader` so the prompt and the `get_market_context` tool agree on one source. `sentiment.py` and the `NarrativeSignal` contract are reused verbatim (unchanged).
- `narrative.rag.analyze_with_tools(market_id, *, wrapper: OpenRouterWrapper, config: NarrativeAgentConfig, social_search: SocialSearchInterface, context_reader: Callable[[str], dict]) → tuple[NarrativeSignal, float]` — bounded (`≤ config.rag_max_turns`) tool-use loop over `wrapper.complete_with_tools("sentiment", ...)`; returns the SAME 7-field `NarrativeSignal` shape as `analyze_sentiment` plus summed per-turn cost. 4-branch neutral-fallback matrix (cap mid-loop, timeout via `max_analysis_latency_ms`, turn-limit exhausted, parse-failure) degrades to neutral and NEVER raises; parse-failure stays `source=llm`/`from_fallback=False` to match the frozen single-shot construction site. Captures one `now = now_timestamp()`, mints `decision_id = f"narrative:{market_id}:{int(now*1000)}"`, stamps that `now` on every returned signal. No `requests`; `tool_calls` JSON parsed only via a trivial local `_parse_arguments`.
- `NarrativeAgentConfig.rag_enabled: bool = True` and `NarrativeAgentConfig.rag_max_turns: int = 3` (AGT-08) — added to `src/config/schema.py` + `config/defaults.yaml`. `rag_enabled` defaulting true flips live narrative to multi-turn; `rag_max_turns=3` is ≤3× one call against the narrative $1.00/day cap.
- `NarrativeAgent._write_cost_per_decision(market_id, cost_usd, signal) → None` — best-effort, failure-isolated (Story 227) write to `system_metrics_llm_cost_per_decision()` after the RAG signal; swallows every exception, never changes control flow.

## src/exits/trade_journal.py — MAE/MFE + R-multiple journal  [2026-06-08 — HL exit-engine Story 01]
Pure in-process sampler (stdlib + `domain.types.Side` only; no Redis, no `contracts`). R-unit = `entry_px * risk_pct` until Story 03 supplies a true stop distance. MAE/MFE are stored as excursions-from-entry (sign-adjusted by side, init 0.0) — NOT absolute prices (the brief's `mae_R` property double-subtracted `entry_px`; implemented the self-consistent excursion form per the acceptance criteria + design-notes pseudocode).
- `JournalEntry` dataclass: `trade_id, symbol, side: Side, entry_px, entry_ts_ms, capital_usd, risk_pct, r_unit, setup_id=None, mae_px=0.0, mfe_px=0.0, sample_count=0`; properties `mae_R → float` (≤0), `mfe_R → float` (≥0); both 0.0 when `r_unit == 0`.
- `ClosedTrade` dataclass: immutable close record — adds `exit_px, exit_ts_ms, time_in_trade_sec, realized_R, exit_reason, regime`; `side` stored as a string.
- `TradeJournal(risk_pct: float = 0.01)`:
  - `open(trade_id, symbol, side: Side, entry_px, entry_ts_ms, capital_usd, risk_pct=None, setup_id=None) → JournalEntry`
  - `sample(trade_id, mark_px: float | None) → None` — updates running MAE/MFE; no-op on unknown id or `mark_px` None/≤0.
  - `close(trade_id, exit_px, exit_ts_ms, exit_reason, regime=None) → ClosedTrade` — pops from open set; raises `ValueError` if not open. `realized_R = (exit−entry)/r_unit` sign-adjusted (gross; costs land in 04/05).
  - `open_trade_ids() → list[str]`, `is_open(trade_id) → bool`.

## src/storage/journal_repo.py — hl_trade_journal CRUD  [2026-06-08 — HL exit-engine Story 01]
- `insert_journal_entry(db, trade: ClosedTrade) → None` — INSERT OR IGNORE; does NOT commit.
- `get_expectancy_by_setup(db, since_ts=None) → list[dict]` — per-setup `{setup_id, count, avg_realized_R, avg_mae_R, avg_mfe_R, win_rate}`; optional `WHERE exit_ts_ms >= since_ts`.
- `get_expectancy_by_regime(db, since_ts=None) → list[dict]` — same minus `win_rate`, grouped by regime.
- `get_journal_entries(db, since_ts=None, limit=200) → list[dict]` — most-recent-first by `exit_ts_ms`.

## src/storage/hl_fills_repo.py — journal init  [2026-06-08 — HL exit-engine Story 01]
- `initialize_journal(db) → None` — creates `hl_trade_journal` table + indexes, runs `HL_JOURNAL_MIGRATIONS` (empty today), commits. `initialize(db)` now calls it after the fills init, so one startup call provisions both. `schema.py` exports `HL_TRADE_JOURNAL_TABLE`/`HL_TRADE_JOURNAL_INDEXES`/`HL_JOURNAL_MIGRATIONS`; unlike `hl_fills`, the journal table IS in `ALL_TABLES`/`ALL_INDEXES` (defined above them to avoid a forward-reference).

## src/redis_layer/keys.py — journal summary key  [2026-06-08 — HL exit-engine Story 01]
- `hl_journal_summary() → str` → `"hl:journal:summary"` (type `string`). No writer ships in Story 01 (the route reads SQLite directly); reserved for a future Redis cache. KEY_REGISTRY 53 → 54 (`test_redis_keys.py::test_registry_count` bumped to 54; added `test_hl_journal_summary_key_in_registry`).

## GET /hl/journal/summary — per-setup/per-regime R-expectancy  [2026-06-08 — HL exit-engine Story 01]
- `GET /hl/journal/summary?since_ts=<int_ms> → JournalSummary` (`{by_setup: [SetupExpectancy], by_regime: [RegimeExpectancy], total_trades, since_ts}`). SQLite-only (no Redis dep); fail-safe → empty summary on missing DB / query error. None `setup_id`/`regime` coerced to `"unknown"`.
- `dashboard_api.services.hl.journal_service.get_summary(db: DatabaseManager | None, since_ts=None) → JournalSummary`; the route obtains `db` via `fills.get_hl_db()` (the shared lazy singleton, now journal-table-aware through the extended `hl_fills_repo.initialize`). Models in `dashboard_api/models/hl_journal_models.py`.

## src/agents/hl_executor_agent.py — journal wiring  [2026-06-08 — HL exit-engine Story 01]
- `HLExecutorAgent.__init__` builds `self._journal = TradeJournal(risk_pct=float(risk_config.get("risk_pct", 0.01)))` and `self._open_trade_ids: dict[str, str]` (symbol → current trade_id). All journal calls are fail-safe (a journal error never crashes the cycle).
- `_apply_fill` opens a journal entry after `_open_positions[sym]` is set (`_open_journal_entry`) and closes the prior one in the reversal branch before the PnL calc (`_close_journal_entry`, which persists via `journal_repo.insert_journal_entry` when `self._db` is set). `run_cycle` calls `_sample_open_trades()` after `_publish_state()` (one `journal.sample` per open trade per cycle). `_read_mark_px`/`_read_regime` are fail-safe reads of `hl:features:*` / `hl:regime:current:*`. `exit_reason="reversal_signal"` (only current close path). First consumer of `hl:regime:current:{symbol}`.

## src/exits/stop_engine.py — ATR + structure protective-stop engine  [2026-06-08 — HL exit-engine Story 02]
Pure, rule-based stop calculator (stdlib + typing only; no Redis, no `contracts`, no runtime import of `pre_trade.context`). First downstream consumer of the regime tokens from `src/strategy/regime_classifier.py` (TRENDING/RANGE/VOLATILE). Reads ATR from the feature snapshot; regime-adaptive k; optional structure override. Failure-safe: returns `None` (never raises) on ATR warmup / bad entry / any exception — caller MUST abort the trade on `None`.
- `StopPlan` dataclass: `stop_px: float, stop_distance: float, k_used: float, basis: str ("atr"|"structure"|"hybrid"), regime: str ("TRENDING"|"RANGE"|"VOLATILE"|"unknown"), reduce_size_signal: bool`.
- `compute_stop_plan(entry_px: float, side: str, features: dict, regime_json: dict | None, config: dict) → StopPlan | None` — LONG `stop_px = entry − k·atr`, SHORT `stop_px = entry + k·atr`; `stop_distance = abs(entry − stop_px)`. k by regime: TRENDING→`k_atr_trend` (2.5), RANGE→`k_atr_range` (1.5), VOLATILE→`k_atr_volatile` (3.0, sets `reduce_size_signal=True`), unknown/None→`k_atr_range`. Structure override when `features["key_level"] > 0` and the buffered structure stop is tighter than the ATR stop → `basis="structure"`; wider → `basis="hybrid"`; no key_level → `basis="atr"`. Returns `None` when `features[config["atr_key"]]` (default `atr_1m`) is None/≤0 or `entry_px ≤ 0`. All knobs read from `config` with documented defaults. **Config note:** the expected `config` is the `hyperliquid.exits.stop_engine` sub-dict in `defaults.yaml`, which `load_config()` does NOT surface (no `hyperliquid` entry in `_SECTION_CLASSES`) — the Story 03/06 caller must add an accessor.

## src/pre_trade/context.py — build_context_from_signal gains stop_plan  [2026-06-08 — HL exit-engine Story 02]
- `build_context_from_signal(symbol, setup_id, side, confidence, exchange_ts, features=None, stop_plan: StopPlan | None = None) → PreTradeContext` — additive `stop_plan` kwarg. When provided, sets real `ctx.stop_loss = stop_plan.stop_px` and `ctx.exit_rules.invalidation_price = stop_plan.stop_px` (raises `_is_filled_stop_loss` + `_is_filled_exit_rules` → completeness +2). When `None`, returns the Phase-1 placeholder context unchanged (backward-compatible). Imports `StopPlan` from `exits.stop_engine` under `TYPE_CHECKING` (one-way; no cycle). Story 04 adds `target_plan` the same way. NOTE: no production caller passes `stop_plan` yet — Snag #36 (`stop_loss=0.0` at runtime) stays open until Story 06 wires it.

## src/storage/journal_repo.py — anti-churn attribution filter + clear  [2026-06-09 — mean-reversion churn fix]
- `DEFAULT_CHURN_MIN_HOLD_SEC = 30.0` (module constant; mirrors the executor `min_hold_sec`) + `_attribution_where(since_ts, min_hold_sec) → (where_sql, params)` (private shared filter builder for the expectancy queries).
- `get_expectancy_by_setup(db, since_ts=None, min_hold_sec=None) → list[dict]` / `get_expectancy_by_regime(db, since_ts=None, min_hold_sec=None) → list[dict]` — additive `min_hold_sec` kwarg. When set, excludes sub-floor `reversal_signal` churn (`NOT (exit_reason='reversal_signal' AND time_in_trade_sec < min_hold_sec)`); a no-op on clean post-fix data. Default `None` = unfiltered (back-compat). Raw `get_journal_entries` is NEVER filtered — it is the audit trail. `journal_service.get_summary` passes the constant so `/hl/journal/summary` is churn-clean.
- `clear_all_hl_journal(db) → int` — DELETE all `hl_trade_journal` rows, commits, returns rowcount (mirrors `hl_fills_repo.clear_all_hl_fills`). Wired into `scripts/clean_hl_paper_state.py` so a paper reset clears fills AND journal.

## src/agents/hl_executor_agent.py — anti-churn entry guard  [2026-06-09 — mean-reversion churn fix]
- `_churn_skip_reason(signal) → str | None` — `"same_side"` (re-fire matching the open position — always suppressed), `"min_hold"` (opposite-side reversal while `time.time() - pos.filled_ts < min_hold_sec`), `"entry_cooldown"` (re-entry within `entry_cooldown_sec` of the symbol's last exit, when > 0), or `None`. Called at the top of the `_consume_and_execute` entry loop BEFORE the fill. A suppressed signal does `continue` WITHOUT `record_reject` (intentional skip — never trips the circuit breaker) and increments `churn_suppressed_total` on `hl:monitoring:metrics`. Protective stop/target/flatten exits (`_close_position`) are NEVER gated. New risk knobs `min_hold_sec` (default 30) + `entry_cooldown_sec` (default 0 = off) in BOTH `DEFAULT_HL_RISK_CONFIG` and run_hl's local `_DEFAULT_RISK_CONFIG`.

## src/strategy/regimes.py — is_trend ADX-only  [2026-06-10 — HL stop/regime bug cluster]
- `RegimeFilter.is_trend(features) → bool` — now `adx_1m > adx_trend_min` ALONE (dropped the `_prev_ema20_15m` rising-15m-EMA-slope requirement, which read 0 on ~14/15 classifier cycles → every trend mislabelled RANGE → tight k=1.5 stop). Signature unchanged; warmup guard `adx_1m is None → False` intact. `is_range`/`volatility_lockout` unchanged. Single chokepoint: feeds the live `hl:regime:current:{symbol}` key (via `RegimeClassifier`), `stop_engine` k-selection, and `trend`/`mean_reversion` entry gating — so trend_continuation fires more and mean_reversion less during real trends.

## src/exits/stop_engine.py — min_atr_pct stop-distance floor  [2026-06-10 — HL stop/regime bug cluster]
- `compute_stop_plan(...)` floors the ATR distance: effective distance = `max(k·atr, entry_px · min_atr_pct)` (`_floor_atr_distance` helper; `min_atr_pct` config key, default `_DEFAULT_MIN_ATR_PCT = 0.0010` = 10 bps of entry). Stops a warmup/too-fine `atr_1m` (~0.18 pt) from landing inside the noise band. The `atr None/≤0 → None` warmup guard is unchanged (the floor never resurrects a no-plan case). Knob added under `hyperliquid.exits.stop_engine` in `defaults.yaml`.

## src/agents/hl_executor_agent.py — Chandelier trail (TRAILING now ratchets)  [2026-06-10 — HL stop/regime bug cluster]
- `_OpenPosition.peak_mark_px: float` — favorable extreme since entry (seeded at `entry_px`; LONG max, SHORT min), updated every manage cycle by `_update_peak_mark(pos, mark)`.
- `_maybe_advance_trail(pos)` — wired into `_manage_one` after `_maybe_move_breakeven`; active only when `lifecycle == TRAILING`. Recomputes `chandelier_level(peak_mark_px, atr, k_trail, side)` each cycle and ratchets `stop_loss_px` ONLY when more favorable (`_is_more_favorable_stop`: higher LONG / lower SHORT) — never widens, never crosses back through breakeven. On advance: `_replace_stop` + `_update_trade_log_lifecycle`. `_read_atr_for_trail(symbol)` reads the live ATR from `hl:features` using the stop engine's `atr_key`; missing/≤0 ATR ⇒ no advance, no crash. `k_trail` (default 3.0) from `target_planner_config()`; trail `atr_key` from `stop_engine_config()`. Fixes "TRAILING parked at breakeven" (open profit unprotected).

## src/learner/evaluation/ — champion/challenger shadow evaluation  [2026-06-10 — Story 243]
Pure comparison + significance + a storage adapter. The challenger never reaches the executor; promotion writes the champion through the Story 242 provenance path. Off unless `learning.challenger_enabled`.
- `ShadowSample(opportunity_id, market_id, regime, setup_id, ts, champion_id, challenger_id, champion_decision, champion_confidence, challenger_decision, challenger_confidence, outcome, pnl_pct, comparison)` — frozen dataclass; `to_dict`/`from_dict`. Comparison constants `COMPARISON_CHALLENGER_BETTER|CHAMPION_BETTER|TIE`.
- `WeightDecision(decision, confidence, direction)`; `decide(weights, ta_signal, narrative_signal, min_confidence_threshold) → WeightDecision` (reuses `executor.fusion.fuse_signal`); `compare_pair(champion, challenger, pnl_pct) → str` (realized-score win/loss agreement).
- `paired_sign_test(challenger_wins, champion_wins) → float` (one-sided exact-binomial p over discordant pairs); `evaluate_promotion(samples, *, min_samples, alpha, challenger_id="", regime=None) → PromotionDecision` (action ∈ promote|discard|await_more_samples; PnL is evidence only).
- `PromotionDecision(promote, action, reason, n_samples, n_discordant, challenger_wins, champion_wins, ties, p_value, alpha, champion_mean_pnl, challenger_mean_pnl, challenger_id, regime, window_first_ts, window_last_ts)` → `to_dict`.
- `ActiveChallenger(challenger_id, weights, champion_weights, regime, staged_after_ts, staged_after_trade_id, staged_at, champion_id, provenance, sampled_opportunity_ids)` → `to_json`/`from_json`.
- `ChallengerStore(redis_ops, storage_db=None, max_evaluations=500)` — `stage_challenger(active)`, `get_active_challenger() → ActiveChallenger|None`, `clear_challenger()`, `record_sample(active, sample, now) → bool` (idempotent on `(challenger_id, opportunity_id)`), `get_samples(challenger_id) → list[ShadowSample]` (SQLite first, Redis fallback), `record_decision(decision, entry_type, now)`. Entry types `ENTRY_SAMPLE|ENTRY_PROMOTION|ENTRY_REJECTION`. SQLite tables `challenger_shadow_samples` (UNIQUE(challenger_id, opportunity_id)) + `challenger_decisions`.

## src/learner/gating.py — drift/regime gate on learner adaptation  [2026-06-10 — Story 244]
Pure guard evaluated before any weight mutation. Pause (keep weights) or revert (Story 242 path). Fail-safe: present-but-malformed regime payload always pauses; absent key proceeds (legacy aggregate path). Never touches deterministic risk/kill/stale paths.
- `GateState(status, reason, regime, drift_score, action, ref_regime=None, ref_atr_pct=None, ts=0.0)` — `is_blocking` property; `to_json`/`from_json`. status ∈ `ok|pause|revert`.
- `evaluate_gate(raw_regime: str|None, reference: GateState|None, config) → GateState` — checks (in order) malformed→pause, low confidence (`gate_min_regime_confidence`), regime change (`gate_pause_on_regime_change`), within-regime atr drift (`gate_drift_atr_pct_threshold`); else ok and advances the reference. Action from `gate_action` (pause|revert).

## src/learner/live_cutover.py — read-only paper→live preflight  [2026-06-10 — Story 244]
Never flips `paper_mode`, never places an order. Refuses unless Story 243 promotion evidence exists and safety state is clean.
- `CutoverCheck(name, passed, detail, required=True)` → `to_dict`; `CutoverPreflight(cleared, checks, blockers, ts)` → `to_dict`.
- `evaluate_live_cutover_preflight(redis_ops, config, storage_db=None, *, now) → CutoverPreflight` — required checks: `challenger_promotion_evidence`, `data_not_stale`, `hl_kill_switch_clear`, `hl_circuit_breaker_clear`, `no_stale_paper_approval` (no `risk:portfolio` approved + no open `paper:position:*`), `min_size_configured`; informational `paper_mode_currently_on`.

## src/agents/learner_agent.py — challenger + gate wiring  [2026-06-10 — Stories 243/244]
- `MetaLearnerAgent.run_cycle()` order: frozen-check → circuit-breaker revert (deterministic) → `_adaptation_gated(...)` (Story 244; pause/revert + writes `learner:gate:state`) → `compute_weight_update` → Story 243 challenger branch when `challenger_enabled` (stage/sample/promote, returns) else the existing direct write. `self._challenger_store: ChallengerStore` built in `__init__`.

## src/dashboard_api/routes/learner.py — gate + preflight visibility  [2026-06-10 — Story 244]
- `GET /api/learner/gate → dict` — parsed `learner:gate:state` (or `{status: unknown}`).
- `GET /api/learner/cutover/preflight → dict` — read-only `CutoverPreflight.to_dict()`.

## src/redis_layer/keys.py — challenger + gate keys  [2026-06-10 — Stories 243/244]
- `learner_challenger_current() → "learner:challenger:current"` (string/JSON), `learner_challenger_evaluations() → "learner:challenger:evaluations"` (list), `learner_gate_state() → "learner:gate:state"` (string/JSON). All in `KEY_REGISTRY` (count 55→58).

## src/domain/manual_intent.py — operator manual-intent contract  [2026-06-11 — Terminal Slice C]
- `ManualIntentAction(str, Enum)` — `CLOSE|PARTIAL_CLOSE|STOP_BREAKEVEN|ADJUST_STOP|ADJUST_TARGET`.
- `ManualIntent(intent_id, action: ManualIntentAction, pct=0.0, stop_px=0.0, target_px=0.0, ts_ms=0)` — frozen dataclass.
- `parse_manual_intent(fields: dict[str,str]) → ManualIntent | None` — None on malformed (missing intent_id/unknown action/bad floats); never raises.

## src/risk/hl_manual_intent_gate.py — HLRiskLimits-backed intent gate  [2026-06-11 — Terminal Slice C]
- `validate_manual_intent(intent, *, side: Side|None, current_stop_px, mark_px, candidate_stop_px, halted, widen_allowed, limits: HLRiskLimits, realized_pnl_usd, capital_usd) → RiskDecision` — close/partial/tighten approved unconditionally (incl. halted); stop WIDEN needs widen_allowed AND not-halted AND `check_daily_loss` pass; stop/target crossing the mark rejected (`stop_crosses_mark`/`target_crosses_mark`); pct ∈ (0,1) for partial; `side=None → "no_position"`, `mark_px=None → "mark_unavailable"`. Never raises (`gate_error` fallback).

## src/agents/hl_executor_agent.py — manual-intent consumer + partial close  [2026-06-11 — Terminal Slice C]
- `_consume_manual_intents()` — called in `run_cycle` between `_consume_and_execute` and `_manage_active_trades`, NOT kill-switch-gated (close-during-halt). Per symbol: cursor-seeded stream read (backlog-skip in `_initialize` via `_seed_intent_cursor`), parse → gate → `_apply_intent` → `_write_intent_ack(symbol, intent_id, action, status, reason)` (last-wins hash).
- `partial_close(symbol, pct) → bool` — PUBLIC primitive: realizes PnL on the closed fraction (`_signed_pnl(pos, exit_px, size)`), reduces `pos.size`, `_replace_stop`, writes additive `partial_exit_*`/`remaining_size` trade-log fact via `_write_partial_exit_fact`. Preserves ACTIVE/TRAILING (never PARTIAL_EXIT). False on no position / pct outside (0,1) / no mark.
- `_maybe_move_breakeven` is now tighten-only (skips the BE assignment when the current stop is already more favorable; still transitions to TRAILING).
- Risk knob `manual_stop_widen_allowed` (default False) in BOTH `DEFAULT_HL_RISK_CONFIG` and run_hl's `_DEFAULT_RISK_CONFIG`.

## src/redis_layer/keys.py — manual-intent keys  [2026-06-11 — Terminal Slice C]
- `hl_manual_intent(symbol) → "hl:manual_intent:{symbol}"` (stream), `hl_manual_intent_ack(symbol) → "hl:manual_intent_ack:{symbol}"` (hash). `KEY_REGISTRY` 58→60.

## src/dashboard_api — intent routes + models + service  [2026-06-11 — Terminal Slice C]
- `POST /api/hl/positions/{symbol}/close → HLIntentHandle` · `…/close-partial {pct ∈ (0,1]}` (pct=1 → close action) · `…/stop {breakeven|stopPx}` · `…/target {targetPx ≥ 0; 0=clear}` — each writes ONE stream intent, returns pending handle. `GET …/intent-ack → HLIntentAck` (status pending|applied|rejected|none).
- Models `hl_intent_models.py`: `HLPartialCloseRequest`, `HLStopIntentRequest` (breakeven XOR stopPx), `HLTargetIntentRequest`, `HLIntentHandle`, `HLIntentAck` — Zod lockstep `hlIntentHandleSchema`/`hlIntentAckSchema`.
- Service `services/hl/manual_intents.py`: `submit_intent(ops, symbol, action, now_ms, *, pct, stop_px, target_px) → dict`, `read_ack(ops, symbol) → dict`. Never touches `manual_orders` (fake book).
- `scan_trade_logs` additionally projects `partialExitPct/Size/Px/Ts`, `partialRealizedR`; `event_log` emits a `pexit-{tradeId}-{ts}` exit event (reasonCode `exit.manual`) per partial fact.
- `domain.decision_vocabulary._EXIT_REASON_TO_CODE` += `"manual_close" → EXIT_MANUAL`.

## frontend — manual-intent UI  [2026-06-11 — Terminal Slice C]
- `useManualIntents(symbol, refreshSnapshot) → {handlers: {close, closePartial(pct), stopBreakeven, adjustStop(px), adjustTarget(px)}, toast: IntentToast|null, pending, dismissToast}` — dispatch + ack-poll (8×500ms).
- API fns (`api/hyperliquid.ts`): `closeHLPosition`, `closeHLPositionPartial`, `setHLStopBreakeven`, `adjustHLStop`, `adjustHLTarget`, `getHLIntentAck`.
- Dumb comps: `ClosePctSelector` (25/50/75 + free % + size/$ preview → onClosePct(fraction)), `ActionRow` (Stop→BE + stop/target PriceEdit), `ToastAck`. `PositionCommandCenter` props now `{intents, intentPending, toast, onDismissToast}`; `useOrderTicket.closePosition` DELETED (fake-book close path removed).

## frontend/components/hyperliquid — Terminal Phase 4 Shell  [2026-06-11 — Phase 4]
- `SystemRibbon({systemStatus: HLSystemStatus|null, connection, resetState, onResetHalt})` — renders null when nominal; shows halt/paused/degraded ribbon with optional Reset button
- `PositionPill({position: HLPositionState, isSelected: boolean, onClick()})` — symbol+side+rMultiple pill chip for footer + dock
- `FooterStatusBar({account: HLAccountState|null, market: HLMarketState|null, positionsBySymbol: Record<string,HLPositionState>, selectedSymbol: string, connection, onSymbolSelect(symbol)})` — footer: connection·equity·dayPnL/cap·heatR/maxR·spread·pills
- `EntryReadinessCard({signals: HLSignalSummary|null, className?: string})` — flat-state right rail: regime/setup/confidence/age/spread/lastRejectReason
- `EventRow({event: HLEventLogEntry})` — event row with kind Badge (title=reasonCode) + title + detail
- `DecisionRow({event: HLEventLogEntry})` — exit-decision row; reasonCode badge with _shortLabel() extraction
- `PositionsRow({position: HLPositionState, isSelected: boolean, onSelect(symbol), nowMs: number})` — dock table row: SYM·SIDE·SIZE·ENTRY·MARK·uPnL(R)·STOP→·TP→·STATE·AGE; role="row", aria-selected
- `TerminalDock({positionsBySymbol: Record<string,HLPositionState>, eventLog: HLEventLogEntry[], selectedSymbol: string, onSymbolSelect(symbol), nowMs: number, className?: string})` — PillTabs dock: Positions·Events·Decisions; Decisions filters kind==='exit'

## frontend/stores/hyperliquid — Terminal Phase 4 additions  [2026-06-11 — Phase 4]
- `AccountStore.positionsBySymbol: Record<string, HLPositionState>` — multi-symbol position map; populated by mergePosition on each snapshot
- `AccountStore.mergePosition(symbol: string, position: HLPositionState | null): void` — sets or deletes symbol entry; called from applyHyperliquidSnapshot
- `SessionStore.mobilePanel: 'chart' | 'position' | 'activity'` — updated from legacy 6-panel enum to 3 groups

## src/dashboard_api/models/hl_terminal_models.py — Phase 4 M0 additions  [2026-06-11 — Phase 4]
- `HLSystemStatus.paused: bool = False` — new field; reads `hl:executor:paused` in build_system_status()
- `HLSignalSummary.lastRejectReason: str | None = None` — from hl:risk:feedback:{symbol}
- `HLSignalSummary.lastRejectConfidence: float | None = None`
- `HLSignalSummary.lastRejectTsMs: int | None = None`

## src/dashboard_api/services/hl/snapshot_views.py — Phase 4 M0  [2026-06-11 — Phase 4]
- `account(symbol, position, system_status, trades, realized_pnl: float = 0.0) → dict` — updated signature; equity = 10_000 + realized_pnl; realized passed from build_snapshot reading hl:executor:realized_pnl

## src/dashboard_api/models/hl_terminal_models.py — fix: HLEventLogEntry.symbol  [2026-06-11]
- `HLEventLogEntry.symbol: str` — added (was missing; Pydantic was silently stripping the field that all builder functions already wrote into their raw dicts, causing Zod to reject every snapshot tick)

## src/dashboard_api/services/hl/position_metrics.py — TP ladder forwarding  [2026-06-12 — Fix: TP ladder visibility]
- `managed_fields(...) → dict` — now includes 4 new keys: `tpTargetsPx: list[float]`, `tpFractions: list[float]`, `tranchesFilled: int`, `runnerFraction: float|None`; reads from executor record fields `tp_targets_px`, `tp_fractions`, `tranches_filled`, `runner_fraction`. `targetPx` remains null when `target_px=0.0` (runner mode); the ladder fields carry the full plan independently.

## frontend/schemas/hyperliquid.ts — hlPositionStateSchema TP fields  [2026-06-12 — Fix: TP ladder visibility]
- `hlPositionStateSchema` += `tpTargetsPx: z.array(z.number()).nullish()`, `tpFractions: z.array(z.number()).nullish()`, `tranchesFilled: z.number().nullish()`, `runnerFraction: z.number().nullish()` — all nullish for flat/legacy snapshot compatibility.

## frontend/components/hyperliquid/positionLadder.ts — LadderRungModel additions  [2026-06-12 — Fix: TP ladder visibility]
- `LadderRungModel` += `isFilled?: boolean` (TP tranche that has already fired — rendered greyed/checkedmark), `isRunner?: boolean` (all TPs exhausted, runner mode active — rendered as RUNNER chip on mark rung)
- `buildLadderRungs(position)` — now renders per-tranche rungs from `tpTargetsPx` (labels `TP1`/`TP2`/… or `Target` for single TP); sets `isRunner: true` on mark when `tranchesFilled >= targets.length && runnerFraction > 0`

## src/dashboard_api/services/hl/positions.py — all-symbols read  [2026-06-12 — Fix: positions panel lazy load]
- `load_all_open_positions(ops: RedisOperations | None) → dict[str, dict[str, Any]]` — reads `hl:executor:positions` and returns ALL symbol records; empty dict when ops=None or Redis flat

## src/dashboard_api/models/hl_terminal_models.py — HLSnapshotResponse.allPositions  [2026-06-12 — Fix: positions panel lazy load]
- `HLSnapshotResponse.allPositions: dict[str, HLPositionState] = {}` — full cross-symbol position map in every snapshot; empty when flat

## frontend/schemas/hyperliquid.ts — allPositions field  [2026-06-12 — Fix: positions panel lazy load]
- `hlSnapshotResponseSchema` += `allPositions: z.record(z.string(), hlPositionStateSchema).optional()` — full position map; optional for backward compat

## frontend/stores/hyperliquid.ts — applyHyperliquidSnapshot authoritative replace  [2026-06-12 — Fix: positions panel lazy load]
- `applyHyperliquidSnapshot` — when `snapshot.allPositions` is present, replaces `positionsBySymbol` entirely (authoritative eviction of closed positions); falls back to `mergePosition` for snapshots without the field (legacy compat)

## src/storage/journal_repo.py — M2.1 scorecard queries  [2026-06-14 — North Star M2]
- `_attribution_where(since_ts, min_hold_sec, variant=None) → tuple[str, tuple]` — shared WHERE builder, now variant-aware (`'live'` paper arm / `'shadow_trail'` / `None` = both); churn filter intact
- `get_scorecard_rows(db, since_ts=None, min_hold_sec=None, variant="live") → list[dict]` — per (setup_id, regime) 4-pillar aggregation: avg_risk_pct, avg_risk_usd, win_rate, avg_win_R, avg_loss_R, count, equity/avg realized_R, avg_mae/mfe_R; `GROUP BY setup_id, regime` (close-time regime — fork B)
- `get_trade_series_by_setup_regime(db, since_ts=None, min_hold_sec=None, variant="live") → dict[tuple[str|None,str|None], list[float]]` — ordered realized_R series per (setup_id, regime), oldest exit first, for off-path sharpe/sortino/maxdd

## src/dashboard_api/services/hl/scorecard_service.py — M2.1 (new)  [2026-06-14 — North Star M2]
- `sharpe(series: list[float]) → float` — mean/stdev of R series; 0.0 if N<2
- `sortino(series: list[float]) → float` — mean/downside-stdev; 0.0 if N<2
- `max_drawdown(series: list[float]) → float` — max drawdown of cumulative-R curve (≥0, in R)
- `risk_score(*, win_rate: float, rr_ratio: float, maxdd: float, count: int) → float` — pure 0..100 score
- `risk_band(score: float) → str` — 3-band classification (safe/moderate/elevated)
- `get_scorecard(db: DatabaseManager|None, since_ts=None, variant="live") → ScorecardResponse` — orchestrates rows + ComputedMetrics; variant ∈ {live, shadow_trail, all} (`all` → no SQL filter); fail-safe empty on db None / query error

## src/dashboard_api/models/hl_journal_models.py — M2.1  [2026-06-14 — North Star M2]
- `ScorecardRow(BaseModel)` — setup_id, regime, avg_risk_pct, avg_risk_usd, win_rate, avg_win_R, avg_loss_R, rr_ratio, avg_mae_R, avg_mfe_R, count, equity_R, avg_realized_R, sharpe, sortino, maxdd, risk_score (snake_case, 1:1 SQLite)
- `ScorecardResponse(BaseModel)` — rows: list[ScorecardRow], total_trades: int, since_ts: int|None, variant: str
- `RegimeExpectancy` += `win_rate: float` (additive, default 0.0)

## src/dashboard_api/routes/hyperliquid.py — M2.1  [2026-06-14 — North Star M2]
- `GET /hl/scorecard?since_ts=&variant=live → ScorecardResponse` — `since_ts` ≥ 0, `variant` ∈ {live, shadow_trail, all}; thin handler → `scorecard_service.get_scorecard(fills.get_hl_db(), …)`; fail-safe HTTP 200 empty

## src/strategy/base.py — M2.3 condition diagnostics  [2026-06-14 — North Star M2]
- `ConditionStatus(name: str, computed: float|None, target: float|None, met: bool)` — dataclass; one entry-condition leaf. `target` MUST be the live strategy instance attribute (e.g. `self._imbalance_min`), never a literal
- `Signal.entry_conditions: list[ConditionStatus] | None = None` — per-condition diagnostic; omitted when None
- `publish_signal(...)` — serializes `entry_conditions` as one `json.dumps` into the `hl:signals` stream field when present (critical-path safe: built from local vars, no new Redis reads, cannot raise); field absent when None (back-compat)

## src/dashboard_api/services/hl/terminal.py — M2.3  [2026-06-14 — North Star M2]
- `_latest_signal(...)` — now emits `entryConditions` parsed from the stream `entry_conditions` JSON via `_parse_entry_conditions(raw) → list[dict]|None` (malformed → `[]`, absent → None)

## src/dashboard_api/models/hl_terminal_models.py — M2.3  [2026-06-14 — North Star M2]
- `HLConditionCheck(BaseModel)` — name: str, computed: float|None, target: float|None, met: bool
- `HLSignalSummary.entryConditions: list[HLConditionCheck] | None = None` — flows through `/hl/bootstrap` + SSE snapshot automatically

## frontend/api/hyperliquid.ts — M2.2  [2026-06-14 — North Star M2]
- `getHLScorecard(sinceTs?: number) → Promise<HLScorecardResponse>` — `apiGet('/hl/scorecard', hlScorecardResponseSchema)`, optional `since_ts` query

## frontend/hooks/useHLScorecard.ts — M2.2  [2026-06-14 — North Star M2]
- `useHLScorecard(sinceTs?: number) → { data, error, loading }` — ~30s poll wrapper over `getHLScorecard` (mirrors `useMetrics`)

## frontend/schemas/hyperliquid.ts — M2.2 / M2.3-UI  [2026-06-14 — North Star M2]
- `hlScorecardRowSchema`, `hlScorecardResponseSchema` — mirror Pydantic ScorecardRow/ScorecardResponse (snake_case)
- `hlConditionCheckSchema` + `hlSignalSummarySchema.entryConditions: z.array(hlConditionCheckSchema).nullish()` (backward-compatible)

## frontend/components/hyperliquid/StrategyLeaderboardPanel.tsx — M2.2 (new)  [2026-06-14 — North Star M2]
- `StrategyLeaderboardPanel({data, loading, error, className?})` — RANK/EQUITY/RETURN%/SHARPE/MAXDD leaderboard; sortable (default `equity_R`); per-regime filter; empty/loading/error states
- `colorForStrategy(setupId: string) → string` — deterministic hash(setup_id) → hue; same id → same colour across renders

## frontend/components/hyperliquid/PortfolioStatsRibbon.tsx — M2.4 (new)  [2026-06-14 — North Star M2]
- `PortfolioStatsRibbon({systemStatus, netPnlUsd, className?})` — always-rendered (not null-on-nominal, unlike `SystemRibbon`); hero P&L + 0..100 session risk score in 3-band colour via internal `computeSessionRiskScore`

## src/risk/hl_edge_vs_cost.py  [2026-06-15 — edge-vs-cost gate]
- `edge_vs_cost_reason(target_plan, entry_px: float, config: dict) → str | None` — returns "edge_below_cost" when size-weighted TP distance < min_ratio × round_trip_bps; None on disabled / no target_plan / degenerate entry_px (fail-open)

## src/agents/hl_executor_agent.py — funding pnl  [2026-06-15 — funding in paper P&L]
- `compute_paper_funding_usd(side_raw, size, entry_px, funding_rate, hold_seconds) → float` — module-level; LONG pays (negative) when rate > 0; prorates by hold_seconds / _FUNDING_INTERVAL_HOURS (8.0); fail-open 0.0 on None/zero rate or hold ≤ 0

## src/execution/paper_sim.py — maker fill model  [2026-06-15 — maker execution spike]
- `check_maker_fill(order, limit_px, mark_px, placed_at, max_wait_sec, now) → PaperFillResult` — resting limit fills when mark crosses within max_wait_sec; expires as reject_reason="maker_expired"; slippage_bps=0.0 on fill; PaperFillResult.liquidity_role: str added (default "taker")

## src/config/environment.py — dev/prod environment  [2026-06-15 — clock-tz fix Phase 1/3]
- `app_env() → str` — resolved environment "production" | "development" (default); reads APP_ENV, case-insensitive with prod/dev aliases, unknown → development (fail-safe)
- `is_production() → bool`
- `is_development() → bool`

## src/config/app_timezone.py — display timezone (single source of truth)  [2026-06-15 — clock-tz fix Phase 1/3]
- `app_tz_name() → str` — APP_TZ env, default "Europe/Amsterdam"
- `display_tz() → ZoneInfo` — ZoneInfo for the configured display/trading-day zone (used only at the edges; storage stays UTC)
- `now_display() → datetime` — aware `now()` in the display zone
- `tz_label(when: datetime | None = None) → str` — DST-aware abbrev ("CEST"/"CET"/"UTC"); attaches display tz to a naive input

## src/strategy/confidence.py — dynamic confidence model (new)  [2026-06-15 — HL trade analysis REC 3]
- `excess_strength(value: float, threshold: float, *, span: float) → float` — normalized strength of value above threshold: 0.0 at threshold, →1.0 a span beyond (saturating); ≤threshold or span≤0 → 0.0
- `blend_confidence(components: Iterable[float], *, floor: float, ceiling: float) → float` — mean of clamped [0,1] components positions the result in [floor, ceiling]; empty → floor; ceiling clamped ≥ floor

## src/strategy/conditions.py — run-length helper  [2026-06-15 — HL trade analysis REC 3]
- `trailing_run_length(values: list[float | None], *, direction: str) → int` — length of the most-recent monotonic run ("up"/"down") from the latest print backward; None entries skipped. `consecutive_in_direction` now delegates to it (behavior unchanged)

## src/risk/hl_edge_vs_cost.py — RECALIBRATED  [2026-06-15 — HL trade analysis REC 1]
- `edge_vs_cost_reason(target_plan, entry_px, config)` (signature unchanged) now measures the distance to **TP1** (`targets_px[0]` / `net_target_1_px`), NOT the size-weighted ladder mean — most exits land at/below TP1. Config default `edge_vs_cost_round_trip_bps` 5.0→12.0 (both config dicts) → 24-bip TP1 floor at ratio 2.0

## src/agents/hl_executor_agent.py — runner-only trail  [2026-06-15 — HL trade analysis REC 2]
- `_OpenPosition.runner_trailing: bool = False` — set once the runner trail advances; published + rehydrated
- New exit_reason **`runner_trail_stop`** (in `hl_trade_journal` / `report_shadow_ab.py` exit mix) — a ratchet runner stopped out by its Chandelier trail (vs `ratchet_stop` for a priced-rung stop). Config flag `runner_trail_enabled` (default True)

## scripts/replay_edge_gate.py — offline edge-gate replay (new)  [2026-06-15 — HL trade analysis §4/§8]
- `tp1_bps(row: dict) → float | None` · `rr_ratio(row: dict) → float | None` — per-fill TP1 distance (bps) / reward:risk; None when unmeasurable
- `passes_gate(row: dict, scenario: Scenario) → bool` — keep when row clears the scenario's tp1/rr/drop_setups filters
- `summarize(rows) → Summary(n, gross_usd, fees_usd, net_usd, avg_net_usd)` · `run_scenarios(rows, scenarios) → list[(Scenario, Summary)]` · `by_setup(rows) → dict[str, Summary]`
- `summary_row(rows, floor_bps: float, run_at: str) → dict` + `append_csv(path, row)` — one daily-trend row (used by the VPS `hl-edge-gate-replay.timer`); `shipped_floor_bps() → float` reads the live gate floor from config

## src/strategy/plugins/v_reversal.py — bar-close accumulation  [2026-06-16 — snag #51]
- `VReversalStrategy(config)` constructor signature unchanged; now samples one close per BAR window, not per WS tick. New config knob `v_reversal_bar_interval_ms` (default 60_000 = M1) floors `updated_ts_ms` to a bucket; `mark_px` is appended only on a strictly-later bucket (first tick of each new bar; `<=`-guard skips intra-bar repeats + backward clock/NTP steps). `_detect_v`/`_monotonic` unchanged. Warmup is now ~7 bars (~7 min) post-restart.

## Phase 0 — risk-based sizing keystone (HL structural-R)  [2026-06-17]

### risk/hl_sizing.py — max_leverage notional cap
- `compute_size_from_stop(signal, capital_usd, stop_distance, config)` signature unchanged; now recognizes a new config key **`max_leverage`** (per-trade notional cap as a MULTIPLE of capital, e.g. 3.0 = 3x). When present and > 0 it supersedes `max_position_pct` (the fraction-of-capital cap). Callers without `max_leverage` (Polymarket/Kelly) are unchanged.
- internal: `_notional_cap_pct(config) → float` (replaces `_max_position_pct`) — returns `max_leverage` when > 0, else `max_position_pct` (default 0.003).

### config/defaults.yaml — hyperliquid.exits.sizing (HL-isolated; surfaced via HyperliquidConfig.sizing_config())
- new keys: `risk_per_trade_pct: 0.01` (1% risk, DoopieCash standard) + `max_leverage: 3.0`. NOT in shared `risk.*` (the loader validator caps that at <=1x leverage; Polymarket also reads it).

### agents/hl_risk_agent.py — Phase 0 sizing wiring
- `_max_leverage() → float` (new) — reads `max_leverage` from `config.hyperliquid.sizing_config()` (default 3.0); single source for both the sizer's internal cap and the `_apply_strategy_weight` clamp.
- `_sizing_config(stop_plan) → dict` — now sources `risk_per_trade_pct`/`max_leverage` from the HL sizing config (NOT `config.risk.*`); `setdefault`s the documented HL defaults (`_DEFAULT_HL_RISK_PER_TRADE_PCT=0.01`, `_DEFAULT_HL_MAX_LEVERAGE=3.0`).
- `_apply_strategy_weight(base_size, entry_px, strategy_weight) → float` — clamp ceiling now `capital * max_leverage / entry_px` (was `config.risk.max_position_pct`).

### HL risk-config dicts — re-cohered cap stack (DEFAULT_HL_RISK_CONFIG + scripts/run_hl.py _DEFAULT_RISK_CONFIG)
- `max_position_pct: 3.0` (was 0.05) — HLRiskLimits.check_position_size per-trade backstop, now a leverage multiple.
- `max_total_exposure_pct: 6.0` (was 0.20) — HLRiskLimits.check_exposure backstop (~2 concurrent 3x positions).

### scripts/replay_edge_gate.py — R-space instrumentation  [2026-06-17]
- `stop_bps(row) → float | None` — fill→stop distance in bps (the R-space denominator)
- `risk_usd(row) → float | None` — initial $ risk = stop_distance_price * |size|
- `gross_R(row) → float | None` — realized GROSS pnl in R = gross_pnl_usd / risk_usd
- `fee_R(row, round_trip_bps) → float | None` — round_trip_bps / stop_bps (fee drag in R; size-independent)
- `net_R(row, round_trip_bps) → float | None` — gross_R − fee_R (modeled net R at an assumed round-trip cost)
- `summarize_r(rows, round_trip_bps) → RSummary(n, net_usd, mean_gross_R, mean_fee_R, mean_net_R)` — kept-set $ + R side-by-side
- `by_rr_bucket(rows, round_trip_bps) → dict[str, RSummary]` — group by planned rr_ratio bucket
- `widen_stop_row(row, min_stop_bps=30.0) → dict` — copy with stop widened to >= min_stop_bps (Phase 2-3 what-if; does NOT re-simulate outcome)
- `Scenario` new fields: `min_net_r: float | None`, `round_trip_bps: float = 5.0`; `passes_gate` now also applies the net_R filter. `default_scenarios` adds `net_R >= 0.5 @5/12/15 bps`.

## src/dashboard_api/auth.py — JWT utilities  [2026-06-17]
- `create_access_token(data: dict, expires_delta: timedelta | None = None) → str`
- `verify_token(token: str) → dict`  — raises HTTPException(401) on invalid/expired
- `jwt_required(token: str = Depends(_oauth2_scheme)) → dict`  — FastAPI dependency

## src/dashboard_api/routes/auth.py — Login endpoint  [2026-06-17]
- `POST /api/auth/login`  body: `application/x-www-form-urlencoded {username, password}` → `{access_token: str, token_type: "bearer"}`  · 401 on wrong creds

## frontend/stores/authStore.ts — Zustand auth store  [2026-06-17]
- `useAuthStore` — `{ token: string | null, setToken(t: string): void, clearToken(): void }`; persists token to `localStorage['dashboard_token']`

## frontend/api/auth.ts — Login helper  [2026-06-17]
- `login(username: string, password: string) → Promise<{access_token: string}>`  — form-encoded POST to `/api/auth/login`

## src/dashboard_api/models/hl_account_models.py — HLPositionState TP ladder  [2026-06-18]
- `HLPositionState` gains 4 optional wire fields (surfaced on `GET /api/hl/account` → `position`): `tpTargetsPx: list[float] | None`, `tpFractions: list[float] | None`, `tranchesFilled: int | None`, `runnerFraction: float | None`. `managed_fields()` already emitted them; declaring them stops Pydantic `model_validate()` from silently stripping them so the terminal renders the full scale-out ladder (TP1…TPn + runner), not just TP1.

## src/risk/hl_halt_reset.py — unified HL halt reset  [2026-06-19]
- `reset_hl_trading_halt(ops: RedisOperations) → None` — single source of truth shared by `scripts/reset_hl_trading_halt.py` and the `POST /api/hl/reset-halt` route. Clears ALL halt latches: kill switch + reason (`HLKillSwitch.deactivate`), circuit-breaker state (`HLCircuitBreaker.reset`), the session-drawdown pause `hl:executor:paused`, and `hl:executor:session_baseline` (dropped so the next fill re-baselines at current equity instead of instantly re-pausing). Before this, the session-drawdown pause was set-only (auto-expires 00:00 UTC) and no reset path cleared it.
- `POST /api/hl/reset-halt` behavior CHANGE (signature unchanged): now also clears `hl:executor:paused` + baseline via the shared helper. Frontend `SystemRibbon` paused banner now renders the Reset button (`showReset: true`) wired to this endpoint.

---

## src/backtest/ — strategy backtest harness Phase 1 (Yahoo/OHLC)  [2026-06-22]

### backtest/data_source.py
- `BacktestDataSource(Protocol)` — `.events() -> Iterator[Candle | L2Book | OI]` (ascending `exchange_ts`)

### backtest/yahoo_source.py
- `YahooDataSource(symbol, start, end, interval="1d", *, base_ts_ms=1_577_836_800_000)` — `.events() -> Iterator[Candle]`; lazy `yfinance` import. Every Yahoo bar becomes one `Timeframe.M1` candle with synthetic uniform ts (`base + i*60_000`); non-zero default base so v_reversal's `if not ts` guard does not drop bar 0.
- `candles_from_frame(frame, symbol, *, base_ts_ms=0) -> list[Candle]` — pure yfinance-DataFrame -> Candle mapper (flattens MultiIndex columns, skips NaN rows, keeps ts monotonic).

### backtest/strategy_adapter.py
- `StrategyAdapter(setup_id, config)` — fresh registered-strategy instance per run (imports `strategy.plugins` for registration); `.on_bar(snapshot) -> Signal | None`; `.setup_id`.

### backtest/bar_exit_resolver.py
- `ExitContext(side, stop_px, target_px=None, stop_reason="stop_hit")` — frozen dataclass of a bar's active exit levels.
- `BarExit(exit_px, exit_reason)` — frozen dataclass; resolved fill.
- `resolve_bar_exit(ctx, bar: Candle) -> BarExit | None` — intrabar stop/TP on high/low; stop wins when both inside the bar; fills at the trigger price.

### backtest/journal_bridge.py
- `build_closed_trade(*, trade_id, symbol, side: Side, entry_px, exit_px, stop_px, entry_ts_ms, exit_ts_ms, capital_usd, risk_pct, mae_px, mfe_px, exit_reason, regime, setup_id, variant="bt_yahoo", n_exits=1) -> ClosedTrade` — `r_unit=abs(entry-stop)`, side-adjusted `realized_R`, clamped `mae_R<=0`/`mfe_R>=0`.
- `record_backtest_trade(db, trade: ClosedTrade) -> None` — INSERT OR IGNORE + commit.
- `DEFAULT_BACKTEST_VARIANT = "bt_yahoo"`.

### backtest/pipeline_backtester.py
- `default_backtest_config() -> dict` — price-action-mode preset (gates off; optional vetoes off; SPEC-009 stop/target/sizing defaults).
- `PipelineBacktester(*, config: dict, capital_usd: float, variant="bt_yahoo")`
  - `.run(strategy_id: str, source: BacktestDataSource, *, db: DatabaseManager | None = None) -> SimResult` — full pipeline replay (feature engine -> adapter -> no-trade-zone/volatile/stop/target/edge-vs-cost/sizing -> intrabar exit mgmt (breakeven/chandelier/bar-count time-stop) -> fees -> journal). Reuses `SimResult`/`ExecutionKPIs` from `backtest.simulator`.
  - `.closed_trades -> int` · `.total_r -> float`

### scripts/run_backtest.py
- CLI: `--strategy --source {yahoo} --symbols --start --end --interval --capital --variant --db --report`; prints trades/win-rate/expectancy/Sharpe/maxDD/total-R/net-P&L.

### strategy/base.py — shared microstructure-gate toggle
- `BaseStrategy.imbalance_confirms(imbalance: float | None, side: Side, imbalance_min: float) -> bool` — central l2_imbalance confirmation; gates-on byte-identical to prior inline checks (LONG confirms on `> min`, SHORT on `< -min`, None blocks), gates-off always passes.
- `BaseStrategy._require_microstructure_gates: bool` — from config `require_microstructure_gates` (default True = live).

### strategy/regimes.py — RegimeFilter gate toggle
- `RegimeFilter.volatility_lockout(features)` now returns False when `require_microstructure_gates=False` (price-action mode); live default applies both spread + ATR/oracle triggers unchanged.

---

## HL interval-aware stop cost floor + timeframe params  [2026-06-22]

### exits/stop_engine.py — cost floor + interval overlay (behavior change, signatures stable)
- `min_stop_distance(entry_px, config) -> float` — now returns `entry_px × max(min_atr_pct, min_stop_cost_mult × edge_vs_cost_round_trip_bps / 10_000)` and resolves the interval overlay internally. New config knobs (both fail-safe defaults preserve the prior bare-ATR floor): `min_stop_cost_mult` (default 0.0 = disabled; 3.0 in both live risk dicts), reuses `edge_vs_cost_round_trip_bps` (12.0). Interval keys: `bar_interval` (default/absent "1m" = no-op) + `stop_params_by_interval: {interval: {k_atr_*/min_atr_pct/atr_key overrides}}`. `compute_stop_plan` reads k/atr/floor through the same overlay; live 1m StopPlan byte-identical (golden test).

### strategy/timeframe_params.py — NEW (Timeframe Config Mapper)
- `resolve_timeframe_params(config, setup_id) -> dict` — pure; overlays `config["timeframe_params"][interval][setup_id]` onto the base config. Returns the input object unchanged (identity) for 1m/absent interval or any missing/malformed overlay; never mutates the base.

### strategy/plugins/abrupte_ontsnapping.py — ATR-fraction retest band + timeframe params
- `AbrupteOntsnappingStrategy.__init__(config)` resolves config through `resolve_timeframe_params` before reading thresholds. New config keys: `retest_band_bps_floor` (defaults to legacy `retest_band_bps`, 15.0) and `k_retest` (0.25). Retest band per bar = `max(retest_band_bps_floor, k_retest × atr_pct_bps)` where `atr_pct_bps = atr_1m / price × 10_000`.

### backtest/pipeline_backtester.py — interval threading (signature change)
- `default_backtest_config(bar_interval: str = "1d") -> dict` — was no-arg; now stamps `bar_interval`, `stop_params_by_interval` (1h→50 bps, 1d→100 bps `min_atr_pct` floor), `min_stop_cost_mult=3.0`, `edge_vs_cost_round_trip_bps=12.0`, and `timeframe_params` (1d `hl_abrupte_ontsnapping` `rel_volume_min=1.8`).
- `scripts/run_backtest.py` passes `--interval` through to `default_backtest_config(bar_interval=...)`.

---

## HL backtest honest-cost slippage knob  [2026-06-22]

### backtest/pipeline_backtester.py — slippage cost knob (behavior change, signatures stable)
- `default_backtest_config(bar_interval="1d") -> dict` — now also carries `slippage_bps` (default `0.0` = back-compat; preset stays at the old 5 bps round trip).
- `PipelineBacktester(*, config, capital_usd, variant="bt_yahoo")` — reads `config["slippage_bps"]` (per-leg, default 0.0) and charges it symmetrically on entry+exit as a price-fraction (same shape as `taker_fee_bps`). Round-trip drag = `slippage_frac × (entry_notional + exit_notional)`. The ledger row's `slippage_bps` now surfaces the configured per-leg bps instead of a literal `0.0`. `slippage_bps=0.0` is byte-identical to the prior sim (golden e2e unchanged).

### scripts/run_backtest.py — cost-honest CLI knobs
- New args `--taker-fee-bps` / `--slippage-bps` (both default None = use preset); overlay the preset config so a run is made cost-honest without editing code. Summary prints `<fee> fee + <slip> slip bps/leg → <round_trip> bps round trip`. Validation preset: `--taker-fee-bps 2.5 --slippage-bps 3.5` = 12 bps round trip (the live edge-vs-cost floor).

---

## HTF candle backfill — warm the 1d strategies on startup  [2026-06-24]

### venues/hyperliquid/backfill.py — CandleBackfiller HTF support
- `CandleBackfiller.fetch_interval(symbol: str, interval: str, *, depth: int, now_ms: int) -> list[Candle]` — fetch up to `depth` closed HTF candles for `symbol` at `interval`, oldest-first; the still-forming bar is dropped (`_is_closed`, mirrors the 1m path). One `get_candle_snapshot` REST call per (symbol, interval). REST failure → empty list so the caller degrades to cold warmup, never halts.

### features/online.py — OnlineFeatureEngine HTF warmup seam
- `OnlineFeatureEngine.warmup_htf_bar(symbol: str, bar: ClosedBar) -> None` — startup-only: replay ONE already-closed HTF bar through the per-interval TA + closed-candle (`hl:closed_candles:{sym}:{tf}`) + per-interval snapshot (`hl:features:{sym}:{tf}:latest`) path ONLY. Never the 1m snapshot/aggregator, stream/raw writers, clock-skew gate, or bar-close pub/sub. The HTF snapshot carries `mark_px=bar.close` (live macro `mark_px` still wins once streaming) so close-accumulating strategies (`hl_ewmac`, `hl_v_reversal`) warm off it.

### domain/types.py — Timeframe HTF members
- `Timeframe.H1 = "H1"`, `Timeframe.H4 = "H4"`, `Timeframe.D1 = "D1"` — additive; lets `candle_from_snapshot_row` (normalize) map HTF rows. WS only ever delivers 1m.

### agent startup seams (private — listed for cross-ref)
- `HLDataPipelineAgent._backfill_htf(symbol: str, now_ms: int) -> None` — seed 1d + 4h (depth 400 ≥ EWMAC slow span 256, retention cap 500). Best-effort per interval; a REST failure for one interval degrades to cold warmup, never halts the pipeline.
- `HLTAAgent._seed_htf_cursor(symbol: str, interval: str) -> int` — at init, seed `_last_processed_ts_htf[(sym, interval)]` from any HTF snapshot already in Redis (the backfill output). A3 skip-backlog pattern: the replayed history is marked processed so the first live evaluation is the next live HTF close → zero phantom signals.

---

## research/ — RESEARCH-001 Phase 0 (research-only; NEVER imported by live)  [2026-06-26]

HARD boundary (RESEARCH-001 §9): the live tree (`src/` minus `src/research/`, plus `scripts/`) must never import `research`; `src/research/` must not import `contracts`. Enforced by `tests/unit/test_hl_research_isolation.py` (AST walk). Deps live in `requirements-research.txt` (NOT in `requirements.txt`; Phase 0 imports none of them).

### research/clean_candle_source.py — S0 conditioning
- `condition_events(events: Iterable[Candle|L2Book|OI|Trade]) -> Iterator[...]` — collapse same-`exchange_ts` candle records per `(market, timeframe)` to **last-wins** (the WS in-progress flood); `Trade`/`L2Book`/`OI` pass through untouched; ascending-ts order preserved. Pure; stdlib + `domain` only. Collapses **consecutive** same-key candle runs (contiguity holds for `ReplayRunner` output).
- `CleanCandleSource(source)` — `.events() -> Iterator` = `condition_events(source.events())`; a drop-in `BacktestDataSource`-shaped adapter (wrap `ArchiveDataSource` for `PipelineBacktester`).

### research/feature_builder.py — feature/parity contract
- `PARITY_FEATURE_KEYS: tuple[str, ...]` — the 27 shared keys the builder computes AND the live engine publishes for a 1m bar (1m TA + microstructure + macro). HTF (5m/15m+) keys out of Phase-0 scope.
- `ResearchFeatureBuilder(*, range_window_bars=1440, range_min_bars=60, volume_sma_window=20)` — `.build(events: Iterable) -> list[dict]` returns one snapshot per **1m bar close**, in order, computed via the same `features.ta`/`features.microstructure`/`features.range_levels` primitives the live `OnlineFeatureEngine` uses (NOT by driving the engine — so it generalizes to S1 dollar/imbalance bars). Microstructure (L2Book) + macro (OI) events update per-symbol state, reflected in the next bar-close snapshot. No Redis. Proven **bit-identical** (exact `==`) to `OnlineFeatureEngine.get_snapshot` over `PARITY_FEATURE_KEYS` by `tests/unit/test_hl_research_feature_parity.py`. Assumes a deduped stream — compose `condition_events(...)` upstream.

---

## research/labeling.py — S2 net-of-fee triple-barrier labeling (Meta-Label Veto spike)  [2026-06-26]

Research-only (RESEARCH-001 §4, §8, §9); never imported by live. The S2 labeling primitive the meta-labeler trains on: simulate the triple barrier over a forward bar stream and emit the **net-of-fee** meta-label `y` + the `[t0,t1]` CPCV purge window. Path resolution REUSES the live `resolve_bar_exit` (`backtest.bar_exit_resolver` — intrabar stop-vs-target touch + pessimistic stop-wins tie-break); only the net-of-fee R accounting, vertical barrier / censoring, and label window are added. Pure: `domain` + `backtest.bar_exit_resolver` only (`exits.StopPlan`/`TargetPlan` under TYPE_CHECKING). No model, no CPCV splitter, no sizing, no veto (later slices).

- `TripleBarrier(side: Side, entry_px, stop_px, target_px: float|None, max_hold_bars: int)` (frozen) — the three barriers for one entry. `target_px=None` → stop-or-time only. R denominator = `|entry_px − stop_px|`.
- `MetaLabel(y, exit_reason, exit_px, gross_r, net_r, cost_r, t0_ms, t1_ms, bars_held, complete)` (frozen) — `y=1` iff `net_r>0`; `exit_reason ∈ {STOP_HIT, TARGET_HIT, TIME_STOP}`; `t1_ms` = exit bar `exchange_ts` (CPCV purge-window end); `complete=False` = censored (data ran out before any barrier — caller drops the row).
- `label_triple_barrier(barrier: TripleBarrier, entry_ts_ms: int, forward_bars: Sequence[Candle], *, round_trip_bps=12.0) -> MetaLabel` — walk forward bars (ascending ts, post-entry) via `resolve_bar_exit`; vertical barrier fires at `max_hold_bars` (exit at that bar's close, `complete=True`). `cost_r = round_trip_bps/1e4 × entry/r_dist`; `gross_r = side_sign × (exit−entry)/r_dist` (LONG clean stop = −1.0 R). Raises `ValueError` for `max_hold_bars<=0` or zero stop distance. Empty `forward_bars` → censored zero-return label (`y=0`, `t1=entry_ts_ms`).
- `barriers_from_plans(*, entry_px, side: Side, stop_plan, target_plan, max_hold_bars, use_net_target=True) -> TripleBarrier` — reuse bridge from the existing `StopPlan`/`TargetPlan` (reads `stop_px`; `net_target_1_px` when `use_net_target` else `gross_target_1_px`; `target_plan=None` → `target_px=None`). Duck-typed (attribute reads only) — no runtime coupling to features/regime/config.
- Constants: `TIME_STOP="time_stop"`, `DEFAULT_ROUND_TRIP_BPS=12.0` (LOCKED label/gate cost §4/§8); re-exports `STOP_HIT`/`TARGET_HIT` from the resolver. Tests: `tests/unit/test_hl_research_labeling.py` (15).

---

## research/ — RESEARCH-001 Spike: Track-A net-of-fee label generation (S2 harness)  [2026-06-27]

Research-only (§9); never imported by live. The harness that turns the Track-A archive into the S2 labeled training set: replay `hl_trend_continuation` over the recorded event stream and emit one net-of-fee `LabeledRow` per primary signal. Reuses the live serve path end-to-end (so entry features are the actual serve vector — zero train-serve skew): `OnlineFeatureEngine` → `StrategyAdapter` → `RegimeClassifier` → `compute_stop_plan`(+hint) → `compute_target_plan`(+hint) → `barriers_from_plans` → `label_triple_barrier`. **Every bar is scanned and each entry labeled independently** (overlapping `[t0,t1]` windows kept for CPCV) — the one behavioural difference from the single-position `PipelineBacktester`. No optional veto gate applied (the meta-labeler IS the future veto); an entry is skipped only when the stop/target planner returns None.

> **Feature source = live `OnlineFeatureEngine` snapshot, NOT `ResearchFeatureBuilder`.** The 1m-only builder cannot supply the 5m EMAs (`ema9_5m`/`ema21_5m`) `hl_trend_continuation` gates its direction on; the engine snapshot is the serve vector AND a superset of the parity-proven 1m keys. (Slice-specific; alt-bar phases use the builder.)

### research/label_row.py
- `LabeledRow(features: dict, y: int, t0_ms, t1_ms, symbol, side: str, setup_id, regime, entry_px, stop_px, target_px: float|None, gross_r, net_r, cost_r, exit_reason, bars_held, complete: bool, variant="bt_trackA")` (frozen) — one S2 training row; `.to_dict() -> dict` is the JSONL schema (18 keys, `features` nested). `DEFAULT_VARIANT="bt_trackA"`.

### research/label_generator.py
- `LabelGenerator(*, strategy_id: str, config: dict, round_trip_bps=12.0, default_max_hold_bars=60, variant="bt_trackA")` — `.generate(source) -> list[LabeledRow]` (source exposes `events()` yielding `Candle|L2Book|OI`). Two-phase: scan every bar collecting entries (per-symbol fresh `StrategyAdapter` + `RegimeClassifier`; bar-close `mark_px`/`oracle_px` overlay + `updated_ts_ms=exchange_ts`), then label each. Returns all rows incl. censored (writer drops). `bar_seconds` from `config["bar_interval"]`.
- `max_hold_bars_from_plan(target_plan, bar_seconds: float, default: int) -> int` — vertical barrier in bars = `time_stop_sec / bar_seconds` (≥1); `default` when `time_stop_sec<=0` or interval unknown.

### research/label_writer.py
- `write_jsonl(rows: Iterable[LabeledRow], path, *, drop_censored=True) -> int` — write one JSON object per line under (auto-created) parent; drops `complete=False` rows by default; returns rows written.

### research/null_redis_ops.py
- `NullRedisOps()` — no-op `RedisOperations` duck-type for offline `OnlineFeatureEngine` replay (`string_set`/`sorted_set_add`/`sorted_set_remove_range_by_score`/`sorted_set_trim`). Keeps the harness library free of `backtest.simulator`'s pandas dep.

### research/generate_labels.py — CLI (NOT in scripts/, per isolation test)
- `main(argv=None) -> int` — `PYTHONPATH=src python -m research.generate_labels --symbols BTC --start <d0> --end <d1> --data-dir data/raw --out data/research/labels_trackA.jsonl`. Wires `ArchiveDataSource` → `CleanCandleSource` → `LabelGenerator` → `write_jsonl`; prints entries / censored / rows-written / label-balance / a `≥3000` LOCKED-min check. Tests: `tests/unit/test_hl_research_label_generator.py` (14) + `test_hl_research_label_writer.py` (4).

---

## research/ — RESEARCH-001 Track-B: gates-OFF OHLC-API label source  [2026-06-27]

Research-only (§9); never imported by live. Feeds the LOCKED `LabelGenerator` (unchanged) from a low-cost OHLC API so the H2 meta-label test runs locally — no VPS archive, no L2, no OOM. Only the entry **population** changes (gates-OFF superset); the label is the labeler's LOCKED 12 bps regardless of source. `variant=bt_trackB` is the in-row seam; a sidecar `*.manifest.json` records provider/symbol/population so the superset is never mistaken for the as-deployed Track-A set. **Pagination + caching live in `OHLCCandleSource`** (deterministic `MAX_BARS` windows → cacheable key); a provider supplies only venue specifics. Stdlib `urllib` only — no `requests`/SDK, no live `requirements.txt` edit.

### research/ohlc_cache.py
- `cached_fetch(cache_dir, key, fetch_fn) -> list` — read-through JSON disk cache at `{cache_dir}/{key}.json`; `fetch_fn` runs at most once per key (a hit never re-hits the API). Default cache dir `data/research/cache/`.

### research/ohlc_source.py
- `OHLCCandleSource(*, provider, symbol, start, end, interval="1m", cache_dir="data/research/cache")` — `.events() -> Iterator[Candle]`. `provider` is a registered name (`"binance"`/`"hl-candle"`) OR an injected provider object (tests). Pages `[start_ms, end_ms)` in `provider.MAX_BARS × interval_ms` windows, caches each window's raw response, maps rows via `provider.to_candle`, dedupes by `exchange_ts`, yields ascending. Half-open: a candle at exactly `end` is excluded. Feeds `LabelGenerator.generate` directly (no S0 conditioning needed — OHLC has no WS flood).
- `parse_date_ms(date_str) -> int` — `YYYY-MM-DD` or `YYYY-MM-DDTHH:MM:SS` → epoch ms (UTC).
- `resolve_provider(provider) -> object` — name → module, else passthrough.
- Provider protocol (duck-typed): `NAME: str`, `MAX_BARS: int`, `interval_ms(interval) -> int`, `symbol_for(logical) -> str`, `fetch_page(venue_symbol, start_ms, end_ms, interval) -> list`, `to_candle(row, symbol, interval) -> Candle`.

### research/binance_provider.py — default Track-B source ($0, no key)
- `NAME="binance"`, `MAX_BARS=1500`. `symbol_for("BTC")="BTCUSDT"` (idempotent; the USD-M perp pair). `interval_ms`, `to_candle(kline_array, symbol, interval) -> Candle` (12-element Binance array; `openTime` ms, `[8]`=trades; timeframe M1, market=logical coin). `fetch_page(venue_symbol, start_ms, end_ms, interval, *, get=_http_get) -> list` (public **USD-M futures** `GET https://fapi.binance.com/fapi/v1/klines`, no key, limit max 1500 — the perp-native HL-BTC proxy, perp-vs-perp not perp-vs-spot; `get` is the injectable network seam). `_http_get(url) -> bytes` is the only network touch.

### research/hl_candle_provider.py — perp-native cross-check ($0)
- `NAME="hl-candle"`, `MAX_BARS=4500`. `symbol_for("btc")="BTC"` (identity upper). `to_candle(snapshot_dict, symbol, interval) -> Candle` (HL row `{t,o,h,l,c,v,n}`). `fetch_page(venue_symbol, start_ms, end_ms, interval, *, post=_http_post) -> list` (`POST https://api.hyperliquid.xyz/info` candleSnapshot; `post` injectable). Mirrors the backtest `HLDataSource` fetch shape.

### research/generate_labels.py — CLI extended (Track-A archive | Track-B OHLC API)
- `main(argv=None) -> int` now takes `--source {archive,binance,hl-candle}` (+ `--provider` override, `--cache-dir`). `archive` = unchanged Track-A path (`default_archive_config`, gates ON, `variant=bt_trackA`). `binance`/`hl-candle` = `OHLCCandleSource` → `default_backtest_config` (gates OFF, `require_microstructure_gates=False`) → `variant=bt_trackB`, plus a sidecar `{out}.manifest.json`. Same `≥3000` LOCKED-min summary for both. Tests: `tests/unit/test_hl_research_ohlc_source.py` (12) + `test_hl_research_track_b_generate.py` (6).

---

## research/cpcv.py — Combinatorial Purged Cross-Validation splitter  [2026-06-27]

Research-only (§9); stdlib-only (`math`, `itertools`, `dataclasses`) — never imported by live, no `contracts`/ML deps. The S3 leakage guard the meta-labeler validates under (RESEARCH-001 §6/§8). Pure functions over the `[t0_ms, t1_ms]` label windows the Track-A/B generators emit; returned indices reference the ORIGINAL input order.

- `EMBARGO_MULT = 1.1` — LOCKED §8 embargo factor (`h = 1.1 × vertical-barrier horizon`).
- `@dataclass(frozen=True) CPCVFold(test_indices: tuple[int,...], train_indices: tuple[int,...], test_groups: tuple[int,...])` — one combinatorial path: a test set + its purged/embargoed training set + the group ids in test.
- `num_paths(n_groups, k) -> int` — `math.comb`; LOCKED `num_paths(16, 8) == 12_870`.
- `embargo_ms_from_horizon(vertical_barrier_ms) -> int` — `round(1.1 × vertical_barrier_ms)`.
- `cpcv_splits(windows: Sequence[tuple[int,int]], *, n_groups=16, k=8, embargo_ms=0) -> Iterator[CPCVFold]` — lazy generator over every `C(n_groups,k)` fold. Splits into contiguous time-ordered groups (ascending `t0`, sizes differ ≤1), **purges** train samples whose window overlaps a test-group envelope span, **embargoes** (forward-only) train samples whose `t0` falls in `(block_end_t1, block_end_t1 + embargo_ms]` after each contiguous test block. Raises `ValueError` for `n_groups<2`, `k∉[1,n_groups)`, `n_groups>len(windows)`, empty `windows`. Tests: `tests/unit/test_hl_research_cpcv.py` (19).

---

## RESEARCH-001 Spike — Meta-Label Veto Model (S3)  [2026-06-28]

Research-only (§9); never imported by live, no `contracts`. The secondary (meta-labeling) model + its CPCV out-of-sample evaluation + the H2 net-of-fee veto report. Gate-available deps only — `numpy` (live dep) in `meta_labeler.py`, stdlib everywhere else; **no sklearn/lightgbm** (research-only, absent from the gate venv — the §8 deviation, documented). Consumes the labeled JSONL the Track-A/B `generate_labels` CLI emits and the `cpcv_splits` leakage guard.

### research/meta_features.py — price-derivable feature vectorizer
- `META_FEATURE_NAMES: tuple[str, ...]` — the ordered 11-column contract: `trend_close_ema9_atr`, `trend_close_ema20_atr`, `trend_ema9_ema20_atr`, `trend_close_vwap_atr`, `adx`, `bb_pctb`, `bb_width_atr`, `atr_pct`, `rel_volume`, `range_pct`, `range_span_bps`.
- `vectorize_row(row: LabeledRow) -> list[float]` — maps the entry-time serve snapshot to the ordered vector. **Price-derivable only** (§6 — microstructure `l2_imbalance`/`ofi`/`spread_bps`/`depth_*` + macro `funding_rate`/`open_interest` EXCLUDED so the GARCH ensemble stays valid). **Stationary / scale-free** (ATR-distance ratios, %B, ATR%, rel-volume, range position — never raw price levels). `trend_*` features oriented by `side` (positive = price action in the trade's favour). Any missing/None or ~zero denominator → neutral `0.0`; output always finite. Keys match `feature_builder.PARITY_FEATURE_KEYS` (consumes the real serve snapshot unchanged). Pure stdlib (`math`). Tests: `tests/unit/test_hl_research_meta_features.py` (8).

### research/meta_labeler.py — logistic-regression meta-labeler (the only numpy consumer)
- `MetaLabeler(*, l2=1.0, lr=0.1, n_iter=500)` · `.fit(X, y) -> Self` · `.predict_proba(X) -> list[float]` — learns `P(y=1)` (primary signal clears 12 bps net) from the price feature matrix. Standardises on the **train** split only (no test leakage), deterministic (zero-init full-batch GD, fixed iters), `predict_proba ∈ [0,1]`. A single-class (or empty) train fold falls back to the class prior — no crash/NaN. Constant-feature column std-guarded. Behind a `fit`/`predict_proba` seam a lightgbm/GBM model drops into on a research workstation later (Phase 1). Tests: `tests/unit/test_hl_research_meta_labeler.py` (6).

### research/label_reader.py — JSONL dataset reader (inverse of label_writer)
- `read_jsonl(path: str | Path) -> list[LabeledRow]` — rehydrates one `LabeledRow` per non-blank line (`LabeledRow(**json.loads(line))`); faithful round-trip of `write_jsonl` (writer already dropped censored rows). Stdlib `json` only. Tests: `tests/unit/test_hl_research_label_reader.py` (3).

### research/meta_label_eval.py — CPCV OOS evaluation + H2 veto report
- `DEFAULT_P_MIN = 0.55` — LOCKED §8 veto confidence floor.
- `cpcv_oos_proba(rows, *, n_groups=16, k=8, embargo_ms=None, model_factory=MetaLabeler) -> list[float | None]` — for every `C(n_groups,k)` fold, fit a fresh model on the purged+embargoed train rows and predict the held-out test rows; averages each row's probability over the folds that test it → one strictly OOS `P(y=1)` per row (`None` if no fold can train it). Purge+embargo come entirely from `research.cpcv` (no leakage); `embargo_ms` defaults to `1.1 ×` the widest label horizon. `model_factory` is the zero-arg model constructor (GBM swap-point).
- `@dataclass(frozen=True) VetoReport(p_min, n_total, n_taken, n_vetoed, baseline_expectancy, veto_expectancy, lift, win_rate_baseline, win_rate_veto)` · `.h2_supported -> bool` (`lift > 0`) · `.to_dict() -> dict` (adds `h2_supported`).
- `veto_report(rows, oos_proba, *, p_min=0.55) -> VetoReport` — applies the `p_min` veto (`P ≤ p_min` → size 0) to the OOS probabilities and compares net-of-fee `E[net_r]` baseline vs taken; rows with `None` proba are excluded. Tests: `tests/unit/test_hl_research_meta_label_eval.py` (8).

### research/evaluate_meta_label.py — CLI (under src/research/, NOT scripts/ — §9 isolation)
- `main(argv=None) -> int` — `python -m research.evaluate_meta_label --labels <jsonl> [--n-groups 16 --k 8 --p-min 0.55 --out <json>]`. Reads the labeled JSONL, runs `cpcv_oos_proba` → `veto_report`, prints the H2 summary and writes the JSON report under `data/research/`. Guards `len(rows) < n_groups` (returns 1). Canonical `data/hl_trading.db` untouched. Tests: `tests/unit/test_hl_research_evaluate_cli.py` (2).

---

## exits/ratchet.py + backtest ratchet/frozen ladder exits  [2026-07-01]

Ports the live executor's tranche-ratchet + runner-Chandelier stop management into `PipelineBacktester`, behind a single source of truth in `src/exits/`, plus a `frozen`-stop A/B toggle. Track: HL (live executor refactor is byte-identical; backtest is purely additive when no `tp_split` ladder is present).

### exits/ratchet.py — shared pure rung-selection + runner-phase logic
- `next_ratchet_stop_px(entry_px: float, tp_targets_px: Sequence[float], tranches_filled: int, side: Side) -> float | None` — TP1 fill → `entry_px` exactly; TPk fill (k≥2) → `tp_targets_px[tranches_filled-2]`; `None` before the first tranche fills. `side` is accepted for signature parity but currently unused (rung selection has no direction dependence once prices are resolved). Caller owns the tighten-only comparison + the `stop_style`/`exit_style` gate.
- `is_runner_phase(tp_targets_px, tranches_filled, size, dust_threshold) -> bool` — True once every priced rung has filled and `size > dust_threshold`.
- Extracted from `agents/hl_executor_agent.py::_maybe_ratchet_stop`/`_is_runner_phase`, now thin wrappers calling this module — zero test diff in `test_hl_executor_tranches.py`/`test_hl_executor_agent.py`/`test_hl_executor_lifecycle.py`/`test_hl_stop_ratchet.py`/`test_hl_runner_trail.py`. Tests: `tests/unit/test_exits_ratchet.py` (11).

### backtest/bar_exit_resolver.py additions
- `@dataclass(frozen=True) LadderBarExit(fills: tuple[float,...] = (), stop_exit: BarExit | None = None)`.
- `resolve_bar_ladder_exit(ctx: ExitContext, bar: Candle, remaining_rungs: Sequence[float]) -> LadderBarExit` — N-rung generalization of `resolve_bar_exit`'s pessimistic stop-wins tie-break: if the bar touches the CURRENT stop at all, the stop closes the WHOLE position (`fills=()`); else every touched rung fires in order at its own price (`fills` — a gap through two rungs banks both). Existing `resolve_bar_exit`/`ExitContext`/`BarExit` untouched.

### backtest/pipeline_backtester.py — multi-rung ladder + `exit_style`
- `default_backtest_config()`/`default_archive_config()` gain `"exit_style": "ratchet"` (default) | `"frozen"`.
- `_OpenPosition` gains: `initial_size`, `tp_targets_px: tuple[float,...] = ()`, `tp_fractions: tuple[float,...] = ()`, `tranches_filled: int = 0`, `closed_size/closed_notional: float = 0.0`, `runner_trailing: bool = False`, `exit_style: str = "ratchet"`, `realized_tranche_net: float = 0.0`.
- `_open_position` populates the ladder from `target_plan.targets_px`/`tranche_fractions` when non-empty (no-ladder path unchanged, still routed through `_exit_style`).
- `_manage_open` branches to `_manage_ladder` when `pos.tp_targets_px` is non-empty; the no-ladder path is byte-for-byte unchanged.
- `_manage_ladder`/`_fill_ladder_tranche`/`_maybe_ratchet_ladder_stop`/`_advance_ladder_runner`/`_is_final_ladder_rung` mirror live's `_scale_out_crossed_tranches`/`_fill_tranche`/`_maybe_ratchet_stop`/`_maybe_advance_runner_trail`/`_is_final_full_close_rung` over OHLC bars. `exit_style="frozen"` skips both the ratchet and the runner trail — the stop only ever moves via the legacy breakeven/trail path, which the ladder path doesn't touch.
- `_close`/`_write_journal` now compute a blended VWAP exit price (`_blended_exit_px`, mirrors live) across banked tranches + the final leg for R/journal accounting, and pass `n_exits=pos.tranches_filled + 1` to `journal_bridge.build_closed_trade`. Both are no-ops on the legacy no-ladder path (`closed_size` stays `0.0`).
- `scripts/run_backtest.py` gains `--exit-style {ratchet,frozen}` (default `ratchet`), plumbed into the config dict. Tests: `tests/unit/test_backtest_ratchet_exit.py` (8).

---

## research/sample_sufficiency.py + deflated_sharpe MinTRL — DSR-power floor (ADR-007 §3)  [2026-07-03]

Replaces the cadence-blind LOCKED `_LOCKED_MIN_TRADES = 3000` in `generate_labels.py` with a Minimum Track Record Length sized to each candidate's bar cadence. Research-only (§9): imports only `research.*` + stdlib; never touched by live code.

### research/deflated_sharpe.py — new primitive
- `min_track_record_length(sr, skew, kurt, *, benchmark=0.0, confidence=0.95) -> float | None` — analytic inverse of `probabilistic_sharpe_ratio`: `n = 1 + (Φ⁻¹(conf)·SE_factor / (sr − benchmark))²` (Bailey & López de Prado MinTRL). `None` when `sr ≤ benchmark` or the SE factor is degenerate (no finite sample distinguishes the edge). Reuses the existing `_sharpe_se_factor`. Round-trips: `probabilistic_sharpe_ratio(sr, ceil(n), …, benchmark) ≈ confidence`.

### research/sample_sufficiency.py — cadence-sized sufficiency floor
- Constants: `ANN_SHARPE_TARGET = 1.0` (the §5 annualised bar), `DSR_CONF = 0.95`, `DEFAULT_N_GROUPS = 16`, `DEFAULT_K = 8`, `BLOCK_BOOTSTRAP_RESAMPLES = 500`.
- `@dataclass(frozen=True) SufficiencyFloor(min_trades: int | None, bar_interval, trades_per_year, per_trade_sharpe_target, deflated_benchmark, n_trials, cpcv_num_paths, skew, kurtosis, n_labeled)` — `min_trades=None` ⇒ under-powered at this cadence (per-trade target ≤ deflated benchmark).
- `bar_minutes(bar_interval) -> float` — parses `1m|15m|1h|4h|1d|1w` (`^(\d+)([mhdw])$`); ValueError on bad input.
- `trades_per_year(bar_interval, *, mean_bars_held=None) -> float` — `bars_per_year / max(1, mean_bars_held)` (well-separated non-overlapping trades); fallback holding = 1 bar (max frequency ⇒ largest floor).
- `block_bootstrap_moments(net_r, *, resamples=500, seed=20260630, mean_block=None) -> tuple[skew, kurt]` — Politis-Romano stationary block bootstrap (geometric wrap-around blocks, mean `n**(1/3)`); deterministic under `seed`; `(0.0, 3.0)` normal fallback for `len < 8` or all-degenerate draws.
- `min_sufficient_trades(bar_interval, *, net_r=None, mean_bars_held=None, n_trials=None, trial_sharpe_variance=0.0, ann_sharpe_target=1.0, confidence=0.95, resamples=500, seed=20260630) -> SufficiencyFloor` — `SR* = ann_target/sqrt(trades_per_year)`; `benchmark = expected_max_sharpe(trial_sharpe_variance, n_trials)` (defaults: `n_trials = num_paths(16,8) = 12_870`, variance `0.0` ⇒ benchmark `0.0`, i.e. no deflation at the single-config spike stage — deflation lands at §5). Floors: 1m≈95k, 1h≈4.7k, 1d≈332 (realized ~3-bar hold) — a 1d HTF candidate is DSR-evaluable at hundreds, not 3,000.

### research/generate_labels.py — summary now reports the floor
- `_summary` prints `DSR-power floor: N trades [cadence=…, trades/yr~…, SR*/trade=…, CPCV paths=12870]` + `sufficiency: YES | NO (short by …) | UNDER-POWERED` via new private `_sufficiency_floor`/`_floor_line`/`_sufficiency_verdict`. `_LOCKED_MIN_TRADES` removed. Tests: `tests/unit/test_hl_research_sample_sufficiency.py` (22).

## backtest/hl_source.py — Track-A A1 HL-native OHLC source  [2026-07-08]
- `HLCandleSource(symbol, start, end, interval="1d", *, info_client=None, base_ts_ms=1_577_836_800_000)` — `BacktestDataSource` over HL `candleSnapshot`; coin plain upper-cased (`BTC`, not `BTC-USD`); window `[start 00:00 UTC, end)` end-exclusive; paginates ≤`MAX_BARS=4500` bars/call with boundary de-dup; `events() -> Iterator[Candle]` (every bar → one synthetic-M1 base candle, yahoo spacing convention). `info_client` is the injectable venue seam (defaults to `HLInfoClient` over `config/hyperliquid.yaml`).
- `candles_from_hl_rows(rows, symbol, *, base_ts_ms=…) -> list[Candle]` — pure row→Candle mapper; malformed/NaN rows skipped, synthetic ts strictly monotonic over retained bars, `trades=int(row["n"])`, `volume=float(row["v"])`.
- CLI: `scripts/run_backtest.py --source hl` (interval default `1d`, variant default `bt_hl`; cost honesty via `--slippage-bps 3.5` → 12 bps round trip).

## research/experiment_registry.py + fold_sharpe.py + promotion_gate.py — DEV-C experiment registry + promotion gate  [2026-07-08]

Research-only (§9). The §7 append-only trials ledger (the honest DSR `N`) and the §5 promotion gate surfaced as computed booleans. Stdlib-only; never imported by live code.

### research/experiment_registry.py — §7 append-only JSONL ledger
- `config_hash(params: dict) -> str` — SHA-256 of the canonical (sorted-key, compact) JSON serialization; key-order independent.
- `@dataclass(frozen=True) ExperimentRow(config_hash, params: dict, in_sample_sharpe: float|None, oos_fold_sharpes: list[float], n_trades: int, timestamp: str ISO-8601 UTC, git_sha: str, git_dirty: bool|None)` — `to_dict()` is the JSONL schema.
- `append(path, params, *, in_sample_sharpe, oos_fold_sharpes, n_trades, git_sha=None, git_dirty=None, timestamp=None) -> ExperimentRow` — idempotent by `config_hash` (existing row returned, no duplicate line); git SHA resolution degrades to `"unknown"` + `git_dirty=None`, never raises.
- `read(path) -> list[ExperimentRow]` — `[]` for an absent ledger.
- `n_trials(rows) -> int` — count of distinct config hashes (the honest deflation `N`).
- `trial_sharpes(rows) -> list[float]` — one mean-over-folds OOS Sharpe per distinct config; feeds `deflated_sharpe_ratio(trial_sharpes=…)` / `expected_max_sharpe(variance, n_trials)`.

### research/fold_sharpe.py — per-fold OOS Sharpe glue
- `fold_sharpe(net_r: Sequence[float], fold: CPCVFold) -> float | None` — `sharpe_ratio` over the `fold.test_indices` slice; `None` on degenerate slices (n<2, zero variance).

### research/promotion_gate.py — §5 gate computation (pure)
- Constants (LOCKED, cited): `DSR_CONFIDENCE=0.95`, `ANN_SHARPE_BAR=1.0`, `PF_FLOOR=1.5`, `RUIN_EPSILON=0.01`, `DD_BREAKER_PCT=0.05`, `COST_BPS=12.0`.
- `evaluate_gate(net_r, *, n_trials, trial_sharpes, bar_interval, mean_bars_held=None, risk_per_trade_pct=0.005, mc_paths=2000, mc_seed=20260705, variant="") -> PromotionGateReport` — PINNED DSR: `PSR(sr, n, skew, kurt, benchmark=expected_max_sharpe(Var(trial_sharpes), n_trials) + 1/sqrt(trades_per_year)) ≥ 0.95`; fail-closed on absent/empty registry. PF: gross profit/gross loss (inf passes flagged; zero winners/trades fail). Ruin: empirical fixed-seed trade-shuffle, fraction of permutations breaching 5% DD at `risk_per_trade_pct` compounding.
- `@dataclass(frozen=True) PromotionGateReport(dsr_pass, pf_pass, ruin_pass, overall_pass, dsr_confidence, per_trade_sharpe, deflated_benchmark, profit_factor, ruin_fraction, reasons: dict, variant, n_trades, n_trials, cost_bps, bar_interval, risk_per_trade_pct, mc_paths, mc_seed)` — `to_dict()` strictly JSON-able (PF inf → `"inf"`), `render()` human text block.

### research/evaluate_promotion_gate.py — thin CLI
- `python -m research.evaluate_promotion_gate --db <sqlite> --variant <bt_*> --registry <ledger.jsonl> --bar-interval <1d> [--mean-bars-held H] [--risk-per-trade F] [--mc-paths N] [--seed N] [--out report.json]` — reads `hl_trade_journal.realized_R` by variant (read-only URI connection), exit 0 = report produced (fail-closed gate included), 1 = missing db.

## research/a1_registry_seed.py — A1 journal → §7 registry seed  [2026-07-08]

Research-only (§9). One-time-per-journal backfill that makes the honest DSR `N` explicit before the first §5 read: logs the 12 A1 configs (3 strategies × 2 symbols × 2 sources) to the §7 ledger. A config's full-sample per-trade Sharpe is stored as its single `oos_fold_sharpes` entry — a documented OOS **proxy** (the A1 runs had no CPCV folds), so the resulting DSR read is first-pass/directional, not a deflated verdict.
- Constants: `A1_STRATEGIES = ("range_reversion","v_reversal","ewmac")`, `A1_SYMBOLS = ("btc","eth")`, `A1_SOURCES = ("hl","yahoo_cmp")`, `A1_WINDOW` (bar_interval 1d, window 2023-01-01→2026-07-08, cost_bps 12.0, slippage_bps 3.5, gates "off").
- `a1_variant(source, strategy, symbol) -> str` — journal tag `bt_{source}_{strategy}_{symbol}`.
- `a1_params(source, strategy, symbol) -> dict` — config identity (strategy/symbol/source + `A1_WINDOW`); hashed by `experiment_registry.config_hash`.
- `a1_configs() -> list[tuple[str, dict]]` — all 12 `(variant, params)` (the honest N).
- `net_r_for_variant(db_path, variant) -> list[float]` — per-trade `realized_R` oldest-exit-first, read-only URI connection (canonical db untouched).
- `seed(db_path, registry_path, *, git_sha=None, git_dirty=None, timestamp=None) -> list[ExperimentRow]` — appends all 12 idempotently; traded config → `oos_fold_sharpes=[sharpe_ratio(net_r)]`, `in_sample_sharpe=sr`; <2-trade config → `[]`/`None`. Returns 12 rows.
- CLI: `python -m research.a1_registry_seed --db data/research/backtest_a1.db --registry data/research/experiments.jsonl` (exit 0 = seeded, 1 = db not found). Tests: `tests/unit/test_hl_research_a1_registry_seed.py` (11).

### risk/hl_kelly_estimator.py — SPEC-009 S4.3 "the learner" (rolling-Kelly estimator)  [2026-07-21]
- `@dataclass KellyStats(win_rate: float, avg_win_r: float, avg_loss_r: float, count: int)` — `avg_loss_r` is a POSITIVE magnitude, NOT signed like `journal_repo.get_scorecard_rows`'s `avg_loss_R` column.
- `estimate_kelly_stats(realized_r_series: list[float], min_trades: int) -> KellyStats | None` — rolls the most-recent `min_trades` trades (the series' head, most-recent-first) into a `KellyStats`; `None` (never zero/NaN) below-threshold or when the window has zero winners or zero losers.

### storage/journal_repo.py::get_recent_realized_r — rolling-window read feeding the Kelly learner  [2026-07-21]
- `get_recent_realized_r(db, setup_id, n, variant="live", min_hold_sec=DEFAULT_CHURN_MIN_HOLD_SEC) -> list[float]` — most-recent `n` `realized_R` values for one `setup_id`, newest exit first; reuses `_attribution_where`'s variant/churn filters plus an explicit `setup_id` clause.

### features/volume_profile.py — volume-weighted structural levels (market profile)  [2026-07-21]
- `@dataclass(frozen=True) VolumeProfileLevels(poc, vah, val, lvn_above, lvn_below, hvn_above, hvn_below)` — `poc`/`vah`/`val` are `float`; the four node fields are `float | None` (None = no bin on that side clears the z threshold, a NORMAL outcome).
- `RollingVolumeProfile(window_bars=1440, min_bars=60, *, bins=50, value_area_pct=0.70, hvn_z=1.0, lvn_poc_fraction=0.30)` — the two node arms use DIFFERENT statistics on purpose (bin volume is bounded below by 0, unbounded above): HVN = `vol >= mean + hvn_z*std`, LVN = `vol <= lvn_poc_fraction * poc_volume`. They tighten in OPPOSITE directions — raising `hvn_z` is stricter, LOWERING `lvn_poc_fraction` is stricter. A symmetric `mean - z*std` cannot work for LVN (Snag #65).
  - `update(high, low, volume) -> VolumeProfileLevels | None` — computes from the window BEFORE the current bar is appended (identical contract to `RollingRangeLevels.update`); `None` during warmup and on any degenerate window (zero price span or zero total volume). Never raises.
- `VP_FEATURE_KEYS: tuple[str, ...]` — the 7 `vp_*` snapshot keys.
- `vp_feature_values(levels: VolumeProfileLevels | None) -> dict[str, float | None]` — the SINGLE owner of the levels→snapshot-key mapping, called by `features/online.py` (1m + HTF) and `research/feature_builder.py`. Returns all-None when `levels is None` (clears stale levels rather than leaving them — a stale POC describes a window that no longer exists).
- Features: `vp_poc`, `vp_vah`, `vp_val`, `vp_lvn_above`, `vp_lvn_below`, `vp_hvn_above`, `vp_hvn_below` — added to `FEATURE_NAMES` and to `research.feature_builder.PARITY_FEATURE_KEYS`. Published in `hl:features:{symbol}:latest` and (generic keys) `hl:features:{symbol}:{interval}`. Additive only: no consumer reads them yet.
- `OnlineFeatureEngine.__init__` / `ResearchFeatureBuilder.__init__` gain `vp_bins` / `vp_value_area_pct` / `vp_hvn_z` / `vp_lvn_poc_fraction` kwargs. The profile REUSES `range_window_bars`/`range_min_bars` so `vp_*` and `range_*` describe the same bars and warm on the same close.

### exits/target_planner.py — honest cost owners (A1 / Net-Edge Reset story 251)  [2026-07-23]
- `TAKER_FEE_BPS_PER_LEG = 2.5` (pre-existing) — the one owner of the taker fee/leg; live paper (`HLExecutorAgent._paper_fee_usd` fallback) and the backtest harness (`pipeline_backtester._DEFAULT_TAKER_FEE_BPS`) both resolve from it.
- `HONEST_SLIPPAGE_BPS_PER_LEG = 3.5` (NEW) — the one owner of realized slippage/leg; shared by the paper executor's fill accounting and `backtest/config_adapter` (`_HONEST_SLIPPAGE_BPS_PER_LEG` now aliases it). Together = 12 bps honest round trip (2×(2.5+3.5)). NOT the pre-trade EV-screen buffer `_DEFAULT_SLIPPAGE_BPS_LEG = 5.0` (a different, more conservative knob).
- `FIXED_IMPACT_BPS_PER_LEG = 0.0` (NEW) — market-impact add-on on top of half-spread when a live spread is present.

### agents/hl_executor_agent.py — paper cost methods (A1)  [2026-07-23]
- `_paper_fee_usd(size, px, leg)` — fee/leg; fallback is `TAKER_FEE_BPS_PER_LEG` (no literal).
- `_paper_slippage_bps(features: dict) -> float` (static) — half of live `spread_bps` (+ `FIXED_IMPACT_BPS_PER_LEG`) when present, else `HONEST_SLIPPAGE_BPS_PER_LEG`; never 0.
- `_paper_slippage_usd(size, px, features) -> float` — per-leg slippage cost (USD).
- `_read_features_for_slippage(symbol) -> dict` — latest feature snapshot for exit-leg slippage; fail-safe → {}.
- `_paper_close_accounting` now debits BOTH legs' slippage into `net_pnl_usd` and emits a `slippage_usd` field (redis-hash provenance; no hl_fills column — A2 owns dollar journal cols).
- `_session_equity()` = realized(gross) + unrealized − `_session_fees_usd` − `_session_slippage_usd` (guard sees net cost incl. slippage).

### exits/trade_journal.py — ClosedTrade net columns (A2 / Net-Edge Reset story 252)  [2026-07-23]
- `ClosedTrade.fee_usd: float | None`, `.funding_usd: float | None`, `.accounting_source: str | None` (default None) — join `net_realized_R`/`net_pnl_usd` (pre-existing). Populated for LIVE paper closes; backtest sets net via its own bridge; shadow_trail rows stay NULL.

### storage/schema.py — hl_trade_journal net columns (A2)  [2026-07-23]
- Added `fee_usd REAL`, `funding_usd REAL`, `accounting_source TEXT` to `HL_TRADE_JOURNAL_TABLE` + `HL_JOURNAL_MIGRATIONS` (idempotent ALTER). `net_realized_R`/`net_pnl_usd` now populated for live rows (was backtest-only); promotion stays run-scoped (`WHERE run_id=? AND variant=?`) so live rows never leak into a gate.

### agents/hl_executor_agent.py — journal net wiring (A2)  [2026-07-23]
- `_journal_net_fields(trade_id, closed: ClosedTrade) -> dict` — fail-safe (→ {}); reuses `_paper_close_accounting` (single cost owner) + reads `size` from the trade-log hash; returns fee_usd/funding_usd/net_pnl_usd/net_realized_R(=net_pnl/(r_unit·size), None if denom≤0)/accounting_source. Wired into `_close_journal_entry` via `dataclasses.replace` for the LIVE path only. Fee is the whole-trade sum across ALL ladder legs by linearity (full size × VWAP exit) — NOT accrued per-tranche (would double-charge).

### scripts/backfill_hl_journal_net.py — historical restatement (A2)  [2026-07-23]
- `backfill_journal_net(db, *, dry_run=True) -> {scanned, restated, skipped}` — JOINs hl_trade_journal(variant='live', net_pnl_usd IS NULL) ↔ hl_fills(size) on trade_id; restates fee/net/net_R at the honest owner rate, stamps accounting_source='estimated'. Idempotent, dry-run default. CLI: `--db <path>` (default canonical) `--yes` (write). POST-MERGE ops step, not a build action.

### storage/journal_repo.py — net expectancy column (A3 / Net-Edge Reset story 253)  [2026-07-23]
- `get_expectancy_by_setup(...)` rows gain `avg_net_realized_R: float | None` alongside gross `avg_realized_R` (signature unchanged; additive SELECT). `avg_net_realized_R` = `AVG(net_realized_R)`; NULL for setups with no net rows (pre-A2 + shadow rows carry `net_realized_R=NULL`, so `AVG` skips them → the net figure is automatically live-only). `count` still spans all rows. Gross callers (dashboard `journal_service`/`scorecard_service`) unaffected.

### agents/hl_allocator_agent.py — allocator tilts on NET (A3)  [2026-07-23]
- `_read_journal_metrics()` now feeds `avg_net_realized_R` into the allocator's `avg_realized_R` tilt key (None→0.0). A gross-positive but net-negative setup therefore tilts <1.0 instead of being up-weighted (the one actively-harmful defect). Fail-safe unchanged: no net data → neutral 1.0, never boosted. `AllocationConfig` shape + all readers untouched; `src/allocator/deterministic.py` doc-comment only (pure engine stays generic — it tilts on whatever expectancy-R it is fed).

### A4 — net metrics on dashboard + EOD (Net-Edge Reset story 254)  [2026-07-23]
- `storage/journal_repo.get_scorecard_rows(...)` rows gain `avg_net_realized_R: float | None` (additive SELECT `AVG(net_realized_R)`; NULL when a (setup,regime) group has no net rows). Gross `avg_realized_R` unchanged. `get_expectancy_by_setup` already had this from A3 — the scorecard path did not; now it does.
- `dashboard_api/models/hl_journal_models.ScorecardRow` gains `avg_net_realized_R: float | None = None` (None-preserving parity field; UI derives per-strategy fee-in-R = `avg_realized_R − avg_net_realized_R`). Passed through `scorecard_service._row_model` via new `_as_optional_float` (NOT `_as_float` — a NULL net must stay None → "net n/a", never 0.0).
- `dashboard_api/models/hl_daily_analysis_models.HLDailyAnalysisResponse` gains 3 optional fields (default None, so pre-A4 frozen snapshots still validate): `rMultipleNet: RMultipleDistribution | None`, `sharpeNet: float | None`, `feeDragR: float | None`. Built by `daily_analysis._net_r_block(journal_rows)` from rows carrying `net_realized_R` (NULL rows skipped → live/backfilled-only); `feeDragR = mean(gross) − mean(net)` over paired rows; `sharpeNet` None when <2 net rows.
- Frontend `schemas/hyperliquid.ts`: `hlScorecardRowSchema.avg_net_realized_R: z.number().nullish()`; extracted `hlRMultipleDistributionSchema`; daily-analysis schema gains `rMultipleNet` (nullish object) + `sharpeNet`/`feeDragR` (nullish). `DailyAnalysisCard` leads with Net Avg R + Net Sharpe (gross demoted to a labeled sub-line + fee drag); `StrategyLeaderboardPanel` adds a "Fee R" net-drag column + a "R columns are gross" label. NULL-net → "net n/a"/"n/a" everywhere.
- `vite.config.ts` `test.exclude` now spreads `configDefaults.exclude` + `**/.worktrees/**` + `**/worktrees/**` — `npm run test:ui` no longer sweeps stale worktree copies (matches a clean CI checkout).

---

## exits/time_stop.py  [B1/2026-07-31]
LEGACY_TIME_STOP_KEYS: tuple[str, ...]         # ("time_stop_sec", "time_stop_sec_range") — REFUSED wherever resolved
reject_legacy_time_stop_keys(config: Mapping, context="config") → None   # raises ValueError when a legacy key is present
resolve_time_stop_bars(config: Mapping, context="config") → int          # time_stop_bars (0 = disabled); refuses legacy keys
horizon_seconds(time_stop_bars: int, bar_interval: str) → float          # bars × bar_interval_seconds; 0.0 = disabled; raises on unknown interval
NOTE: the ONE owner of the time-stop concept (Snag #67). Sites: target_planner (plan.time_stop_bars),
HLExecutorAgent (per-position bar_interval), pipeline_backtester, walk_forward, config_adapter._research_frame (derives from live).
shadow_time_stop_sec is deliberately exempt (frozen A/B control, wall-clock by design).

## exits/target_planner.py change  [B1/2026-07-31]
TargetPlan.time_stop_bars: int   # REPLACES time_stop_sec; bars of the strategy's clock, 0 = disabled

## agents/hl_executor_agent.py additions  [B1/2026-07-31]
_OpenPosition.bar_interval: str = "1m"     # the strategy's clock, resolved from registry at fill; published + rehydrated
HLExecutorAgent._time_stop_bars: int       # replaces _time_stop_sec; from resolve_time_stop_bars(tp_cfg)
HLExecutorAgent._bar_interval_for_setup(setup_id) → str     # registry get_meta().bar_interval; unknown → "1m"
HLExecutorAgent._valid_bar_interval(raw) → str              # payload restore validation vs KNOWN_BAR_INTERVALS
Position payload: + "bar_interval"; "time_stop_sec" is now a per-position DERIVED display value.
A time_stop trade-log row additionally carries {time_stop_bars, bar_interval}.

## research/label_generator.py change  [B1/2026-07-31]
max_hold_bars_from_plan(target_plan, default) → int   # signature changed (bar_seconds param dropped); reads plan.time_stop_bars directly

---

## features/funding.py  [B2/2026-07-31]
FUNDING_RATE_PERIOD_HOURS = 8.0        # period the snapshot funding_rate is quoted over (per-8h HL rate)
FUNDING_ACCRUAL_INTERVAL_HOURS = 1.0   # HL's charge cadence (hourly = 8h rate / 8); schema funding_interval_hours pinned to it
funding_side_sign(side: Side | str) → float          # LONG/BUY -1.0, SHORT/SELL +1.0; unknown side raises
accrue_funding_usd(*, side, notional_usd, funding_rate, elapsed_seconds) → float
  # signed P&L (+ = credit); fail-safe 0.0 on None/0/malformed rate, non-positive span/notional
NOTE: the ONE owner of funding accounting (DOC-010 #68 / backtest trap #7). Pure + agent-free.
Consumers: HLExecutorAgent per-cycle accrual, pipeline_backtester._accrue_funding per-bar,
funding_carry cost arithmetic, target_planner._funding_fraction (ex-ante screen).

## agents/hl_executor_agent.py changes  [B2/2026-07-31]
_OpenPosition.funding_usd: float = 0.0             # running signed funding P&L; published + rehydrated
_OpenPosition.funding_last_accrual_ts: float = 0.0 # advances only when a rate was known (gap covered at next known rate)
HLExecutorAgent._accrue_position_funding(pos) → None   # per-management-cycle accrual; never raises
_paper_close_accounting(trade_id, exit_px, funding_usd=0.0)   # reads the ACCUMULATED fact; no terminal recompute
_close_journal_entry(..., funding_usd=0.0) / _journal_net_fields(trade_id, closed, funding_usd=0.0)
_update_trade_log_exit(..., funding_usd=0.0)
_read_features_for_slippage RENAMED → _read_feature_snapshot(symbol) → dict
DELETED: compute_paper_funding_usd, _paper_funding_usd, module _FUNDING_INTERVAL_HOURS (all three module copies + planner's _FUNDING_PERIODS_PER_DAY)

## strategy/fee_floor.py  [C1/2026-07-31]
Pure, no I/O. DELEGATES the floor arithmetic to `exits.stop_engine.min_stop_distance` — never re-implements it.
roster_setup_ids(strategy_config: dict, risk_config: dict) → list[str]
  # strategies_enabled UNION every setup_id across allocator_regime_rules values, deduped + sorted.
  # Pure set algebra over the config dicts (no registry read) → safe to call at pytest COLLECTION time.
stop_floor_bps(bar_interval: str, risk_config: dict) → float
  # min_stop_distance(1.0, {**risk_config, "bar_interval": bar_interval}) * 1e4
fee_floor_violations(strategy_config: dict, risk_config: dict) → list[tuple[str, str, float, float]]
  # (setup_id, bar_interval, floor_bps, required_bps) for each roster strategy whose stop_floor_bps
  # falls under risk_config["fee_floor_stop_mult"] * risk_config["edge_vs_cost_round_trip_bps"].
  # Reads bar_interval via strategy.registry.get_meta — caller must import strategy.plugins first.
DEFAULT_HL_RISK_CONFIG gains `fee_floor_stop_mult: 5.0` — the ROSTER-ADMISSION knob, distinct from the
3.0x entry-stop min_stop_cost_mult. 5.0 * edge_vs_cost_round_trip_bps(12.0) = 60 bps → fee-in-R <= 0.20.
In `_PROCESS_ONLY_KEYS` (config.hl_runtime_defaults) — no research/live-trade consumer, read only by this guard.

## venues/hyperliquid/backfill.py change  [C2/2026-07-31]
_DEFAULT_LOOKBACK_MIN: 600 → 4800 (80 h)
  # The binding HTF warmup constraint is RollingRangeLevels/RollingVolumeProfile's
  # min_bars=RANGE_MIN_BARS_DEFAULT (60): first non-None level needs min_bars+1 = 61 CLOSED bars of the
  # TARGET interval's own cadence (features/range_levels.py) → ~61 h at 1h, ~15 h at 15m. MORE binding
  # than StreamingADX(14)'s ~30 bars, which the Notion premise assumed. 4800 min seeds 80 closed 1h /
  # 320 closed 15m bars (~1.3x headroom). Pinned by tests/unit/test_hl_htf_feature_warmup.py.

## agents/hl_risk_agent.py change  [C2/2026-07-31]
HLRiskAgent._bar_interval(setup_id) — unregistered/legacy fallback (StrategyNotRegisteredError/AttributeError
  → "1m") now emits logger.warning naming the setup_id instead of failing silently. Fallback LOGIC unchanged;
  no change to _max_signal_age_ms, _STALE_INTERVAL_MULTIPLIER=1.5, or any gate width — a make-the-silent-
  path-loud fix (same class as the 06-30 warmup incident / 07-12 P0). Shared by the staleness ceiling,
  _stop_config_for_signal and the no-trade-zone interval scope, so all three inherited it.
  Pinned by tests/unit/test_hl_htf_staleness_gate.py::test_unregistered_setup_id_fallback_is_loud.

## research/htf_feature_builder.py  [C2/2026-07-31]
Research-only (§9). Bit-identical research↔live HTF parity, proven by tests/unit/test_hl_htf_feature_parity.py.
HTF_PARITY_INTERVALS: frozenset[str] = {"15m", "1h"}
  # 4h/1d parity is a follow-up; 5m deliberately excluded, matching features/online.py::_HTF_SNAPSHOT_INTERVALS
HTF_PARITY_FEATURE_KEYS: tuple[str, ...]
  # generic-key HTF set (atr, ema9/20/21, vwap, adx, bb_upper/mid/lower, volume, rel_volume, range_*, vp_*,
  # mark_px) mirroring OnlineFeatureEngine._write_htf_snapshot's per-interval Redis snapshot
  # (hl:features:{sym}:{tf}:latest). Micro/macro keys OUT of scope (live-only write-time overlay).
build_htf(events, interval, *, range_window_bars=..., range_min_bars=..., volume_sma_window=20,
          vp_bins=..., vp_value_area_pct=..., vp_hvn_z=..., vp_lvn_poc_fraction=...) → list[dict]
  # one snapshot per CLOSED `interval` bar, in order. Aggregates 1m Candle events via
  # market_data.candles.CandleAggregator (the live wall-clock bucketing) and advances the SAME per-interval
  # TA family OnlineFeatureEngine._advance_htf_ta runs, via the shared pure features.ta / features.range_levels
  # / features.volume_profile primitives. Raises ValueError for an interval outside HTF_PARITY_INTERVALS.

## research/feature_builder.py addition  [C2/2026-07-31]
ResearchFeatureBuilder.build_htf(events, interval) → list[dict]
  # thin delegate to research.htf_feature_builder.build_htf, threading the instance's TA config
  # (range_window_bars, range_min_bars, volume_sma_window, vp_*) so the HTF indicator family is
  # constructed identically to the 1m path. HTF_PARITY_FEATURE_KEYS / HTF_PARITY_INTERVALS re-exported here.

CORRECTION to `## market_data/candles.py [HL-PR-06/2026-03-09]` above: CandleAggregator already derives
5m/15m/1h/4h/1d, not just 5m/15m as that entry states. KNOWN_BAR_INTERVALS = {1m,5m,15m,1h,4h,1d} and
bar_interval_seconds() are the single sources of truth — unchanged by C2.
