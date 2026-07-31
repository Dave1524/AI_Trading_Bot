"""Configuration schema — nested dataclasses matching config/defaults.yaml."""

from dataclasses import dataclass, field


@dataclass
class RiskConfig:
    max_position_pct: float = 0.003
    max_position_pct_hard_cap: float = 0.005
    # SPEC-009 S4.2: fraction of equity LOST if a trade hits its stop. Drives
    # fixed-fractional sizing (compute_size_from_stop). ORTHOGONAL to
    # max_position_pct, which is a NOTIONAL ceiling — both apply as min().
    risk_per_trade_pct: float = 0.005
    daily_loss_cap_pct: float = 0.03
    consecutive_loss_cooldown_count: int = 5
    consecutive_loss_cooldown_min: int = 15
    min_confidence_threshold: float = 0.58
    # Story 213 (AGT-03): Risk → TA feedback loop. On a Risk rejection, TA raises
    # its effective confidence threshold by this delta (per rejection), hard-capped
    # so it never exceeds min_confidence_threshold + risk_feedback_threshold_cap.
    risk_feedback_threshold_delta: float = 0.02
    risk_feedback_threshold_cap: float = 0.10
    # Story 223 (AGT-06): when a candidate signal contradicts the open position direction for that symbol, TA raises its effective confidence threshold by this delta before the confidence gate.
    contrarian_signal_delta: float = 0.05
    drawdown_circuit_breaker: float = 0.05
    stale_data_threshold_sec: int = 30
    max_exposure_pct: float = 0.10  # max 10% capital at risk simultaneously
    # SPEC-009 S10/S13 (Story 07): portfolio + sector heat caps in R-units. Heat
    # = sum of open R across positions; sector groups correlated symbols. Gated
    # by HLRiskLimits.check_portfolio_heat / check_sector_heat (COMPUTE+CARRY this
    # wave; enforcement wiring is Story 06).
    max_portfolio_heat_R: float = 4.0  # max simultaneous open R across all positions
    max_sector_heat_R: float = 2.0     # max simultaneous open R within one sector


@dataclass
class LiquidityConfig:
    min_liquidity_usd: float = 5000.0
    max_position_pct_of_liquidity: float = 0.01
    max_impact_pct: float = 0.005
    max_slippage_pct: float = 0.01
    slippage_rolling_window_trades: int = 50
    slippage_alert_pct: float = 0.01
    liquidity_increase_on_breach_multiplier: float = 1.25


@dataclass
class LearningConfig:
    learning_window_trades: int = 250
    learning_update_interval: int = 50
    learning_max_weight_delta: float = 0.05
    ta_default: float = 1.0
    narrative_default: float = 0.0
    learner_default: float = 0.0
    circuit_breaker_win_rate_drop_pct: float = 0.10
    circuit_breaker_stable_trades_to_resume: int = 20
    hold_out_fraction: float = 0.2
    per_setup_weights_enabled: bool = True
    cost_model_slippage_validation_enabled: bool = True
    cost_model_slippage_tolerance_pct: float = 20.0
    # Story 243: champion/challenger shadow evaluation. challenger_enabled is the
    # master switch — OFF by default so the champion keeps updating directly
    # (existing behavior). When ON, a qualifying weight update is staged as a
    # challenger and only promoted to champion after it wins out-of-sample with
    # statistical significance, written through the Story 242 provenance path.
    challenger_enabled: bool = False
    challenger_min_samples: int = 30
    challenger_significance_alpha: float = 0.05
    # Story 244: drift/regime gate on learner adaptation. gate_enabled keeps the
    # machinery active with permissive defaults (thresholds disabled, regime-change
    # pause off) so normal paper operation is unchanged; a malformed regime payload
    # always fails safe (pause). Operators tighten thresholds for live readiness.
    gate_enabled: bool = True
    gate_action: str = "pause"  # pause | revert (revert uses the Story 242 rollback path)
    gate_min_regime_confidence: float = 0.0  # pause when regime confidence below this (0 = off)
    gate_drift_atr_pct_threshold: float = 0.0  # pause on |atr_pct - reference| within a regime (0 = off)
    gate_pause_on_regime_change: bool = False  # pause when active regime != last-update regime


@dataclass
class SystemConfig:
    cycle_interval_sec: int = 300
    critical_path_budget_ms: int = 500
    heartbeat_interval_sec: int = 1
    heartbeat_ttl_sec: int = 5
    redis_reconnect_base_delay_sec: float = 1.0
    redis_reconnect_max_delay_sec: float = 30.0


def _default_task_type_to_model() -> dict[str, str]:
    return {
        "regime_detection": "anthropic/claude-3.5-sonnet",
        "sentiment": "anthropic/claude-3-haiku",
        "reflection": "anthropic/claude-3-haiku",
        "strategy_review": "anthropic/claude-3.5-sonnet",
        "strategy_major_review": "anthropic/claude-sonnet-4-20250514",
    }


def _default_llm_daily_spend_caps() -> dict[str, float]:
    # Story 226: per-feature daily budgets (USD). Unknown feature -> "default".
    return {
        "narrative": 1.00,
        "regime_bias": 1.00,
        "attribution": 1.00,
        "filter": 1.00,
        "default": 1.00,
    }


@dataclass
class LLMConfig:
    llm_daily_spend_caps: dict[str, float] = field(default_factory=_default_llm_daily_spend_caps)
    llm_timeout_sec: int = 3
    llm_fallback: str = "rule_based"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    alert_unreachable_min: int = 5
    backoff_base_sec: float = 1.0
    backoff_max_sec: float = 60.0
    task_type_to_model: dict[str, str] = field(default_factory=_default_task_type_to_model)


@dataclass
class ExperimentConfig:
    """Story 227: per-feature A/B experiment flags."""
    enabled: bool = True
    arm_split: float = 1.0  # fraction of decisions in the "on" arm (0.0–1.0)


@dataclass
class ExperimentsConfig:
    """Story 227: container of per-feature experiment configs keyed by feature name."""
    features: dict[str, ExperimentConfig] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # YAML hands us plain dicts; coerce so cls(**section_data) works in loader.
        self.features = {
            k: v if isinstance(v, ExperimentConfig) else ExperimentConfig(**v)
            for k, v in (self.features or {}).items()
        }


@dataclass
class LoggingConfig:
    log_level: str = "INFO"
    log_format: str = "json"


@dataclass
class DataPipelineConfig:
    gamma_api_base_url: str = "https://gamma-api.polymarket.com"
    clob_api_base_url: str = "https://clob.polymarket.com"  # PR F: CLOB odds source
    clob_ws_url: str = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
    clob_ws_enabled: bool = True  # False = REST-only (no WebSocket)
    price_feed_primary: str = "binance"
    price_feed_fallback: str | None = None
    market_ids: list[str] = field(default_factory=list)
    # When non-empty and market_ids is empty: only keep markets whose event/market slug or question contains any of these (case-insensitive). E.g. ["btc"] for Bitcoin-only.
    market_slug_contains: list[str] = field(default_factory=list)
    price_feeds: dict[str, str] = field(default_factory=lambda: {
        "btc": "wss://stream.binance.com:9443/ws/btcusdt@kline_1m",
        "eth": "wss://stream.binance.com:9443/ws/ethusdt@kline_1m",
        "sol": "wss://stream.binance.com:9443/ws/solusdt@kline_1m",
    })
    price_history_max_points: int = 1000
    lifecycle_prefetch_sec: int = 90
    lifecycle_stop_orders_sec: int = 30
    lifecycle_post_resolution_sec: int = 5
    # PR G: Higher timeframe (1h) price feed WebSocket URLs per asset
    htf_price_feeds: dict[str, str] = field(default_factory=lambda: {
        "btc": "wss://stream.binance.com:9443/ws/btcusdt@kline_1h",
        "eth": "wss://stream.binance.com:9443/ws/ethusdt@kline_1h",
        "sol": "wss://stream.binance.com:9443/ws/solusdt@kline_1h",
    })


@dataclass
class CostModelConfig:
    """STRAT-003: fee schedule, gas, break-even payoff. MVP: load from config only."""
    fee_bps_maker: float = 0.0
    fee_bps_taker: float = 10.0
    gas_usd_per_trade: float = 0.01
    payoff_fraction: float = 0.9  # binary win payoff (e.g. 0.9); Polymarket may need calibration
    target_r_min: float = 0.2
    target_r_max: float = 0.6


@dataclass
class HypothesisConfig:
    """STRAT-001: thresholds for hypothesis detection (deterministic, no hardcoding)."""
    wyckoff_enabled: bool = False       # Wyckoff spring/upthrust disabled — not valid on binary markets
    odds_lag_min_move_bps: float = 30.0  # was 10.0 — tightened for higher conviction
    odds_lag_imbalance_min: float = 0.42  # was 0.35
    odds_lag_imbalance_max: float = 0.58  # was 0.65
    wyckoff_min_sweep_bps: float = 15.0
    wyckoff_min_reclaim_ratio: float = 0.5
    wyckoff_min_bars: int = 5
    bos_min_break_bps: float = 60.0     # was 20.0 — tightened for higher conviction
    bos_min_retest_ratio: float = 0.65  # was 0.50
    bos_min_bars: int = 5
    min_price_bars: int = 10


@dataclass
class TAAgentConfig:
    """SPEC-002: Technical Analyst — indicators, contrarian, latency fallback."""
    rsi_period: int = 14
    ema_fast_period: int = 9
    ema_slow_period: int = 21
    volume_lookback_bars: int = 20
    contrarian_enabled: bool = True
    divergence_threshold_pct: float = 0.05
    max_latency_ms: int = 100
    fallback_indicators: list[str] = field(default_factory=lambda: ["rsi"])
    default_time_horizon_sec: int = 300
    default_order_intent: str = "MAKER_LIMIT"
    min_confidence_threshold: float = 0.58
    primary_price_feed: str = "btc"
    price_interval: str = "1m"
    # PR G: Higher timeframe trend conditioning
    enable_higher_timeframe: bool = True
    higher_timeframe_interval: str = "1h"
    htf_max_points: int = 100
    htf_ema_fast_period: int = 9
    htf_ema_slow_period: int = 21
    htf_bias_max_delta: float = 0.15
    htf_sideways_threshold: float = 0.30
    htf_direction_gate_threshold: float = 0.60
    ta_calibration_enabled: bool = True
    ta_calibration_window: int = 200
    ta_calibration_buckets: int = 10
    # When True, TA agent emits a baseline StrategySignal when no playbook setup
    # is active so the executor still has a candidate signal (paper-mode friendly).
    # Default is False to prefer fully specified playbook setups unless explicitly enabled.
    enable_ta_baseline_fallback: bool = False
    # Baseline-only controls (fallback path)
    # - default_baseline_time_in_trade_exit_sec: early time-stop for losing trades
    # - default_baseline_invalidation_offset: odds offset for structural stop (in price space)
    default_baseline_time_in_trade_exit_sec: int = 90
    default_baseline_invalidation_offset: float = 0.015


@dataclass
class PlaybookConfig:
    """STRAT-002: Playbook — setup priority, daily cap, range/volume/failed-breakout params."""
    setup_priority_order: list[str] = field(default_factory=lambda: ["wyckoff_spring", "upthrust", "bos_retest"])
    daily_trade_cap: int = 50
    min_edge_buffer_bps: float = 5.0
    range_min_bars: int = 5
    range_atr_compression_threshold: float = 0.7
    range_boundary_tolerance_pct: float = 0.002
    range_min_touch_count: int = 2
    breakout_threshold_atr_mult: float = 0.5
    k_bars: int = 3
    breakout_skepticism_factor: float = 0.8
    volume_ma_multiplier: float = 1.0
    volume_ma_bars: int = 20
    low_volume_penalty: float = 0.7
    spring_time_expiry_sec: int = 300
    spring_time_in_trade_exit_sec: int = 120
    upthrust_time_expiry_sec: int = 300
    upthrust_time_in_trade_exit_sec: int = 120
    bos_time_expiry_sec: int = 300
    bos_time_in_trade_exit_sec: int = 120
    default_time_horizon_sec: int = 300
    min_entry_odds_distance: float = 0.04


@dataclass
class NarrativeAgentConfig:
    """SPEC-005: Narrative Detection — async LLM sentiment, social search stub."""
    loop_interval_sec: int = 30             # FR-02: 30-60s async loop
    max_analysis_latency_ms: int = 5000     # NFR-01: skip/neutral if over
    default_fusion_weight: float = 0.0      # FR-03: weight 0 until validated
    sentiment_max_tokens: int = 150         # Keep LLM calls small for cost cap
    sentiment_temperature: float = 0.3      # Low creativity for classification
    signal_ttl_sec: int = 90                # 3x loop interval; stale signals expire
    enabled: bool = True                    # Can disable entire agent
    # AGT-01: cold-start activation floor — narrative may run after this many
    # cumulative resolved trades (default 5; was 10). Kept in sync with YAML.
    narrative_min_trades_for_activation: int = 5
    rag_enabled: bool = True        # AGT-08: ≤ rag_max_turns tool-use loop; False = single-shot analyze_sentiment
    rag_max_turns: int = 3          # AGT-08: bounded loop ceiling (≤3x one call vs narrative $1/day cap)


@dataclass
class ExecutorConfig:
    """SPEC-004: Trader/Executor — paper mode, retry, CLOB adapter control."""
    paper_mode: bool = True                  # FR-09: log only; no CLOB submit
    retry_max: int = 3                       # FR-04, AC-08: max retries then alert
    retry_backoff_base_sec: float = 1.0      # Exponential backoff base
    paper_capital_usd: float = 1000.0        # Simulated capital for paper sizing ($)
    # PR E: max age (sec) for paper positions at startup cleanup; default 2× time_horizon
    stale_position_max_age_sec: int = 600
    # PR-R: When > 0 and paper_mode=True, min ticket (USD) when risk approves but Kelly=0. Never in live.
    paper_dev_min_ticket_usd: float = 0.0
    # Paper-mode cycle interval (sec). Shorter than system 5min so executor catches lifecycle=trading window.
    # 60 = run every minute; avoids missing trades when pipeline/executor align with T-30s transitioning.
    cycle_interval_sec: int = 60


@dataclass
class StorageConfig:
    """SQLite persistence layer — durable storage alongside Redis."""
    sqlite_path: str = "data/polyscalper.db"
    enabled: bool = True


@dataclass
class StrategistConfig:
    """Strategist agent — LLM-powered autonomous parameter tuning."""
    enabled: bool = True
    review_interval_min: int = 30
    major_review_interval_hours: int = 6
    max_changes_per_cycle: int = 3


@dataclass
class TradingConfig:
    """Unified multi-venue routing (Phase 1: schema only; agents unchanged)."""

    venues: list[str] = field(default_factory=lambda: ["polymarket"])


@dataclass
class RedisConfig:
    host: str = "localhost"
    port: int = 6379
    db: int = 0
    password: str | None = None
    socket_timeout: int = 5
    socket_connect_timeout: int = 5
    retry_on_timeout: bool = True
    max_connections: int = 10


@dataclass
class HyperliquidConfig:
    """HL-track config section (SPEC-009 S13).

    Closes the config-accessor landmine: before this section existed in
    ``_SECTION_CLASSES``, the whole ``hyperliquid:`` YAML block was dropped by
    the loader, so stop-engine and sizing keys never reached code. ``exits``
    holds the raw nested sub-dicts (``stop_engine``, ``sizing``); the accessor
    helpers hand a calculator its sub-dict, defaulting to ``{}`` so a missing or
    partial block yields the documented in-calculator defaults (no crash).
    """

    mode: str = "testnet"
    symbols: list[str] = field(default_factory=list)
    exits: dict = field(default_factory=dict)
    # SPEC-009 S10/S13 (Story 07): symbol -> sector label for sector-heat grouping.
    # Data-only surface so the loader accepts the YAML key; the heat engine reads
    # sector assignments from the HL risk config dict (DEFAULT_HL_RISK_CONFIG),
    # so no accessor helper is added here (RESOLVED FACTS).
    sector_assignments: dict = field(default_factory=lambda: {"BTC": "large_cap", "ETH": "large_cap"})

    def stop_engine_config(self) -> dict:
        """Sub-dict for exits.stop_engine.compute_stop_plan (SPEC-009 S3)."""
        return dict(self.exits.get("stop_engine") or {})

    def sizing_config(self) -> dict:
        """Sub-dict for risk.hl_sizing.compute_size_from_stop (SPEC-009 S4)."""
        return dict(self.exits.get("sizing") or {})

    def target_planner_config(self) -> dict:
        """Sub-dict for exits.target_planner.compute_target_plan (SPEC-009 S5)."""
        return dict(self.exits.get("target_planner") or {})


@dataclass
class ValidationConfig:
    """SPEC-009 S11 offline pre-live validation gate (Story 08).

    Thresholds follow SPEC-009 S11.1 (walk-forward) and S11.2 (Monte-Carlo ruin)
    acceptance criteria, which OVERRIDE the looser values in the Story-08 brief
    body. The brief proposed ``max_ruin_20pct=0.05`` and a 60%-of-windows pass
    rule; SPEC mandates the stricter set below: P(dd>10%)<0.05 AND P(dd>20%)<0.01
    AND P(ruin@50%)<0.001, with positive net expectancy in ALL out-of-sample
    folds (>=3). Pure config — read by the CLI/report only; the pure simulation
    modules take explicit float params (no config coupling).
    """

    # Monte-Carlo ruin (SPEC-009 S11.2)
    n_sims: int = 10_000
    n_trades_mc: int = 1000          # S11.2 pseudocode: simulate_N_trades(1000)
    mc_seed: int = 42
    ruin_threshold: float = 0.50     # S11.2: ruin = 50% equity loss
    max_ruin_10pct: float = 0.05     # S11.2: P(drawdown > 10%) < 0.05
    max_ruin_20pct: float = 0.01     # S11.2: P(drawdown > 20%) < 0.01
    max_ruin_50pct: float = 0.001    # S11.2: P(ruin at 50% loss) < 0.001
    # Walk-forward (SPEC-009 S11.1)
    window_days: int = 30
    step_days: int = 7
    in_sample_frac: float = 0.70     # S11.1: 70% in-sample / 30% out-of-sample
    min_trades_for_gate: int = 30
    min_windows: int = 3             # S11.1: minimum 3 folds
    min_passing_windows_frac: float = 1.0  # S11.1: positive net E in ALL OOS folds
    # Costs (SPEC-009 S11.1: 0.035% maker / 0.1% taker [VERIFY HL fee schedule])
    fee_bps_taker: float = 10.0
    fee_bps_maker: float = 3.5
    # The ACCRUAL CADENCE (HL charges hourly: 1/8 of the 8h-quoted rate per hour),
    # NOT the 8h rate period — features/funding.py owns both quantities and a test
    # pins this default to FUNDING_ACCRUAL_INTERVAL_HOURS.
    funding_interval_hours: float = 1.0
    entry_slip_bps: float = 1.0
    stop_slip_bps: float = 2.0
    target_slip_bps: float = 1.0
    report_dir: str = "reports/validation"


@dataclass
class GlobalConfig:
    trading: TradingConfig = field(default_factory=TradingConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    liquidity: LiquidityConfig = field(default_factory=LiquidityConfig)
    learning: LearningConfig = field(default_factory=LearningConfig)
    system: SystemConfig = field(default_factory=SystemConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    redis: RedisConfig = field(default_factory=RedisConfig)
    data_pipeline: DataPipelineConfig = field(default_factory=DataPipelineConfig)
    hypotheses: HypothesisConfig = field(default_factory=HypothesisConfig)
    cost_model: CostModelConfig = field(default_factory=CostModelConfig)
    ta_agent: TAAgentConfig = field(default_factory=TAAgentConfig)
    playbook: PlaybookConfig = field(default_factory=PlaybookConfig)
    narrative_agent: NarrativeAgentConfig = field(default_factory=NarrativeAgentConfig)
    executor: ExecutorConfig = field(default_factory=ExecutorConfig)
    storage: StorageConfig = field(default_factory=StorageConfig)
    strategist: StrategistConfig = field(default_factory=StrategistConfig)
    experiments: ExperimentsConfig = field(default_factory=ExperimentsConfig)
    hyperliquid: HyperliquidConfig = field(default_factory=HyperliquidConfig)
    validation: ValidationConfig = field(default_factory=ValidationConfig)
