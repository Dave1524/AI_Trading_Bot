"""Unit tests for LLM task_type -> spend-budget feature mapping (Story 226)."""

from openrouter.feature_map import feature_for_task_type


class TestFeatureForTaskType:
    def test_sentiment_maps_to_narrative(self):
        assert feature_for_task_type("sentiment") == "narrative"

    def test_strategy_review_maps_to_regime_bias(self):
        assert feature_for_task_type("strategy_review") == "regime_bias"

    def test_strategy_major_review_maps_to_regime_bias(self):
        assert feature_for_task_type("strategy_major_review") == "regime_bias"

    def test_regime_detection_maps_to_regime_bias(self):
        assert feature_for_task_type("regime_detection") == "regime_bias"

    def test_reflection_maps_to_default(self):
        assert feature_for_task_type("reflection") == "default"

    def test_unknown_task_type_maps_to_default(self):
        assert feature_for_task_type("totally_unknown") == "default"
