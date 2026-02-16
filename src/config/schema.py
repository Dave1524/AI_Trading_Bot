"""Configuration schema — nested dataclasses matching config/defaults.yaml."""

from dataclasses import dataclass, field


@dataclass
class RiskConfig:
    max_position_pct: float = 0.003
    max_position_pct_hard_cap: float = 0.005
    daily_loss_cap_pct: float = 0.03
    consecutive_loss_cooldown_count: int = 5
    consecutive_loss_cooldown_min: int = 15
    min_confidence_threshold: float = 0.58
    drawdown_circuit_breaker: float = 0.05
    stale_data_threshold_sec: int = 30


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
    }


@dataclass
class LLMConfig:
    llm_daily_spend_cap_usd: float = 1.00
    llm_timeout_sec: int = 3
    llm_fallback: str = "rule_based"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    alert_unreachable_min: int = 5
    backoff_base_sec: float = 1.0
    backoff_max_sec: float = 60.0
    task_type_to_model: dict[str, str] = field(default_factory=_default_task_type_to_model)


@dataclass
class LoggingConfig:
    log_level: str = "INFO"
    log_format: str = "json"


@dataclass
class DataPipelineConfig:
    gamma_api_base_url: str = "https://gamma-api.polymarket.com"
    price_feed_primary: str = "binance"
    price_feed_fallback: str | None = None
    market_ids: list[str] = field(default_factory=list)
    price_history_max_points: int = 1000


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
    odds_lag_min_move_bps: float = 10.0
    odds_lag_imbalance_min: float = 0.35
    odds_lag_imbalance_max: float = 0.65
    wyckoff_min_sweep_bps: float = 15.0
    wyckoff_min_reclaim_ratio: float = 0.5
    wyckoff_min_bars: int = 5
    bos_min_break_bps: float = 20.0
    bos_min_retest_ratio: float = 0.5
    bos_min_bars: int = 5
    min_price_bars: int = 10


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
class GlobalConfig:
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
