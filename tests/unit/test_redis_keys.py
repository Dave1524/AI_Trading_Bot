"""Unit tests for Redis key generation and registry."""

from redis_layer.keys import (
    market_odds, market_liquidity, price_feed,
    signal_ta, signal_narrative, risk_portfolio,
    trade_log, learner_weights_current, learner_weights_history,
    learner_baseline, learner_health, system_health,
    system_data_stale, paper_position,
    hl_bar_close,
    hl_executor_paused, hl_executor_session_baseline, hl_executor_reset_request,
    hl_daily_analysis,
    hl_manual_intent, hl_manual_intent_ack,
    system_metrics_llm_calls,
    system_metrics_llm_returns,
    system_metrics_llm_value_per_dollar,
    KEY_REGISTRY,
)


class TestKeyGeneration:
    def test_market_odds(self):
        assert market_odds("abc123") == "market:abc123:odds"

    def test_market_liquidity(self):
        assert market_liquidity("abc123") == "market:abc123:liquidity"

    def test_price_feed(self):
        assert price_feed("btc", "1m") == "price:btc:1m"
        assert price_feed("eth", "5m") == "price:eth:5m"

    def test_signal_ta(self):
        assert signal_ta("m1") == "signal:ta:m1"

    def test_signal_narrative(self):
        assert signal_narrative("m1") == "signal:narrative:m1"

    def test_risk_portfolio(self):
        assert risk_portfolio() == "risk:portfolio"

    def test_trade_log(self):
        assert trade_log("t001") == "trade:log:t001"

    def test_learner_keys(self):
        assert learner_weights_current() == "learner:weights:current"
        assert learner_weights_history() == "learner:weights:history"
        assert learner_baseline() == "learner:baseline"
        assert learner_health() == "learner:health"

    def test_system_health(self):
        assert system_health("data_pipeline") == "system:health:data_pipeline"
        assert system_health("ta_agent") == "system:health:ta_agent"

    def test_system_data_stale(self):
        assert system_data_stale() == "system:data_stale"

    def test_paper_position_key(self):
        assert paper_position("m1") == "paper:position:m1"

    def test_hl_bar_close(self):
        assert hl_bar_close("BTC") == "hl:bar_close:BTC"

    def test_hl_executor_paused(self):
        assert hl_executor_paused() == "hl:executor:paused"

    def test_hl_executor_session_baseline(self):
        assert hl_executor_session_baseline() == "hl:executor:session_baseline"

    def test_hl_executor_reset_request(self):
        assert hl_executor_reset_request() == "hl:executor:reset_request"

    def test_system_metrics_llm_calls(self):
        assert system_metrics_llm_calls() == "system:metrics:llm_calls"

    def test_system_metrics_llm_returns(self):
        assert system_metrics_llm_returns("narrative") == "system:metrics:llm_returns:narrative"

    def test_system_metrics_llm_value_per_dollar(self):
        assert (
            system_metrics_llm_value_per_dollar("narrative")
            == "system:metrics:llm_value_per_dollar:narrative"
        )


class TestKeyRegistry:
    def test_registry_has_all_patterns(self):
        expected_patterns = [
            "system:data_stale",
            "market:{id}:odds",
            "market:{id}:liquidity",
            "price:{symbol}:{interval}",
            "signal:ta:{market_id}",
            "signal:narrative:{market_id}",
            "risk:portfolio",
            "trade:log:{trade_id}",
            "trade:pending:{market_id}",
            "learner:weights:current",
            "learner:weights:history",
            "learner:baseline",
            "learner:health",
            "system:health:{agent}",
            "paper:position:{market_id}",
            "hl:bar_close:{symbol}",
        ]
        for pattern in expected_patterns:
            assert pattern in KEY_REGISTRY, f"Missing pattern: {pattern}"

    def test_registry_types(self):
        assert KEY_REGISTRY["market:{id}:odds"] == "hash"
        assert KEY_REGISTRY["price:{symbol}:{interval}"] == "sorted_set"
        assert KEY_REGISTRY["system:health:{agent}"] == "string"
        assert KEY_REGISTRY["learner:weights:history"] == "list"

    def test_hl_executor_pause_keys_in_registry(self):
        assert KEY_REGISTRY["hl:executor:paused"] == "string"
        assert KEY_REGISTRY["hl:executor:reset_request"] == "string"
        assert KEY_REGISTRY["hl:executor:session_baseline"] == "string"

    def test_llm_metrics_keys_in_registry(self):
        assert KEY_REGISTRY["system:metrics:llm_calls"] == "stream"
        assert KEY_REGISTRY["system:metrics:llm_returns:{feature}"] == "sorted_set"
        assert KEY_REGISTRY["system:metrics:llm_value_per_dollar:{feature}"] == "sorted_set"
        # Story 233a: per-decision LLM cost snapshot (writer ships in 233b).
        assert KEY_REGISTRY["system:metrics:llm_cost_per_decision"] == "hash"

    def test_hl_regime_key_in_registry(self):
        assert KEY_REGISTRY["hl:regime:current:{symbol}"] == "string"

    def test_hl_journal_summary_key_in_registry(self):
        # hl-exit-01: cached per-setup/per-regime R-expectancy summary.
        assert KEY_REGISTRY["hl:journal:summary"] == "string"

    def test_hl_daily_analysis_key(self):
        # EOD analysis: frozen per-Amsterdam-day trade-analysis snapshot.
        assert hl_daily_analysis("2026-06-14") == "hl:daily_analysis:2026-06-14"
        assert KEY_REGISTRY["hl:daily_analysis:{date}"] == "string"

    def test_challenger_and_gate_keys_in_registry(self):
        # Story 243 / 244: champion-challenger evaluation + learner gate.
        assert KEY_REGISTRY["learner:challenger:current"] == "string"
        assert KEY_REGISTRY["learner:challenger:evaluations"] == "list"
        assert KEY_REGISTRY["learner:gate:state"] == "string"

    def test_registry_count(self):
        assert len(KEY_REGISTRY) == 68

    def test_hl_manual_intent_keys(self):
        # Phase 3 Slice C: operator manual-intent stream + executor ack.
        assert hl_manual_intent("BTC") == "hl:manual_intent:BTC"
        assert hl_manual_intent_ack("BTC") == "hl:manual_intent_ack:BTC"
        assert KEY_REGISTRY["hl:manual_intent:{symbol}"] == "stream"
        assert KEY_REGISTRY["hl:manual_intent_ack:{symbol}"] == "hash"

    def test_hl_active_trades_key_in_registry(self):
        # hl-exit-06: per-symbol active-trade lifecycle state.
        assert KEY_REGISTRY["hl:active_trades:{symbol}"] == "hash"

    def test_per_regime_weight_keys_in_registry(self):
        # Story 232: per-regime active weights + cold-start default seed.
        assert KEY_REGISTRY["learner:weights:current:{regime}"] == "hash"
        assert KEY_REGISTRY["learner:weights:default"] == "hash"

    def test_system_data_stale_in_registry(self):
        assert KEY_REGISTRY["system:data_stale"] == "string"
