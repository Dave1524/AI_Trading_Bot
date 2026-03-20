"""Regression tests: learner circuit breaker resume after restart (trade count regression)."""

import pytest
import fakeredis

from config.schema import GlobalConfig, RedisConfig
from redis_layer.client import RedisClient
from agents.learner_agent import MetaLearnerAgent
from contracts import TradeOutcome, OrderIntent, TradeLog


def _make_agent() -> MetaLearnerAgent:
    """Create a MetaLearnerAgent with fakeredis, no storage_db."""
    config = GlobalConfig()
    cfg = RedisConfig()
    client = RedisClient(cfg)
    server = fakeredis.FakeServer()
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return MetaLearnerAgent(config, client, storage_db=None)


def _make_logs(n: int) -> list:
    """Create N TradeLog objects (matching what get_trade_logs_since returns)."""
    import time
    now = time.time()
    return [
        TradeLog(
            market_id=f"market_{i}",
            direction="YES",
            size=10.0,
            outcome=TradeOutcome.WIN,
            pnl_pct=0.01,
            timestamp_placed=now - (n - i) * 60,
            expected_cost_bps=50.0,
            realized_cost_bps=45.0,
            order_intent=OrderIntent.MAKER_LIMIT,
            filled=True,
            timestamp_fill=now - (n - i) * 60,
        )
        for i in range(n)
    ]


def test_fix_resume_after_restart_regression():
    """Regression: _check_resume must return True when trade count has regressed.

    Scenario: circuit breaker fired at last_update_trade_count=221 in a prior session.
    After restart, the 7-day window contains only 25 trades.
    With the bug: 25 - 221 = -196 >= 20 → False → learner permanently frozen.
    After fix: current(25) < last_update(221) → return 25 >= 20 → True.
    """
    agent = _make_agent()
    logs = _make_logs(25)  # 7-day window after restart: 25 trades
    health = {
        "frozen": True,
        "last_update_trade_count": 221,  # persisted from a prior long session
        "baseline_win_rate": 0.53,
    }
    result = agent._check_resume(logs, health)
    assert result is True, (
        f"Expected True (25 stable trades >= 20 required, restart regression case), "
        f"got {result}. Bug: 25 - 221 = -196 is never >= 20."
    )


def test_resume_normal_growing_count_requires_n_new_trades():
    """Non-regression: normal case (no restart) still requires N *new* trades since freeze."""
    agent = _make_agent()
    n_required = agent._learning.circuit_breaker_stable_trades_to_resume  # 20

    # Frozen at trade count 100; now 115 — only 15 new, below threshold
    logs_115 = _make_logs(115)
    health = {"frozen": True, "last_update_trade_count": 100}
    assert agent._check_resume(logs_115, health) is False

    # 120 trades — 20 new since freeze → meets threshold
    logs_120 = _make_logs(120)
    assert agent._check_resume(logs_120, health) is True


def test_resume_fresh_session_requires_n_trades():
    """Edge case: frozen at count=0 (circuit breaker fired immediately), needs N trades."""
    agent = _make_agent()
    logs_19 = _make_logs(19)
    health = {"frozen": True, "last_update_trade_count": 0}
    assert agent._check_resume(logs_19, health) is False

    logs_20 = _make_logs(20)
    assert agent._check_resume(logs_20, health) is True
