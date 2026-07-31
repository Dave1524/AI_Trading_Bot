"""Config loader — YAML defaults + POLYSCALPER_* env overrides."""

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

from .schema import (
    GlobalConfig,
    TradingConfig,
    RiskConfig,
    LiquidityConfig,
    LearningConfig,
    SystemConfig,
    LLMConfig,
    LoggingConfig,
    RedisConfig,
    DataPipelineConfig,
    HypothesisConfig,
    CostModelConfig,
    TAAgentConfig,
    PlaybookConfig,
    NarrativeAgentConfig,
    ExecutorConfig,
    StorageConfig,
    StrategistConfig,
    ExperimentsConfig,
    HyperliquidConfig,
    ValidationConfig,
)

_DEFAULT_CONFIG_PATH = Path(__file__).parent.parent.parent / "config" / "defaults.yaml"

_KNOWN_TRADING_VENUES = frozenset({"polymarket", "hyperliquid"})


def _parse_trading_venues_env(raw: str) -> list[str]:
    return [s.strip() for s in raw.split(",") if s.strip()]


# Maps env var suffix -> (section, field, cast). Cast is a type constructor or str -> value callable.
_ENV_OVERRIDES: dict[str, tuple[str, str, type | Callable[[str], Any]]] = {
    "MAX_POSITION_PCT": ("risk", "max_position_pct", float),
    "MAX_POSITION_PCT_HARD_CAP": ("risk", "max_position_pct_hard_cap", float),
    "RISK_PER_TRADE_PCT": ("risk", "risk_per_trade_pct", float),
    "DAILY_LOSS_CAP_PCT": ("risk", "daily_loss_cap_pct", float),
    "CONSECUTIVE_LOSS_COOLDOWN_COUNT": ("risk", "consecutive_loss_cooldown_count", int),
    "CONSECUTIVE_LOSS_COOLDOWN_MIN": ("risk", "consecutive_loss_cooldown_min", int),
    "MIN_CONFIDENCE_THRESHOLD": ("risk", "min_confidence_threshold", float),
    "DRAWDOWN_CIRCUIT_BREAKER": ("risk", "drawdown_circuit_breaker", float),
    "STALE_DATA_THRESHOLD_SEC": ("risk", "stale_data_threshold_sec", int),
    "MIN_LIQUIDITY_USD": ("liquidity", "min_liquidity_usd", float),
    "MAX_POSITION_PCT_OF_LIQUIDITY": ("liquidity", "max_position_pct_of_liquidity", float),
    "MAX_IMPACT_PCT": ("liquidity", "max_impact_pct", float),
    "MAX_SLIPPAGE_PCT": ("liquidity", "max_slippage_pct", float),
    "LEARNING_WINDOW_TRADES": ("learning", "learning_window_trades", int),
    "LEARNING_UPDATE_INTERVAL": ("learning", "learning_update_interval", int),
    "LEARNING_MAX_WEIGHT_DELTA": ("learning", "learning_max_weight_delta", float),
    "CYCLE_INTERVAL_SEC": ("system", "cycle_interval_sec", int),
    "CRITICAL_PATH_BUDGET_MS": ("system", "critical_path_budget_ms", int),
    "HEARTBEAT_INTERVAL_SEC": ("system", "heartbeat_interval_sec", int),
    # Story 226: per-feature LLM caps are a dict with no clean single-float env
    # representation, so the old POLYSCALPER_LLM_DAILY_SPEND_CAP_USD override is
    # dropped. Caps are configured via the YAML `llm.llm_daily_spend_caps` block.
    "LLM_TIMEOUT_SEC": ("llm", "llm_timeout_sec", int),
    "LOG_LEVEL": ("logging", "log_level", str),
    "LOG_FORMAT": ("logging", "log_format", str),
    "REDIS_HOST": ("redis", "host", str),
    "REDIS_PORT": ("redis", "port", int),
    "REDIS_DB": ("redis", "db", int),
    "REDIS_PASSWORD": ("redis", "password", str),
    "FEE_BPS_MAKER": ("cost_model", "fee_bps_maker", float),
    "FEE_BPS_TAKER": ("cost_model", "fee_bps_taker", float),
    "GAS_USD_PER_TRADE": ("cost_model", "gas_usd_per_trade", float),
    "PAYOFF_FRACTION": ("cost_model", "payoff_fraction", float),
    "PAPER_DEV_MIN_TICKET_USD": ("executor", "paper_dev_min_ticket_usd", float),
    "TRADING_VENUES": ("trading", "venues", _parse_trading_venues_env),
}

_SECTION_CLASSES = {
    "trading": TradingConfig,
    "risk": RiskConfig,
    "liquidity": LiquidityConfig,
    "learning": LearningConfig,
    "system": SystemConfig,
    "llm": LLMConfig,
    "logging": LoggingConfig,
    "redis": RedisConfig,
    "data_pipeline": DataPipelineConfig,
    "hypotheses": HypothesisConfig,
    "cost_model": CostModelConfig,
    "ta_agent": TAAgentConfig,
    "playbook": PlaybookConfig,
    "narrative_agent": NarrativeAgentConfig,
    "executor": ExecutorConfig,
    "storage": StorageConfig,
    "strategist": StrategistConfig,
    "experiments": ExperimentsConfig,
    "hyperliquid": HyperliquidConfig,
    "validation": ValidationConfig,
}


def _normalize_trading_venues(venues: list[str]) -> list[str]:
    if not venues:
        raise ValueError("trading.venues must be non-empty")
    out: list[str] = []
    for v in venues:
        if v not in _KNOWN_TRADING_VENUES:
            allowed = ", ".join(sorted(_KNOWN_TRADING_VENUES))
            raise ValueError(f"Unknown trading venue: {v!r}; allowed: {allowed}")
        if v not in out:
            out.append(v)
    return out


def _validate_config(config: GlobalConfig) -> None:
    """Validate config values. Raises ValueError on invalid values."""
    from exits.time_stop import reject_legacy_time_stop_keys

    config.trading.venues = _normalize_trading_venues(list(config.trading.venues))
    # The time stop is bars of the strategy's clock (exits/time_stop.py); a YAML
    # still carrying the wall-clock keys fails HERE, at load — a silent map is
    # how flat-seconds behavior would survive the rename (Snag #67).
    reject_legacy_time_stop_keys(
        config.hyperliquid.target_planner_config(),
        context="hyperliquid.exits.target_planner",
    )
    if not (0 < config.risk.max_position_pct <= 1):
        raise ValueError(f"max_position_pct must be in (0, 1], got {config.risk.max_position_pct}")
    if config.risk.max_position_pct > config.risk.max_position_pct_hard_cap:
        raise ValueError("max_position_pct cannot exceed max_position_pct_hard_cap")
    if not (0 < config.risk.risk_per_trade_pct <= 0.05):
        raise ValueError(
            f"risk_per_trade_pct must be in (0, 0.05], got {config.risk.risk_per_trade_pct}"
        )
    if not (0 < config.risk.daily_loss_cap_pct <= 1):
        raise ValueError(f"daily_loss_cap_pct must be in (0, 1], got {config.risk.daily_loss_cap_pct}")
    if not (0 < config.risk.min_confidence_threshold <= 1):
        raise ValueError(f"min_confidence_threshold must be in (0, 1], got {config.risk.min_confidence_threshold}")
    if config.liquidity.min_liquidity_usd <= 0:
        raise ValueError(f"min_liquidity_usd must be positive, got {config.liquidity.min_liquidity_usd}")
    if config.system.critical_path_budget_ms <= 0:
        raise ValueError(f"critical_path_budget_ms must be positive, got {config.system.critical_path_budget_ms}")
    if "default" not in config.llm.llm_daily_spend_caps:
        raise ValueError("llm_daily_spend_caps must include a 'default' fallback key")
    for feature, cap in config.llm.llm_daily_spend_caps.items():
        if cap < 0:
            raise ValueError(
                f"llm_daily_spend_caps[{feature!r}] must be non-negative, got {cap}"
            )
    if not (0 < config.cost_model.payoff_fraction <= 1):
        raise ValueError(
            f"payoff_fraction must be in (0, 1], got {config.cost_model.payoff_fraction}"
        )
    if config.cost_model.gas_usd_per_trade < 0:
        raise ValueError(
            f"gas_usd_per_trade must be non-negative, got {config.cost_model.gas_usd_per_trade}"
        )
    for feature, experiment in config.experiments.features.items():
        if not (0.0 <= experiment.arm_split <= 1.0):
            raise ValueError(
                f"experiments.features[{feature!r}].arm_split must be in [0, 1], "
                f"got {experiment.arm_split}"
            )


def load_config(path: str | Path | None = None) -> GlobalConfig:
    """Load configuration from YAML file with env var overrides.

    1. Load YAML defaults from `path` (or config/defaults.yaml).
    2. Apply POLYSCALPER_* env overrides.
    3. Validate and return GlobalConfig.
    """
    load_dotenv()

    config_path = Path(path) if path else _DEFAULT_CONFIG_PATH
    raw: dict = {}
    if config_path.exists():
        with open(config_path) as f:
            raw = yaml.safe_load(f) or {}

    # REDIS_URL overrides redis section (Docker: redis://redis:6379/0)
    # When set, POLYSCALPER_REDIS_* must not override (Docker uses REDIS_URL)
    redis_url = os.environ.get("REDIS_URL")
    redis_from_url = False
    if redis_url and redis_url.startswith("redis://"):
        from urllib.parse import urlparse
        parsed = urlparse(redis_url)
        raw.setdefault("redis", {})["host"] = parsed.hostname or "localhost"
        raw.setdefault("redis", {})["port"] = parsed.port or 6379
        raw.setdefault("redis", {})["db"] = int((parsed.path or "/0").lstrip("/") or 0)
        raw.setdefault("redis", {})["password"] = parsed.password
        redis_from_url = True

    # Apply env overrides (skip redis section when REDIS_URL was used)
    _redis_suffixes = {"REDIS_HOST", "REDIS_PORT", "REDIS_DB", "REDIS_PASSWORD"}
    for suffix, (section, field_name, cast) in _ENV_OVERRIDES.items():
        if redis_from_url and suffix in _redis_suffixes:
            continue
        env_val = os.environ.get(f"POLYSCALPER_{suffix}")
        if env_val is not None:
            raw.setdefault(section, {})[field_name] = cast(env_val)

    # Build section configs
    sections = {}
    for section_name, cls in _SECTION_CLASSES.items():
        section_data = raw.get(section_name, {})
        sections[section_name] = cls(**section_data)

    config = GlobalConfig(**sections)
    _validate_config(config)
    return config
