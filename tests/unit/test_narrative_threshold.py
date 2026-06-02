"""Unit tests for PR-M narrative activation thresholding."""

import json

from agents.narrative_agent import NarrativeDetectionAgent
from redis_layer.keys import learner_health, learner_weights_history


def test_narrative_activation_uses_config_threshold(redis_client, redis_ops, default_config):
    # AGT-01: default activation threshold is now 5 (was 10). The gate falls back
    # to last_update_trade_count when resolved_trade_count is absent, so a count of
    # 5 meets the threshold and activates; 4 stays gated.
    agent = NarrativeDetectionAgent(default_config, redis_client)
    redis_ops.string_set(learner_health(), json.dumps({"last_update_trade_count": 5}))
    assert agent._is_narrative_activated() is True
    redis_ops.string_set(learner_health(), json.dumps({"last_update_trade_count": 4}))
    assert agent._is_narrative_activated() is False


def test_narrative_activation_at_threshold_is_true(redis_client, redis_ops, default_config):
    agent = NarrativeDetectionAgent(default_config, redis_client)
    redis_ops.string_set(learner_health(), json.dumps({"last_update_trade_count": 10}))
    assert agent._is_narrative_activated() is True


def test_narrative_activation_threshold_halves_after_history(redis_client, redis_ops, default_config):
    agent = NarrativeDetectionAgent(default_config, redis_client)
    redis_ops.list_push(
        learner_weights_history(),
        json.dumps({"ta": 1.0, "narrative": 0.1, "learner": 0.0}),
    )
    redis_ops.string_set(learner_health(), json.dumps({"last_update_trade_count": 6}))
    assert agent._is_narrative_activated() is True


def test_narrative_activation_halving_floor_is_five(redis_client, redis_ops, default_config):
    default_config.narrative_agent.narrative_min_trades_for_activation = 8
    agent = NarrativeDetectionAgent(default_config, redis_client)
    redis_ops.list_push(
        learner_weights_history(),
        json.dumps({"ta": 1.0, "narrative": 0.2, "learner": 0.0}),
    )
    redis_ops.string_set(learner_health(), json.dumps({"last_update_trade_count": 5}))
    assert agent._is_narrative_activated() is True


def test_narrative_activates_within_five_trades_cold_session(
    redis_client, redis_ops, default_config
):
    """AGT-01: on a fresh session (empty weights history) the gate opens at the
    cumulative resolved-trade count of 5, even though last_update_trade_count is
    still 0 (it only advances at the 50-trade weight-update boundary).

    This is the AC-1 evidence: narrative activates within the first 5 trades.
    """
    # Cold session: no learner:weights:history entries -> no halving, full threshold.
    redis_ops.string_set(
        learner_health(),
        json.dumps({"resolved_trade_count": 5, "last_update_trade_count": 0}),
    )
    agent = NarrativeDetectionAgent(default_config, redis_client)
    assert agent._is_narrative_activated() is True

    # Boundary: one resolved trade short must stay gated.
    redis_ops.string_set(
        learner_health(),
        json.dumps({"resolved_trade_count": 4, "last_update_trade_count": 0}),
    )
    assert agent._is_narrative_activated() is False


def test_run_cycle_returns_early_when_not_activated(
    redis_client, default_config, monkeypatch
):
    default_config.data_pipeline.market_ids = ["m1"]
    agent = NarrativeDetectionAgent(default_config, redis_client)
    called = {"analyze": 0}

    def _fake_analyze(_cycle_id, _market_id):
        called["analyze"] += 1

    monkeypatch.setattr(agent, "_is_narrative_activated", lambda: False)
    monkeypatch.setattr(agent, "_analyze_market", _fake_analyze)
    agent.run_cycle()
    assert called["analyze"] == 0
