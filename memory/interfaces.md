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

## monitoring/latency.py  [HL-PR-14/2026-03-05]
VALID_STAGES: frozenset[str]  # {"ingest", "feature", "signal", "risk", "oms", "fill", "e2e"}
DEFAULT_BUDGETS: dict[str, float]  # ingest=50, feature=10, signal=20, risk=20, oms=50, fill=100, e2e=200
compute_percentiles(values: list[float]) → dict  # {p50, p95, p99, max, count}; empty→all 0.0, count=0
LatencyTracker(redis_ops: RedisOperations)
  .record(stage: str, latency_ms: float) → None   # sorted_set_add(hl:latency:{stage}, {member: score}); trim 1000
  .get_percentiles(stage: str) → dict              # returns compute_percentiles of sorted set scores
  .check_budgets(budgets: dict | None) → list[str] # returns breached stage names where P95 > budget; logs WARNING

---

## market_data/collector.py  [HL-PR-04/2026-03-05]
MarketDataCollector(ws_client: HLWebSocketClient, raw_writer: RawWriter, redis_ops: RedisOperations)
  .start() → None (async)   # set _running=True; start _staleness_loop task; await ws_client.connect()
  .stop() → None (async)    # set _running=False; await ws_client.disconnect(); cancel staleness task
  ._on_message(event, snapshot: bool = False) → None
    # None events dropped; update _last_event_ts; event.to_dict() → raw_writer.write() + stream_add()
    # stream = type(event).__name__.lower()  e.g. "trade", "l2book", "candle", "oi"
    # fields all str() for Redis Stream
  ._check_staleness() → None  # time.time() - _last_event_ts > 30s → string_set(system_data_stale(), "1")
  ._staleness_loop() → None (async)  # while _running: _check_staleness(); sleep(5s)

---

## venues/hyperliquid/normalize.py  [HL-PR-03/2026-03-04]
normalize_message(raw: dict) → Trade | L2Book | Candle | OI | None
  Channel routing:
    "trades"         → Trade (first item; None if list empty)
    "l2Book"         → L2Book (levels[0]=bids, levels[1]=asks; px/sz as float)
    "candle"         → Candle (timeframe from data["i"]: "1m"→M1, "5m"→M5, "15m"→M15)
    "activeAssetCtx" → OI (open_interest from ctx["openInterest"]; exchange_ts=now_ms)
    "bbo" | "pong"   → None
    anything else    → None
  Side mapping: "B"→Side.LONG ("Buy"), "A"→Side.SHORT ("Ask/Sell")
  All field parsing wrapped in try/except (KeyError, ValueError, TypeError, IndexError) → None

