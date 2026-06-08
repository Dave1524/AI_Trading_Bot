"""Unit tests for narrative sentiment analysis (SPEC-005 FR-02)."""

import time
from unittest.mock import MagicMock, patch

import pytest

from config.schema import NarrativeAgentConfig
from contracts.narrative_signal import BIAS_YES, BIAS_NO, BIAS_NEUTRAL, SOURCE_LLM, SOURCE_FALLBACK
from narrative.sentiment import (
    analyze_sentiment,
    _parse_llm_response,
    _build_user_prompt,
    _neutral_signal,
)


class TestParseLLMResponse:
    """Test LLM response parsing."""

    def test_parse_yes_high_confidence(self):
        bias, conf = _parse_llm_response("BIAS:YES CONFIDENCE:0.85")
        assert bias == BIAS_YES
        assert conf == 0.85

    def test_parse_no_low_confidence(self):
        bias, conf = _parse_llm_response("BIAS:NO CONFIDENCE:0.35")
        assert bias == BIAS_NO
        assert conf == 0.35

    def test_parse_neutral(self):
        bias, conf = _parse_llm_response("BIAS:NEUTRAL CONFIDENCE:0.10")
        assert bias == BIAS_NEUTRAL
        assert conf == 0.10

    def test_parse_with_extra_whitespace(self):
        bias, conf = _parse_llm_response("  BIAS: YES  CONFIDENCE: 0.72  ")
        assert bias == BIAS_YES
        assert conf == 0.72

    def test_parse_lowercase_response(self):
        bias, conf = _parse_llm_response("bias:yes confidence:0.60")
        assert bias == BIAS_YES
        assert conf == 0.60

    def test_parse_empty_returns_neutral(self):
        bias, conf = _parse_llm_response("")
        assert bias == BIAS_NEUTRAL
        assert conf == 0.0

    def test_parse_none_returns_neutral(self):
        bias, conf = _parse_llm_response(None)
        assert bias == BIAS_NEUTRAL
        assert conf == 0.0

    def test_parse_garbage_returns_neutral(self):
        bias, conf = _parse_llm_response("I think the market will go up because of XYZ")
        assert bias == BIAS_NEUTRAL
        assert conf == 0.0

    def test_parse_confidence_clamped_high(self):
        bias, conf = _parse_llm_response("BIAS:YES CONFIDENCE:1.5")
        assert bias == BIAS_YES
        assert conf == 1.0

    def test_parse_confidence_clamped_low(self):
        bias, conf = _parse_llm_response("BIAS:NO CONFIDENCE:-0.5")
        assert bias == BIAS_NO
        assert conf == 0.0

    def test_parse_partial_bias_only(self):
        bias, conf = _parse_llm_response("BIAS:YES")
        assert bias == BIAS_YES
        assert conf == 0.0

    def test_parse_partial_confidence_only(self):
        bias, conf = _parse_llm_response("CONFIDENCE:0.7")
        assert bias == BIAS_NEUTRAL
        assert conf == 0.7


class TestBuildUserPrompt:
    """Test user prompt construction."""

    def test_prompt_includes_market_id(self):
        prompt = _build_user_prompt("m1", {"odds": "0.55"})
        assert "m1" in prompt

    def test_prompt_includes_odds(self):
        prompt = _build_user_prompt("m1", {"odds": "0.65"})
        assert "0.65" in prompt

    def test_prompt_handles_missing_context(self):
        prompt = _build_user_prompt("m1", {})
        assert "unknown" in prompt


class TestNeutralSignal:
    """Test neutral signal factory."""

    def test_neutral_signal_fields(self):
        sig = _neutral_signal("m1", SOURCE_FALLBACK, True, "test")
        assert sig.bias == BIAS_NEUTRAL
        assert sig.confidence == 0.0
        assert sig.from_fallback is True
        assert sig.source == SOURCE_FALLBACK
        assert sig.summary == "test"


class TestAnalyzeSentiment:
    """Test end-to-end sentiment analysis with mocked OpenRouter."""

    def _mock_wrapper(self, content="BIAS:YES CONFIDENCE:0.72", cost=0.0001, fallback=False):
        wrapper = MagicMock()
        wrapper.complete.return_value = (content, cost, fallback)
        return wrapper

    def _config(self, **overrides):
        defaults = {
            "loop_interval_sec": 30,
            "max_analysis_latency_ms": 5000,
            "default_fusion_weight": 0.0,
            "sentiment_max_tokens": 150,
            "sentiment_temperature": 0.3,
            "signal_ttl_sec": 90,
            "enabled": True,
        }
        defaults.update(overrides)
        return NarrativeAgentConfig(**defaults)

    def test_successful_analysis(self):
        wrapper = self._mock_wrapper("BIAS:YES CONFIDENCE:0.72")
        sig = analyze_sentiment("m1", {}, wrapper, self._config())
        assert sig.bias == BIAS_YES
        assert sig.confidence == 0.72
        assert sig.source == SOURCE_LLM
        assert sig.from_fallback is False
        assert sig.market_id == "m1"

    def test_fallback_returns_neutral(self):
        """AC-03: OpenRouter fallback -> neutral, confidence 0."""
        wrapper = self._mock_wrapper(content=None, fallback=True)
        sig = analyze_sentiment("m1", {}, wrapper, self._config())
        assert sig.bias == BIAS_NEUTRAL
        assert sig.confidence == 0.0
        assert sig.from_fallback is True
        assert sig.source == SOURCE_FALLBACK

    def test_none_content_returns_neutral(self):
        wrapper = self._mock_wrapper(content=None, fallback=False)
        sig = analyze_sentiment("m1", {}, wrapper, self._config())
        assert sig.bias == BIAS_NEUTRAL
        assert sig.from_fallback is True

    def test_malformed_response_returns_neutral_bias(self):
        wrapper = self._mock_wrapper(content="The market looks bullish")
        sig = analyze_sentiment("m1", {}, wrapper, self._config())
        assert sig.bias == BIAS_NEUTRAL
        assert sig.confidence == 0.0
        assert sig.source == SOURCE_LLM
        assert sig.from_fallback is False

    def test_latency_over_budget_returns_neutral(self):
        """NFR-01: over 5000ms -> neutral."""
        wrapper = MagicMock()
        # Simulate slow LLM call
        def slow_complete(*args, **kwargs):
            time.sleep(0.05)
            return ("BIAS:YES CONFIDENCE:0.9", 0.001, False)
        wrapper.complete.side_effect = slow_complete

        # Set very tight latency budget
        sig = analyze_sentiment("m1", {}, wrapper, self._config(max_analysis_latency_ms=1))
        assert sig.bias == BIAS_NEUTRAL
        assert sig.from_fallback is True
        assert "latency" in sig.summary

    def test_wrapper_called_with_sentiment_task_type(self):
        wrapper = self._mock_wrapper()
        analyze_sentiment("m1", {"odds": "0.55"}, wrapper, self._config())
        wrapper.complete.assert_called_once()
        call_args = wrapper.complete.call_args
        assert call_args.kwargs.get("task_type") or call_args.args[0] == "sentiment"

    def test_wrapper_uses_config_tokens_and_temp(self):
        wrapper = self._mock_wrapper()
        config = self._config(sentiment_max_tokens=200, sentiment_temperature=0.5)
        analyze_sentiment("m1", {}, wrapper, config)
        call_kwargs = wrapper.complete.call_args.kwargs
        assert call_kwargs["max_tokens"] == 200
        assert call_kwargs["temperature"] == 0.5

    def test_summary_truncated_to_200_chars(self):
        long_response = "BIAS:YES CONFIDENCE:0.5 " + "x" * 300
        wrapper = self._mock_wrapper(content=long_response)
        sig = analyze_sentiment("m1", {}, wrapper, self._config())
        assert len(sig.summary) <= 200

    def test_single_shot_path_with_rag_disabled(self):
        """Story 233b: with rag_enabled=False the single-shot path is intact.

        Guards the retained fallback path — merging 233b flips the live default to
        the multi-turn RAG loop, so the single-shot construction must stay exercised.
        analyze_sentiment is config-agnostic about rag_enabled, so the signal it
        builds is identical whether or not the flag is set.
        """
        wrapper = self._mock_wrapper("BIAS:YES CONFIDENCE:0.72")
        sig = analyze_sentiment("m1", {}, wrapper, self._config(rag_enabled=False))
        assert sig.bias == BIAS_YES
        assert sig.confidence == 0.72
        assert sig.source == SOURCE_LLM
        assert sig.from_fallback is False
        wrapper.complete.assert_called_once()


class TestDecisionIdCorrelation:
    """Story 227: analyze_sentiment mints a decision_id from a single `now` and
    stamps that SAME `now` onto signal.timestamp, so the id is byte-reconstructable."""

    def _mock_wrapper(self, content="BIAS:YES CONFIDENCE:0.72", cost=0.0001, fallback=False):
        wrapper = MagicMock()
        wrapper.complete.return_value = (content, cost, fallback)
        return wrapper

    def _config(self):
        return NarrativeAgentConfig(
            loop_interval_sec=30,
            max_analysis_latency_ms=5000,
            default_fusion_weight=0.0,
            sentiment_max_tokens=150,
            sentiment_temperature=0.3,
            signal_ttl_sec=90,
            enabled=True,
        )

    def test_mints_decision_id_from_signal_timestamp(self):
        wrapper = self._mock_wrapper("BIAS:YES CONFIDENCE:0.72")
        sig = analyze_sentiment("m1", {}, wrapper, self._config())
        minted = wrapper.complete.call_args.kwargs["decision_id"]
        assert minted == f"narrative:m1:{int(sig.timestamp * 1000)}"
        assert wrapper.complete.call_args.kwargs["feature"] == "narrative"

    def test_neutral_signal_timestamp_matches_minted_id(self):
        # Fallback path returns a neutral signal — its timestamp must STILL be the
        # captured `now`, so the executor can reconstruct the id later.
        wrapper = self._mock_wrapper(content=None, fallback=True)
        sig = analyze_sentiment("m1", {}, wrapper, self._config())
        minted = wrapper.complete.call_args.kwargs["decision_id"]
        assert minted == f"narrative:m1:{int(sig.timestamp * 1000)}"

    def test_explicit_decision_id_used_verbatim(self):
        wrapper = self._mock_wrapper("BIAS:YES CONFIDENCE:0.72")
        sig = analyze_sentiment(
            "m1", {}, wrapper, self._config(), decision_id="custom:abc:123"
        )
        assert wrapper.complete.call_args.kwargs["decision_id"] == "custom:abc:123"
        # signal.timestamp remains a valid epoch float regardless of the explicit id.
        assert isinstance(sig.timestamp, float) and sig.timestamp > 0

    def test_signal_timestamp_is_valid_epoch(self):
        import time as _time
        before = _time.time()
        wrapper = self._mock_wrapper("BIAS:YES CONFIDENCE:0.72")
        sig = analyze_sentiment("m1", {}, wrapper, self._config())
        after = _time.time()
        assert before <= sig.timestamp <= after
