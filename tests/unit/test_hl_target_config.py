"""Config-surface tests for Story 04 target-planner keys (SPEC-009 S5, S13).

Proves the new target keys actually REACH code via the Story-03
``HyperliquidConfig`` accessor rather than being silently dropped by the loader.
Adds a ``target_planner_config()`` accessor alongside ``stop_engine_config`` and
``sizing_config``; missing sub-dict -> empty dict (failure-safe defaults live in
the calculator).
"""

from __future__ import annotations

import textwrap

from config.loader import load_config
from config.schema import GlobalConfig


class TestTargetPlannerConfigAccessor:
    def test_target_planner_config_surfaces_defaults(self):
        cfg = load_config()
        tp = cfg.hyperliquid.target_planner_config()
        assert tp["min_r"] == 1.5
        assert tp["min_net_r"] == 0.5
        assert tp["k_trail"] == 3.0
        assert tp["n_trail"] == 22

    def test_target_planner_config_surfaces_breakeven_and_time_stop(self):
        cfg = load_config()
        tp = cfg.hyperliquid.target_planner_config()
        assert tp["breakeven_at_r"] == 1.0
        assert tp["breakeven_enabled"] is True
        # Time stop is off in both regimes (2026-07-30). The two keys are one
        # concept split across planner and executor — they must stay in lockstep.
        assert tp["time_stop_sec"] == 0
        assert tp["time_stop_sec_range"] == 0

    def test_target_planner_config_is_a_plain_dict(self):
        cfg = load_config()
        assert isinstance(cfg.hyperliquid.target_planner_config(), dict)

    def test_missing_sub_dict_yields_empty_no_crash(self):
        cfg = GlobalConfig()  # constructed without YAML
        assert cfg.hyperliquid.target_planner_config() == {}

    def test_custom_yaml_round_trips_targets(self, tmp_path):
        yaml_content = textwrap.dedent(
            """
            hyperliquid:
              mode: mainnet
              symbols: [BTC]
              exits:
                target_planner:
                  min_r: 2.0
                  min_net_r: 0.8
                  k_trail: 2.5
                  breakeven_enabled: false
            """
        )
        config_file = tmp_path / "hl.yaml"
        config_file.write_text(yaml_content)
        cfg = load_config(config_file)
        tp = cfg.hyperliquid.target_planner_config()
        assert tp["min_r"] == 2.0
        assert tp["min_net_r"] == 0.8
        assert tp["k_trail"] == 2.5
        assert tp["breakeven_enabled"] is False

    def test_stop_engine_and_sizing_still_surface(self):
        # Regression: adding the target accessor must not break Story 02/03 access.
        cfg = load_config()
        assert cfg.hyperliquid.stop_engine_config()["k_atr_trend"] == 2.5
        assert cfg.hyperliquid.sizing_config()["fractional_kelly_enabled"] is False
