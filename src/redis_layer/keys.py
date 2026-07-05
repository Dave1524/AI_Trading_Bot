"""Redis key templates and registry for PolyScalper AI.

All agents MUST use these functions to construct keys — never build keys manually.
"""


def market_odds(market_id: str) -> str:
    return f"market:{market_id}:odds"


def market_liquidity(market_id: str) -> str:
    return f"market:{market_id}:liquidity"


def price_feed(symbol: str, interval: str) -> str:
    return f"price:{symbol}:{interval}"


def signal_ta(market_id: str) -> str:
    return f"signal:ta:{market_id}"


def signal_narrative(market_id: str) -> str:
    return f"signal:narrative:{market_id}"


def risk_portfolio() -> str:
    return "risk:portfolio"


def trade_log(trade_id: str) -> str:
    return f"trade:log:{trade_id}"


def trade_pending(market_id: str) -> str:
    """Hash: lightweight pending position snapshot for dashboard visibility.

    Written at paper position open; deleted at settlement.
    Fields: trade_id, market_id, direction, size, entry_odds,
            entry_time, setup_id, order_intent, status='open'
    """
    return f"trade:pending:{market_id}"


def learner_weights_current() -> str:
    return "learner:weights:current"


def learner_weights_current_regime(regime: str) -> str:
    """Hash (LearnerWeights shape) for one regime's active weights.

    regime in the 5 Polymarket labels emitted by system:regime:current.regime:
    trending_up | trending_down | ranging | volatile | unknown.
    NOT the HL 3-state set — this is Polymarket only (Story 232).
    """
    return f"learner:weights:current:{regime}"


def learner_weights_default() -> str:
    """Hash (LearnerWeights shape): cold-start seed copied into each regime key."""
    return "learner:weights:default"


def learner_weights_history() -> str:
    return "learner:weights:history"


def learner_baseline() -> str:
    return "learner:baseline"


def learner_health() -> str:
    return "learner:health"


def learner_challenger_current() -> str:
    """JSON string: the staged challenger weight set under shadow evaluation (Story 243).

    Shape: {challenger_id, weights, champion_weights, regime, staged_after_ts,
    staged_after_trade_id, staged_at, sampled_opportunity_ids}. Absent = no active
    challenger. Never read by the executor/strategist — champion stays
    learner:weights:current. Promotion writes the champion through the Story 242
    provenance path and clears this key.
    """
    return "learner:challenger:current"


def learner_challenger_evaluations() -> str:
    """List of JSON entries: paired shadow samples + promotion/rejection decisions
    (Story 243). Each entry has a "type" field (sample | promotion | rejection).
    Capped to the most recent entries. Durable evidence mirror; SQLite is the
    queryable source of truth.
    """
    return "learner:challenger:evaluations"


def learner_gate_state() -> str:
    """JSON string: learner drift/regime gate state (Story 244).

    Shape: {status, reason, regime, drift_score, ts, action, ref_regime,
    ref_atr_pct}. status in ok|pause|revert. Written by MetaLearnerAgent before
    any weight mutation; read by the dashboard for operator visibility. The gate
    only blocks LEARNING — it never touches deterministic risk caps, circuit
    breakers, stale-data halt, or kill switches.
    """
    return "learner:gate:state"


def system_health(agent_name: str) -> str:
    return f"system:health:{agent_name}"


def system_data_stale() -> str:
    """Key for data staleness flag: '0' = fresh, '1' = stale (trading halted)."""
    return "system:data_stale"


def pipeline_active_market_ids() -> str:
    """Key for pipeline's current market ID list (JSON array). When market_ids is empty, TA/Risk/Executor read this."""
    return "pipeline:active_market_ids"


def system_regime_current() -> str:
    """Current market regime (JSON: {regime, volatility_bucket, confidence, atr_pct, timestamp})."""
    return "system:regime:current"


def strategist_overrides() -> str:
    """Strategist parameter overrides (JSON hash)."""
    return "strategist:overrides"


def pipeline_lifecycle() -> str:
    """Market lifecycle state (JSON: {state, market_id, next_market_id, resolution_time})."""
    return "pipeline:lifecycle"


def market_resolution(market_id: str) -> str:
    """Resolution result for a market."""
    return f"market:{market_id}:resolution"


def executor_last_trade(market_id: str) -> str:
    """TTL key marking that market was already traded this cycle. Expires after cycle_interval_sec."""
    return f"executor:last_trade:{market_id}"


def paper_position(market_id: str) -> str:
    """Open paper trade position pending settlement. TTL = time_horizon_sec * 2."""
    return f"paper:position:{market_id}"


def ta_calibration(market_id: str) -> str:
    """Hash: bucket_N_wins, bucket_N_total for N in 0..(buckets-1)."""
    return f"ta:calibration:{market_id}"


def learner_weights_per_setup(setup_id: str) -> str:
    """Hash: per-setup learner weight vector."""
    return f"learner:weights:per_setup:{setup_id}"


def latency_events_stream() -> str:
    """Redis Stream for agent latency events (rolling 1000-entry window)."""
    return "latency:events"


def risk_events() -> str:
    """Sorted set of risk veto events (score=ts). Keep last 500."""
    return "risk:events"


def system_metrics_llm_calls() -> str:
    """Redis Stream of per-call LLM cost records (rolling 1000-entry window).

    Fields: feature, cost_usd, decision_id, timestamp, experiment_arm (on|off|control).
    """
    return "system:metrics:llm_calls"


def system_metrics_llm_returns(feature: str) -> str:
    """Sorted set per feature: raw per-decision return/cost/arm samples.

    Source of truth for rolling Sharpe + per-arm A/B series. score=timestamp,
    member='{decision_id}|{pnl_pct:.6f}|{cost_usd:.6f}|{arm}'. Capped at 1000.
    """
    return f"system:metrics:llm_returns:{feature}"


def system_metrics_llm_value_per_dollar(feature: str) -> str:
    """Sorted set per feature: rolling-Sharpe/cost SNAPSHOT series.

    member='{decision_id}|{value_per_dollar:.6f}', score=timestamp. Capped at 1000.
    """
    return f"system:metrics:llm_value_per_dollar:{feature}"


def system_metrics_llm_cost_per_decision() -> str:
    """Hash: rolling per-decision LLM cost snapshot for the dashboard.

    Fields (written best-effort by the consumer): last_cost_usd, last_market_id,
    last_turns, decisions, cumulative_usd, ts. New in Story 233a; no writer ships
    in 233a (the NarrativeAgent RAG loop in 233b writes it).
    """
    return "system:metrics:llm_cost_per_decision"


def executor_metrics() -> str:
    """Hash of executor fill/reject/slippage counters."""
    return "executor:metrics"


def executor_decisions() -> str:
    """Redis Stream of executor trade decisions (taken/skipped + reasons)."""
    return "executor:decisions"


def metrics_latency_cycle() -> str:
    """Sorted set: member=latency_ms (str), score=epoch_ts. Capped at 1000."""
    return "metrics:latency:cycle"


def metrics_latency_settlement() -> str:
    """Sorted set: member=latency_ms (str), score=epoch_ts. Capped at 1000."""
    return "metrics:latency:settlement"


def hl_dedupe(stream: str, symbol: str) -> str:
    """Redis SET for Hyperliquid trade deduplication. TTL=3600s."""
    return f"hl:dedupe:{stream}:{symbol}"


def hl_stream(symbol: str, event_type: str) -> str:
    """Redis Stream for Hyperliquid domain events."""
    return f"hl:stream:{symbol}:{event_type}"


def hl_latency(stage: str) -> str:
    """Sorted set for HL per-stage latency samples (score=latency_ms, cap=1000)."""
    return f"hl:latency:{stage}"


def hl_features(symbol: str) -> str:
    """Redis string key for the latest feature snapshot for a symbol (JSON payload)."""
    return f"hl:features:{symbol}:latest"


def hl_features_interval(symbol: str, interval: str) -> str:
    """Per-interval feature snapshot (generic keys, no tf suffix) for HTF strategies.

    Written by OnlineFeatureEngine on each interval's bar close.
    Carries the same feature keys (adx, atr, range_*, ...) computed from that
    timeframe's TA so HTF strategies read generic names and get interval-appropriate
    values. The 1m snapshot at hl_features() is unchanged (suffixed keys).
    """
    return f"hl:features:{symbol}:{interval}:latest"


def hl_bar_close(symbol: str) -> str:
    """Pub/sub channel for M1 bar close notifications."""
    return f"hl:bar_close:{symbol}"


def hl_closed_candles(symbol: str, timeframe: str) -> str:
    """Sorted set of closed OHLCV bars (score=exchange_ts_ms, member=JSON candle).

    Written by OnlineFeatureEngine on every bar close for 1m/5m/15m.
    Trimmed to 500 entries. Used by the candle API to avoid REST fallback.
    """
    return f"hl:closed_candles:{symbol}:{timeframe}"


def hl_kill_switch() -> str:
    """String: '1' = kill switch active (halt trading), '0' = inactive."""
    return "hl:kill_switch"


def hl_kill_switch_reason() -> str:
    """String: human-readable reason for kill switch activation."""
    return "hl:kill_switch:reason"


def hl_circuit_breaker_state() -> str:
    """Hash: circuit breaker state (consecutive_rejects, slippage_history, ws_disconnect_times, tripped_at, trip_reason)."""
    return "hl:circuit_breaker:state"


def hl_engine_lock() -> str:
    """String: singleton engine lock — JSON {hostname, pid, started_at}, TTL + heartbeat.

    Writer: run_hl.py (HLEngineLock) at startup. A second engine instance —
    local process or Docker hl_engine container — must refuse to start while
    this key is live; both consuming hl:signals:* double-executes every signal.
    """
    return "hl:engine:lock"


def hl_signals(symbol: str) -> str:
    """Redis Stream for HL trading signals. Published by strategy layer."""
    return f"hl:signals:{symbol}"


def regime_current(symbol: str) -> str:
    """JSON string: {regime, adx, atr_pct, atr_percentile, confidence, symbol, ts_ms}.

    Writer: RegimeClassifierAgent (HL, publish-only). Readers: none on first ship.
    """
    return f"hl:regime:current:{symbol}"


def hl_risk_approved(symbol: str) -> str:
    """Redis Stream: risk-approved signals (HLRiskAgent → HLExecutorAgent)."""
    return f"hl:risk_approved:{symbol}"


def hl_stream_cursor(consumer: str) -> str:
    """Hash: durable last-processed stream id per symbol for a stream consumer.

    Field = symbol, value = last-processed stream entry id (e.g. ``"170-0"``).
    Persisted so a restart (deploy / crash / lock-steal) resumes strictly AFTER
    the last PROCESSED id instead of skipping every entry emitted while down
    (WI-1 signal durability). Consumers: ``"risk"`` (hl:signals→Risk) and
    ``"executor"`` (hl:risk_approved→Executor). A staleness filter still
    ACK-skips entries older than the freshness window on resume.
    """
    return f"hl:stream_cursor:{consumer}"


def hl_risk_feedback(symbol: str) -> str:
    """Hash: one-way A2A feedback Risk → TA. {reason, confidence, ts_ms}; TTL 300s.

    Writer: HLRiskAgent (on every reject). Reader: HLTAAgent (at cycle start).
    One-way only — TA never writes it, Risk never reads it.
    """
    return f"hl:risk:feedback:{symbol}"


def hl_executor_realized_pnl() -> str:
    """String: daily realized PnL in USD (written by HLExecutorAgent)."""
    return "hl:executor:realized_pnl"


def hl_executor_positions() -> str:
    """String: JSON dict of open positions per symbol (written by HLExecutorAgent)."""
    return "hl:executor:positions"


def hl_trade_log(trade_id: str) -> str:
    """Hash: HL paper trade execution record (mirrors Polymarket trade:log field names)."""
    return f"hl:trade_log:{trade_id}"


def hl_monitoring_metrics() -> str:
    """Hash: HL monitoring counters (fills_total, rejects_total, signals_total, etc.)."""
    return "hl:monitoring:metrics"


def hl_executor_paused() -> str:
    """String: '1' = HL trading paused (session drawdown breach). TTL = seconds to next 00:00 UTC.

    Writer: HLExecutorAgent. Reader: HLRiskAgent (vetoes new entries; never blocks exits).
    """
    return "hl:executor:paused"


def hl_executor_session_baseline() -> str:
    """String: 'YYYY-MM-DD|<equity_usd>' — session-start realized+unrealized equity baseline.

    TTL = seconds to next 00:00 UTC. Writer+Reader: HLExecutorAgent only (restart survival).
    """
    return "hl:executor:session_baseline"


def hl_executor_reset_request() -> str:
    """String: '1' = operator asked to clear the session-drawdown pause (short TTL).

    Writer: reset_hl_trading_halt() (CLI + /hl/reset-halt route). Reader+consumer:
    HLExecutorAgent — on the next cycle it drops its in-memory session baseline and
    clears hl:executor:paused, then deletes this marker. Without it, a Redis-only
    DEL of hl:executor:paused re-arms within ~1s from the live engine's in-memory
    baseline, so the UI reset button was a no-op against a running engine.
    """
    return "hl:executor:reset_request"


def hl_executor_shadow_exits() -> str:
    """String: JSON dict of open shadow-exit positions per symbol (written by HLExecutorAgent).

    Serializes ShadowBookkeeper state for restart survival.  Same rehydrate_positions
    knob gates both this key and hl:executor:positions.
    """
    return "hl:executor:shadow_exits"


def hl_journal_summary() -> str:
    """String: cached per-setup/per-regime R-expectancy summary (SPEC-009 S7).

    No writer ships in Story 01 — the /hl/journal/summary route reads SQLite directly.
    Reserved for an optional Redis cache in a later story.
    """
    return "hl:journal:summary"


def hl_daily_analysis(date: str) -> str:
    """String: frozen end-of-day trade-analysis snapshot for one Europe/Amsterdam day.

    ``date`` is an ISO ``YYYY-MM-DD`` Amsterdam calendar date. Value is the JSON of
    HLDailyAnalysisResponse. Writer: scripts/analyze_hl_daily.py (systemd daily timer).
    Reader: GET /hl/daily-analysis (stored snapshot for past days; live recompute when
    a day has no snapshot yet).
    """
    return f"hl:daily_analysis:{date}"


def hl_manual_intent(symbol: str) -> str:
    """Redis Stream of operator manual-intent requests (UI → executor; Phase 3 Slice C).

    Fields (all strings): intent_id, action (close | partial_close | stop_breakeven |
    adjust_stop | adjust_target), pct, stop_px, target_px, ts_ms. The executor is the
    ONLY consumer — it validates inline via HLRiskLimits and applies or rejects.
    """
    return f"hl:manual_intent:{symbol}"


def hl_manual_intent_ack(symbol: str) -> str:
    """Hash: latest manual-intent ack for a symbol (executor → UI ToastAck).

    Fields: intent_id, action, status (applied | rejected), reason, ts_ms.
    Last-wins per symbol; the UI matches on intent_id.
    """
    return f"hl:manual_intent_ack:{symbol}"


def hl_allocator_config() -> str:
    """JSON string: current portfolio allocation snapshot from the slow-loop allocator.

    Writer: HLAllocatorAgent (off critical path, ~300s). Readers: HLRiskAgent
    (per-cycle, cached + fail-safe to floor) and the dashboard risk-contribution view.
    Shape: AllocationConfig.to_json() — {allocator_id, ts_ms, source, regime_by_symbol,
    active{setup_id:bool}, weights{setup_id:float}, families{setup_id:str}}.
    """
    return "hl:allocator:current_config"


def hl_funding_predicted(symbol: str) -> str:
    """String (JSON): predicted next funding rate for a symbol (HTF carry sleeve B2).

    Value: {predicted_funding_rate: float|None, ts_ms: int}. Writer: FundingFeed
    (data-pipeline slow poll). Readers: OnlineFeatureEngine (surfaces into the
    feature snapshot) + the Funding Carry strategy.
    """
    return f"hl:funding:{symbol}:predicted"


def hl_funding_history(symbol: str) -> str:
    """String (JSON): cumulative realised funding over the lookback window (B2).

    Value: {cumulative_funding: float, funding_interval_count: int, ts_ms: int}.
    Writer: FundingFeed. Readers: the carry strategy + journal/backtest accounting.
    """
    return f"hl:funding:{symbol}:history"


def hl_active_trades(symbol: str) -> str:
    """Hash: active-trade lifecycle state keyed by trade_id (SPEC-009 S1; Story 06).

    RESERVED. No writer ships in Story 06 — the executor tracks active trades
    in-process. Persisting in-flight ActiveTrade state (stop/target order ids,
    lifecycle) here for cross-restart recovery (SPEC-009 S9.1 "position exists
    without stop on restart") is a documented follow-up.
    """
    return f"hl:active_trades:{symbol}"


# Registry: pattern -> Redis type (for documentation and validation)
KEY_REGISTRY: dict[str, str] = {
    "pipeline:active_market_ids": "string",
    "system:data_stale": "string",
    "market:{id}:odds": "hash",
    "market:{id}:liquidity": "string",
    "price:{symbol}:{interval}": "sorted_set",
    "signal:ta:{market_id}": "hash",
    "signal:narrative:{market_id}": "hash",
    "risk:portfolio": "hash",
    "trade:log:{trade_id}": "hash",
    "trade:pending:{market_id}": "hash",
    "learner:weights:current": "hash",
    "learner:weights:current:{regime}": "hash",
    "learner:weights:default": "hash",
    "learner:weights:history": "list",
    "learner:baseline": "hash",
    "learner:health": "hash",
    "system:health:{agent}": "string",
    "system:regime:current": "string",
    "strategist:overrides": "string",
    "pipeline:lifecycle": "string",
    "market:{id}:resolution": "string",
    "executor:last_trade:{market_id}": "string",
    "paper:position:{market_id}": "hash",
    "ta:calibration:{market_id}": "hash",
    "learner:weights:per_setup:{setup_id}": "hash",
    "learner:challenger:current": "string",
    "learner:challenger:evaluations": "list",
    "learner:gate:state": "string",
    "latency:events": "stream",
    "risk:events": "sorted_set",
    "system:metrics:llm_calls": "stream",
    "system:metrics:llm_returns:{feature}": "sorted_set",
    "system:metrics:llm_value_per_dollar:{feature}": "sorted_set",
    "system:metrics:llm_cost_per_decision": "hash",
    "executor:metrics": "hash",
    "metrics:latency:cycle": "sorted_set",
    "metrics:latency:settlement": "sorted_set",
    "executor:decisions": "stream",
    "hl:dedupe:{stream}:{symbol}": "set",
    "hl:stream:{symbol}:{event_type}": "stream",
    "hl:latency:{stage}": "sorted_set",
    "hl:features:{symbol}:latest": "string",
    "hl:bar_close:{symbol}": "pubsub",
    "hl:kill_switch": "string",
    "hl:kill_switch:reason": "string",
    "hl:circuit_breaker:state": "hash",
    "hl:engine:lock": "string",
    "hl:signals:{symbol}": "stream",
    "hl:regime:current:{symbol}": "string",
    "hl:risk_approved:{symbol}": "stream",
    "hl:stream_cursor:{consumer}": "hash",
    "hl:risk:feedback:{symbol}": "hash",
    "hl:executor:realized_pnl": "string",
    "hl:executor:positions": "string",
    "hl:trade_log:{trade_id}": "hash",
    "hl:monitoring:metrics": "hash",
    "hl:executor:paused": "string",
    "hl:executor:session_baseline": "string",
    "hl:executor:reset_request": "string",
    "hl:journal:summary": "string",
    "hl:daily_analysis:{date}": "string",
    "hl:active_trades:{symbol}": "hash",
    "hl:manual_intent:{symbol}": "stream",
    "hl:manual_intent_ack:{symbol}": "hash",
    "hl:executor:shadow_exits": "string",
    "hl:allocator:current_config": "string",
    "hl:funding:{symbol}:predicted": "string",
    "hl:funding:{symbol}:history": "string",
}
