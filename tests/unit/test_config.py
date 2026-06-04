"""Unit tests for config loader — defaults, env overrides, validation (AC-04)."""

import os
import pytest
from config.loader import load_config
from config.schema import GlobalConfig


class TestConfigDefaults:
    """AC-04: Verify canonical parameter names and defaults from SPEC-000."""

    def test_load_defaults(self, default_config):
        cfg = default_config
        assert isinstance(cfg, GlobalConfig)

        # Risk defaults
        assert cfg.risk.max_position_pct == 0.003
        assert cfg.risk.max_position_pct_hard_cap == 0.005
        assert cfg.risk.daily_loss_cap_pct == 0.03
        assert cfg.risk.consecutive_loss_cooldown_count == 5
        assert cfg.risk.consecutive_loss_cooldown_min == 15
        assert cfg.risk.min_confidence_threshold == 0.58
        assert cfg.risk.drawdown_circuit_breaker == 0.05
        assert cfg.risk.stale_data_threshold_sec == 30

    def test_liquidity_defaults(self, default_config):
        cfg = default_config
        assert cfg.liquidity.min_liquidity_usd == 5000.0
        assert cfg.liquidity.max_position_pct_of_liquidity == 0.01
        assert cfg.liquidity.max_impact_pct == 0.005
        assert cfg.liquidity.max_slippage_pct == 0.01

    def test_learning_defaults(self, default_config):
        cfg = default_config
        assert cfg.learning.learning_window_trades == 250
        assert cfg.learning.learning_update_interval == 50
        assert cfg.learning.learning_max_weight_delta == 0.05

    def test_system_defaults(self, default_config):
        cfg = default_config
        assert cfg.system.cycle_interval_sec == 300
        assert cfg.system.critical_path_budget_ms == 500
        assert cfg.system.heartbeat_interval_sec == 1
        assert cfg.system.heartbeat_ttl_sec == 5

    def test_llm_defaults(self, default_config):
        cfg = default_config
        # Story 226: per-feature daily spend caps replace the scalar cap.
        caps = cfg.llm.llm_daily_spend_caps
        assert set(caps) == {"narrative", "regime_bias", "attribution", "filter", "default"}
        assert caps["default"] == 1.00
        assert caps["narrative"] == 1.00
        assert caps["regime_bias"] == 1.00
        assert caps["attribution"] == 1.00
        assert caps["filter"] == 1.00
        assert cfg.llm.llm_timeout_sec == 3
        assert cfg.llm.llm_fallback == "rule_based"
        assert cfg.llm.openrouter_base_url == "https://openrouter.ai/api/v1"
        assert cfg.llm.alert_unreachable_min == 5
        assert cfg.llm.task_type_to_model["regime_detection"] == "anthropic/claude-3.5-sonnet"
        assert cfg.llm.task_type_to_model["sentiment"] == "anthropic/claude-3-haiku"

    def test_redis_defaults(self, default_config):
        cfg = default_config
        assert cfg.redis.host == "localhost"
        assert cfg.redis.port == 6379
        assert cfg.redis.max_connections == 10

    def test_data_pipeline_defaults(self, default_config):
        cfg = default_config
        assert cfg.data_pipeline.gamma_api_base_url == "https://gamma-api.polymarket.com"
        assert cfg.data_pipeline.price_feed_primary == "binance"
        assert cfg.data_pipeline.price_feed_fallback is None
        assert cfg.data_pipeline.market_ids == []
        assert cfg.data_pipeline.price_history_max_points == 1000

    def test_cost_model_defaults(self, default_config):
        """STRAT-003: cost_model section loads with canonical defaults."""
        cfg = default_config
        assert cfg.cost_model.fee_bps_maker == 0.0
        assert cfg.cost_model.fee_bps_taker == 10.0
        assert cfg.cost_model.gas_usd_per_trade == 0.01
        assert cfg.cost_model.payoff_fraction == 0.9
        assert cfg.cost_model.target_r_min == 0.2
        assert cfg.cost_model.target_r_max == 0.6

    def test_ta_agent_defaults(self, default_config):
        """SPEC-002: ta_agent section loads with canonical defaults."""
        cfg = default_config
        ta = cfg.ta_agent
        assert ta.rsi_period == 14
        assert ta.ema_fast_period == 9
        assert ta.ema_slow_period == 21
        assert ta.volume_lookback_bars == 20
        assert ta.contrarian_enabled is True
        assert ta.divergence_threshold_pct == 0.05
        assert ta.max_latency_ms == 100
        assert ta.fallback_indicators == ["rsi"]
        assert ta.default_time_horizon_sec == 300
        assert ta.default_order_intent == "MAKER_LIMIT"
        assert ta.min_confidence_threshold == 0.58


class TestExperimentsConfig:
    """Story 227: experiments.features.{feature}.{enabled,arm_split} A/B section."""

    def test_narrative_experiment_seeded(self, default_config):
        cfg = default_config
        narrative = cfg.experiments.features["narrative"]
        assert narrative.enabled is True
        assert narrative.arm_split == 1.0

    def test_missing_feature_has_no_entry(self, default_config):
        cfg = default_config
        assert "regime_bias" not in cfg.experiments.features

    def test_features_coerced_from_dicts(self, tmp_path):
        """YAML hands plain dicts; __post_init__ coerces to ExperimentConfig."""
        from config.schema import ExperimentConfig
        yaml_content = """
experiments:
  features:
    narrative:
      enabled: false
      arm_split: 0.5
"""
        config_file = tmp_path / "exp.yaml"
        config_file.write_text(yaml_content)
        cfg = load_config(config_file)
        narrative = cfg.experiments.features["narrative"]
        assert isinstance(narrative, ExperimentConfig)
        assert narrative.enabled is False
        assert narrative.arm_split == 0.5

    def test_arm_split_above_one_raises(self, tmp_path):
        yaml_content = """
experiments:
  features:
    narrative:
      enabled: true
      arm_split: 1.5
"""
        config_file = tmp_path / "exp_high.yaml"
        config_file.write_text(yaml_content)
        with pytest.raises(ValueError, match="arm_split"):
            load_config(config_file)

    def test_arm_split_below_zero_raises(self, tmp_path):
        yaml_content = """
experiments:
  features:
    narrative:
      enabled: true
      arm_split: -0.1
"""
        config_file = tmp_path / "exp_low.yaml"
        config_file.write_text(yaml_content)
        with pytest.raises(ValueError, match="arm_split"):
            load_config(config_file)


class TestEnvOverrides:
    def test_env_override_risk(self, monkeypatch):
        monkeypatch.setenv("POLYSCALPER_MAX_POSITION_PCT", "0.001")
        monkeypatch.setenv("POLYSCALPER_DAILY_LOSS_CAP_PCT", "0.02")
        cfg = load_config()
        assert cfg.risk.max_position_pct == 0.001
        assert cfg.risk.daily_loss_cap_pct == 0.02

    def test_env_override_redis(self, monkeypatch):
        monkeypatch.setenv("POLYSCALPER_REDIS_HOST", "redis.example.com")
        monkeypatch.setenv("POLYSCALPER_REDIS_PORT", "6380")
        cfg = load_config()
        assert cfg.redis.host == "redis.example.com"
        assert cfg.redis.port == 6380

    def test_llm_spend_cap_env_override_dropped(self, monkeypatch):
        # Story 226: per-feature caps are YAML-only; the old scalar env override
        # was removed. Setting it must have no effect on the per-feature caps.
        monkeypatch.setenv("POLYSCALPER_LLM_DAILY_SPEND_CAP_USD", "2.50")
        cfg = load_config()
        assert not hasattr(cfg.llm, "llm_daily_spend_cap_usd")
        assert cfg.llm.llm_daily_spend_caps["default"] == 1.00


class TestConfigValidation:
    def test_invalid_position_pct(self, monkeypatch):
        monkeypatch.setenv("POLYSCALPER_MAX_POSITION_PCT", "0")
        with pytest.raises(ValueError, match="max_position_pct"):
            load_config()

    def test_position_exceeds_hard_cap(self, monkeypatch):
        monkeypatch.setenv("POLYSCALPER_MAX_POSITION_PCT", "0.01")
        monkeypatch.setenv("POLYSCALPER_MAX_POSITION_PCT_HARD_CAP", "0.005")
        with pytest.raises(ValueError, match="cannot exceed"):
            load_config()

    def test_invalid_confidence(self, monkeypatch):
        monkeypatch.setenv("POLYSCALPER_MIN_CONFIDENCE_THRESHOLD", "1.5")
        with pytest.raises(ValueError, match="min_confidence_threshold"):
            load_config()

    def test_negative_liquidity(self, monkeypatch):
        monkeypatch.setenv("POLYSCALPER_MIN_LIQUIDITY_USD", "-100")
        with pytest.raises(ValueError, match="min_liquidity_usd"):
            load_config()

    def test_load_from_custom_path(self, tmp_path):
        yaml_content = """
risk:
  max_position_pct: 0.002
  max_position_pct_hard_cap: 0.004
"""
        config_file = tmp_path / "custom.yaml"
        config_file.write_text(yaml_content)
        cfg = load_config(config_file)
        assert cfg.risk.max_position_pct == 0.002
        assert cfg.risk.max_position_pct_hard_cap == 0.004

    def test_missing_yaml_uses_defaults(self, tmp_path):
        cfg = load_config(tmp_path / "nonexistent.yaml")
        assert cfg.risk.max_position_pct == 0.003  # default

    def test_invalid_payoff_fraction(self, monkeypatch):
        monkeypatch.setenv("POLYSCALPER_PAYOFF_FRACTION", "1.5")
        with pytest.raises(ValueError, match="payoff_fraction"):
            load_config()

    def test_negative_gas_usd_per_trade(self, monkeypatch):
        monkeypatch.setenv("POLYSCALPER_GAS_USD_PER_TRADE", "-0.01")
        with pytest.raises(ValueError, match="gas_usd_per_trade"):
            load_config()

    def test_negative_llm_spend_cap_raises(self, tmp_path):
        """Story 226: a negative per-feature LLM cap is rejected."""
        yaml_content = """
llm:
  llm_daily_spend_caps:
    narrative: -1.00
    regime_bias: 1.00
    attribution: 1.00
    filter: 1.00
    default: 1.00
"""
        config_file = tmp_path / "neg_cap.yaml"
        config_file.write_text(yaml_content)
        with pytest.raises(ValueError, match="llm_daily_spend_caps"):
            load_config(config_file)

    def test_missing_default_llm_spend_cap_raises(self, tmp_path):
        """Story 226: the 'default' fallback cap key is required."""
        yaml_content = """
llm:
  llm_daily_spend_caps:
    narrative: 1.00
"""
        config_file = tmp_path / "no_default_cap.yaml"
        config_file.write_text(yaml_content)
        with pytest.raises(ValueError, match="default"):
            load_config(config_file)
