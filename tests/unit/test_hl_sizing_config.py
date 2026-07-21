"""Config-surface tests for Story 03 (SPEC-009 S4, S13).

Proves the new sizing keys actually REACH code rather than being silently
dropped by the loader. The pre-existing landmine: ``load_config()`` builds
sections only from ``_SECTION_CLASSES`` (no ``hyperliquid`` entry historically),
so the whole ``hyperliquid:`` YAML block never reached code. Story 03 closes
that by formalizing a ``HyperliquidConfig`` section with sizing accessors.
"""

from __future__ import annotations

import textwrap

import pytest

from config.loader import load_config
from config.schema import GlobalConfig, RiskConfig


# ---------------------------------------------------------------------------
# risk_per_trade_pct — tracked RiskConfig schema field
# ---------------------------------------------------------------------------


class TestRiskPerTradePctSchema:
    def test_risk_config_default(self):
        assert RiskConfig().risk_per_trade_pct == 0.005

    def test_orthogonal_to_max_position_pct(self):
        rc = RiskConfig()
        assert rc.risk_per_trade_pct != rc.max_position_pct
        assert rc.max_position_pct == 0.003  # SPEC-000 notional cap stays

    def test_default_yaml_surfaces_risk_per_trade_pct(self):
        cfg = load_config()
        assert cfg.risk.risk_per_trade_pct == 0.005

    def test_env_override(self, monkeypatch):
        monkeypatch.setenv("POLYSCALPER_RISK_PER_TRADE_PCT", "0.01")
        cfg = load_config()
        assert cfg.risk.risk_per_trade_pct == 0.01

    def test_validation_rejects_out_of_range_high(self, monkeypatch):
        monkeypatch.setenv("POLYSCALPER_RISK_PER_TRADE_PCT", "0.10")
        with pytest.raises(ValueError, match="risk_per_trade_pct"):
            load_config()

    def test_validation_rejects_zero(self, monkeypatch):
        monkeypatch.setenv("POLYSCALPER_RISK_PER_TRADE_PCT", "0")
        with pytest.raises(ValueError, match="risk_per_trade_pct"):
            load_config()


# ---------------------------------------------------------------------------
# hyperliquid section accessor — closes the config-accessor landmine
# ---------------------------------------------------------------------------


class TestHyperliquidConfigAccessor:
    def test_hyperliquid_section_exists(self):
        cfg = load_config()
        assert hasattr(cfg, "hyperliquid")

    def test_stop_engine_config_surfaces(self):
        # Story 02's stop-engine sub-dict must now reach code via the accessor.
        cfg = load_config()
        se = cfg.hyperliquid.stop_engine_config()
        assert se["k_atr_trend"] == 2.5
        assert se["k_atr_range"] == 1.5
        assert se["k_atr_volatile"] == 3.0
        assert se["atr_key"] == "atr_1m"

    def test_sizing_config_surfaces_kelly_keys(self):
        cfg = load_config()
        sizing = cfg.hyperliquid.sizing_config()
        assert sizing["fractional_kelly_enabled"] is False
        assert sizing["fractional_kelly_fraction"] == 0.25
        assert sizing["kelly_min_trades"] == 100
        # hl-kelly-sizing-estimator brief: the live estimator's own toggle/throttle,
        # independent of the static fractional_kelly_enabled fallback above.
        assert sizing["kelly_estimation_enabled"] is False
        assert sizing["kelly_refresh_interval_sec"] == 60.0

    def test_sizing_config_is_a_plain_dict(self):
        cfg = load_config()
        assert isinstance(cfg.hyperliquid.sizing_config(), dict)

    def test_missing_sub_dicts_yield_empty_no_crash(self):
        # A YAML with hyperliquid present but no exits block -> empty accessors,
        # never a KeyError/TypeError (failure-safe defaults live in the calculator).
        cfg = GlobalConfig()  # constructed without YAML
        assert cfg.hyperliquid.stop_engine_config() == {}
        assert cfg.hyperliquid.sizing_config() == {}

    def test_custom_yaml_round_trips_sizing(self, tmp_path):
        yaml_content = textwrap.dedent(
            """
            hyperliquid:
              mode: mainnet
              symbols: [BTC]
              exits:
                sizing:
                  fractional_kelly_enabled: true
                  fractional_kelly_fraction: 0.5
                  kelly_min_trades: 200
            """
        )
        config_file = tmp_path / "hl.yaml"
        config_file.write_text(yaml_content)
        cfg = load_config(config_file)
        sizing = cfg.hyperliquid.sizing_config()
        assert sizing["fractional_kelly_enabled"] is True
        assert sizing["fractional_kelly_fraction"] == 0.5
        assert sizing["kelly_min_trades"] == 200

    def test_full_yaml_hyperliquid_block_not_dropped(self):
        # Regression guard for the landmine: the hyperliquid block from
        # config/defaults.yaml must be non-empty after load.
        cfg = load_config()
        assert cfg.hyperliquid.mode in ("testnet", "mainnet")
        assert "BTC" in cfg.hyperliquid.symbols
