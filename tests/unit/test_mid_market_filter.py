"""Unit tests for PR-S: mid-market entry filter and abstain path in TA agent."""

from unittest.mock import MagicMock, patch

import fakeredis
import pytest

from config.loader import load_config
from contracts import CostModelOutput, HypothesisResult, StrategySignal
from contracts.enums import MarketState
from playbook.playbook import try_playbook_signal
from redis_layer.keys import signal_ta


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _bos_result(active: bool = True):
    return HypothesisResult(
        hypothesis_id="bos_retest",
        active=active,
        features={
            "break_magnitude_bps": 30.0,
            "retest_ratio": 0.6,
            "bar_count": 15.0,
            "break_direction": 1.0,
        },
        setup_id="bos_retest",
    )


def _cost_output():
    return CostModelOutput(
        spread_bps=20.0,
        fee_bps=0.0,
        slippage_bps=5.0,
        impact_bps=3.0,
        gas_usd=0.01,
        gas_bps=2.0,
        expected_cost_bps=30.0,
    )


# ---------------------------------------------------------------------------
# 1. Mid-market guard rejects odds too close to 0.50
# ---------------------------------------------------------------------------


class TestPlaybookMidMarketFilter:
    def test_rejects_odds_just_above_mid(self):
        """abs(0.505 - 0.50) = 0.005 < 0.04 → None."""
        cfg = load_config()
        result = try_playbook_signal(
            market_id="test_market",
            market_state=MarketState.RANGE,
            hypothesis_results=[_bos_result(active=True)],
            cost_output=_cost_output(),
            fill_prob=1.0,
            market_odds=0.505,
            daily_trades_today=0,
            config=cfg,
        )
        assert result is None

    def test_rejects_odds_just_below_mid(self):
        """abs(0.49 - 0.50) = 0.01 < 0.04 → None."""
        cfg = load_config()
        result = try_playbook_signal(
            market_id="test_market",
            market_state=MarketState.RANGE,
            hypothesis_results=[_bos_result(active=True)],
            cost_output=_cost_output(),
            fill_prob=1.0,
            market_odds=0.49,
            daily_trades_today=0,
            config=cfg,
        )
        assert result is None

    def test_rejects_exact_mid(self):
        """abs(0.50 - 0.50) = 0 < 0.04 → None."""
        cfg = load_config()
        result = try_playbook_signal(
            market_id="test_market",
            market_state=MarketState.RANGE,
            hypothesis_results=[_bos_result(active=True)],
            cost_output=_cost_output(),
            fill_prob=1.0,
            market_odds=0.50,
            daily_trades_today=0,
            config=cfg,
        )
        assert result is None

    def test_rejects_odds_at_boundary(self):
        """abs(0.539 - 0.50) = 0.039 < 0.04 → None (just below threshold)."""
        cfg = load_config()
        result = try_playbook_signal(
            market_id="test_market",
            market_state=MarketState.RANGE,
            hypothesis_results=[_bos_result(active=True)],
            cost_output=_cost_output(),
            fill_prob=1.0,
            market_odds=0.539,
            daily_trades_today=0,
            config=cfg,
        )
        assert result is None


# ---------------------------------------------------------------------------
# 2. Allows odds sufficiently far from 0.50
# ---------------------------------------------------------------------------


class TestPlaybookAllowsDistantOdds:
    def test_allows_odds_at_threshold(self):
        """abs(0.54 - 0.50) = 0.04 = min_entry_odds_distance → should NOT be rejected (>= not <)."""
        cfg = load_config()
        result = try_playbook_signal(
            market_id="test_market",
            market_state=MarketState.RANGE,
            hypothesis_results=[_bos_result(active=True)],
            cost_output=_cost_output(),
            fill_prob=1.0,
            market_odds=0.54,
            daily_trades_today=0,
            config=cfg,
        )
        assert result is not None
        assert result.setup_id == "bos_retest"

    def test_allows_odds_clearly_distant(self):
        """abs(0.40 - 0.50) = 0.10 > 0.04 → signal returned."""
        cfg = load_config()
        result = try_playbook_signal(
            market_id="test_market",
            market_state=MarketState.RANGE,
            hypothesis_results=[_bos_result(active=True)],
            cost_output=_cost_output(),
            fill_prob=1.0,
            market_odds=0.40,
            daily_trades_today=0,
            config=cfg,
        )
        assert result is not None
        assert result.setup_id == "bos_retest"


# ---------------------------------------------------------------------------
# 3. TA agent abstains when no hypothesis fires (no key written to Redis)
# ---------------------------------------------------------------------------


class TestTaAgentAbstainsWhenNoHypothesis:
    def _make_agent(self, fake_redis_client):
        """Construct a minimal TechnicalAnalystAgent backed by fakeredis."""
        from agents.ta_agent import TechnicalAnalystAgent
        from agents.ta_cost_model import CostModelEvaluator
        from config.loader import load_config
        from redis_layer.client import RedisClient
        from redis_layer.operations import RedisOperations

        cfg = load_config()
        redis_client = RedisClient(cfg.redis)
        redis_client._client = fake_redis_client
        redis_client._connected = True
        ops = RedisOperations(redis_client)

        agent = TechnicalAnalystAgent.__new__(TechnicalAnalystAgent)
        agent.config = cfg
        agent._ta_config = cfg.ta_agent
        agent._cost_model = CostModelEvaluator(cfg.cost_model, cfg.liquidity)
        # For this test we want strict abstain behaviour when no playbook
        # signal is active, so disable the baseline fallback explicitly.
        agent._ta_config.enable_ta_baseline_fallback = False
        agent.redis_ops = ops
        agent._signals_written_this_cycle = 0
        return agent

    def test_no_redis_key_written_when_no_playbook_signal(self):
        """When try_playbook_signal returns None, no signal key is written."""
        server = fakeredis.FakeServer()
        fake_r = fakeredis.FakeRedis(server=server, decode_responses=True)

        agent = self._make_agent(fake_r)
        market_id = "test_market_abstain"

        # Prime Redis with minimal odds hash so the agent doesn't bail early
        from redis_layer.keys import market_odds as odds_key
        fake_r.hset(odds_key(market_id), mapping={"mid": "0.505", "best_bid": "0.50", "best_ask": "0.51"})

        import pandas as pd
        import numpy as np

        prices = pd.Series(np.linspace(0.48, 0.52, 30))
        price_series = [(float(i), float(v)) for i, v in enumerate(prices)]

        with patch("agents.ta_agent.evaluate_hypotheses_from_config") as mock_eval, \
             patch("agents.ta_agent.try_playbook_signal") as mock_play:
            mock_eval.return_value = []
            mock_play.return_value = None  # no signal

            agent._run_cycle_for_market(
                market_id=market_id,
                indicators={"rsi": 50.0},
                ta_probability=0.55,
                prices_series=prices,
                price_series=price_series,
                daily_trades_today=0,
                config=agent.config,
            )

        key = signal_ta(market_id)
        assert fake_r.exists(key) == 0, "No signal should be written when playbook returns None"


# ---------------------------------------------------------------------------
# 4. Regression: odds far from mid with active hypothesis → signal produced
# ---------------------------------------------------------------------------


class TestExistingPlaybookCasesUnchanged:
    def test_active_bos_with_distant_odds_returns_signal(self):
        """Regression: odds=0.40, active bos_retest → signal with setup_id='bos_retest'."""
        cfg = load_config()
        result = try_playbook_signal(
            market_id="regression_market",
            market_state=MarketState.RANGE,
            hypothesis_results=[_bos_result(active=True)],
            cost_output=_cost_output(),
            fill_prob=0.9,
            market_odds=0.40,
            daily_trades_today=0,
            config=cfg,
        )
        assert result is not None
        assert isinstance(result, StrategySignal)
        assert result.setup_id == "bos_retest"

    def test_inactive_hypothesis_returns_none(self):
        """No active hypothesis → None (unchanged behaviour)."""
        cfg = load_config()
        result = try_playbook_signal(
            market_id="regression_market",
            market_state=MarketState.RANGE,
            hypothesis_results=[_bos_result(active=False)],
            cost_output=_cost_output(),
            fill_prob=0.9,
            market_odds=0.40,
            daily_trades_today=0,
            config=cfg,
        )
        assert result is None
