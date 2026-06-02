"""Strategist playbook overrides must take effect each cycle in the TA agent.

Regression guard for the gap where `TechnicalAnalystAgent` fed `try_playbook_signal`
the constructor-time config, ignoring `strategist:overrides` (see `config/overrides.py`).
Overridable playbook params (daily_trade_cap, breakout_skepticism_factor,
low_volume_penalty) silently no-op'd.
"""

import json
from unittest.mock import patch

import fakeredis

from agents.ta_agent import TechnicalAnalystAgent
from agents.ta_cost_model import CostModelEvaluator
from config.loader import load_config
from redis_layer.client import RedisClient
from redis_layer.keys import market_odds, price_feed, strategist_overrides
from redis_layer.operations import RedisOperations


def _make_agent(redis_ops, cfg) -> TechnicalAnalystAgent:
    agent = TechnicalAnalystAgent.__new__(TechnicalAnalystAgent)
    agent.config = cfg
    agent._ta_config = cfg.ta_agent
    agent._ta_config.enable_ta_baseline_fallback = False  # isolate the playbook path
    agent._cost_model = CostModelEvaluator(cfg.cost_model, cfg.liquidity)
    agent.redis_ops = redis_ops
    agent._markets_processed_this_cycle = 0
    agent._signals_written_this_cycle = 0
    return agent


def _seed_cycle(redis_ops, market_id: str, asset: str = "btc") -> None:
    redis_ops.string_set(f"market:{market_id}:asset", asset)
    redis_ops.hash_set(
        market_odds(market_id),
        {"mid": "0.62", "best_bid": "0.61", "best_ask": "0.63"},
    )
    # 30 ascending price points (> rsi_period=14) so the indicator pipeline runs.
    points = {f"{0.48 + i * 0.001:.4f}": float(i) for i in range(30)}
    redis_ops.sorted_set_add(price_feed(asset, "1m"), points)


def test_ta_applies_strategist_playbook_override():
    """daily_trade_cap defaults to 50; a strategist override to 7 must reach
    try_playbook_signal via the per-cycle config, proving overrides are live."""
    server = fakeredis.FakeServer()
    cfg = load_config()
    client = RedisClient(cfg.redis)
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    redis_ops = RedisOperations(client)

    market_id = "m1"
    _seed_cycle(redis_ops, market_id)
    redis_ops.string_set(
        strategist_overrides(), json.dumps({"playbook.daily_trade_cap": "7"})
    )

    agent = _make_agent(redis_ops, cfg)
    assert agent.config.playbook.daily_trade_cap == 50  # sanity: constructor config unchanged

    captured: dict = {}

    def _spy(**kwargs):
        captured["config"] = kwargs["config"]
        return None

    with patch("agents.ta_agent.try_playbook_signal", side_effect=_spy):
        agent._run_ta_cycle_loop([market_id], 0, {}, False, "1h", 100, {})

    assert "config" in captured, "try_playbook_signal was not reached"
    assert captured["config"].playbook.daily_trade_cap == 7
    assert agent.config.playbook.daily_trade_cap == 50  # self.config never mutated
