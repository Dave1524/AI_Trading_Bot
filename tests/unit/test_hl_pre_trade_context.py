"""Unit tests for PreTradeContext and PreTradeContextValidator (HL pre-trade framework)."""
from __future__ import annotations

import json

import pytest

from pre_trade.context import (
    DEFAULT_FTA_ZONE,
    DEFAULT_KEY_LEVEL,
    DEFAULT_NARRATIVE,
    DEFAULT_STOP_LOSS,
    DEFAULT_TRIGGER,
    EntryPlaybook,
    ExitPlaybook,
    PreTradeContext,
    build_context_from_signal,
)
from pre_trade.framework_gate import (
    PreTradeContextValidator,
    completeness_count,
    completeness_score,
)


# ---------------------------------------------------------------------------
# PreTradeContext / EntryPlaybook / ExitPlaybook serialization
# ---------------------------------------------------------------------------


def test_entry_playbook_to_dict_from_dict() -> None:
    e = EntryPlaybook(size_pct=0.02, confirmations=2, scale_in=True)
    d = e.to_dict()
    assert d["size_pct"] == 0.02
    assert d["confirmations"] == 2
    assert d["scale_in"] is True
    e2 = EntryPlaybook.from_dict(d)
    assert e2.size_pct == e.size_pct
    assert e2.confirmations == e.confirmations
    assert e2.scale_in == e.scale_in


def test_entry_playbook_from_dict_empty() -> None:
    e = EntryPlaybook.from_dict(None)
    assert e.size_pct == 0.0
    assert e.confirmations == 1
    assert e.scale_in is False


def test_exit_playbook_to_dict_from_dict() -> None:
    ex = ExitPlaybook(targets=[100.0, 102.0], partials=[101.0], invalidation_price=98.0)
    d = ex.to_dict()
    assert d["targets"] == [100.0, 102.0]
    assert d["partials"] == [101.0]
    assert d["invalidation_price"] == 98.0
    ex2 = ExitPlaybook.from_dict(d)
    assert ex2.targets == ex.targets
    assert ex2.partials == ex.partials
    assert ex2.invalidation_price == ex.invalidation_price


def test_pre_trade_context_to_dict_round_trip() -> None:
    ctx = PreTradeContext(
        narrative="macro up",
        bias="bullish",
        key_level=50000.0,
        setup_type="hl_trend_continuation",
        trigger="M5 close above EMA21",
        fta_zone=(50100.0, 50200.0),
        stop_loss=49500.0,
        entry_rules=EntryPlaybook(size_pct=0.01, confirmations=1, scale_in=False),
        exit_rules=ExitPlaybook(targets=[51000.0], partials=[], invalidation_price=49400.0),
        symbol="BTC",
        timeframe="1m",
        confidence_score=0.72,
        generated_at="2026-03-15T12:00:00+00:00",
        agent_sources={"setup": "trend", "trigger": "strategy"},
    )
    d = ctx.to_dict()
    assert d["narrative"] == "macro up"
    assert d["bias"] == "bullish"
    assert d["fta_zone"] == [50100.0, 50200.0]
    ctx2 = PreTradeContext.from_dict(d)
    assert ctx2.narrative == ctx.narrative
    assert ctx2.bias == ctx.bias
    assert ctx2.fta_zone == ctx.fta_zone
    assert ctx2.entry_rules.size_pct == ctx.entry_rules.size_pct


def test_pre_trade_context_to_json_from_json() -> None:
    ctx = PreTradeContext(
        narrative="unknown",
        bias="neutral",
        key_level=0.0,
        setup_type="hl_mean_reversion",
        trigger="strategy_on_bar",
        fta_zone=DEFAULT_FTA_ZONE,
        stop_loss=0.0,
        entry_rules=EntryPlaybook(),
        exit_rules=ExitPlaybook(),
        symbol="ETH",
        timeframe="1m",
        confidence_score=0.6,
        generated_at="2026-03-15T12:00:00+00:00",
        agent_sources={},
    )
    s = ctx.to_json()
    parsed = json.loads(s)
    assert parsed["symbol"] == "ETH"
    assert parsed["setup_type"] == "hl_mean_reversion"
    ctx2 = PreTradeContext.from_json(s)
    assert ctx2.symbol == ctx.symbol
    assert ctx2.setup_type == ctx.setup_type


def test_build_context_from_signal() -> None:
    ctx = build_context_from_signal(
        symbol="BTC",
        setup_id="hl_breakout",
        side="LONG",
        confidence=0.65,
        exchange_ts=1710500000000,
        features={"oracle_px": 97000.0, "mark_px": 97010.0},
    )
    assert ctx.symbol == "BTC"
    assert ctx.setup_type == "hl_breakout"
    assert ctx.bias == "bullish"
    assert ctx.confidence_score == 0.65
    assert ctx.key_level == 97000.0
    assert ctx.narrative == DEFAULT_NARRATIVE
    assert ctx.trigger == DEFAULT_TRIGGER
    assert ctx.fta_zone == DEFAULT_FTA_ZONE
    assert ctx.stop_loss == DEFAULT_STOP_LOSS


def test_build_context_from_signal_short() -> None:
    ctx = build_context_from_signal(
        symbol="ETH",
        setup_id="hl_trend_continuation",
        side="SHORT",
        confidence=0.7,
        exchange_ts=0,
        features=None,
    )
    assert ctx.bias == "bearish"


# ---------------------------------------------------------------------------
# PreTradeContextValidator completeness
# ---------------------------------------------------------------------------


def test_completeness_count_minimal_context() -> None:
    """Minimal context (setup + bias from side + key_level from oracle) -> at least 3."""
    ctx = build_context_from_signal(
        symbol="BTC",
        setup_id="hl_trend",
        side="LONG",
        confidence=0.6,
        exchange_ts=0,
        features={"oracle_px": 50000.0},
    )
    # Filled: bias (LONG->bullish), key_level (50000), setup_type
    n = completeness_count(ctx)
    assert n >= 3
    assert n <= 9


def test_completeness_score_range() -> None:
    ctx = build_context_from_signal(
        symbol="BTC",
        setup_id="hl_trend",
        side="LONG",
        confidence=0.6,
        exchange_ts=0,
        features={},
    )
    score = completeness_score(ctx)
    assert 0.0 <= score <= 1.0


def test_validator_pass_when_above_threshold() -> None:
    validator = PreTradeContextValidator(min_completeness_fields=2, blocking=True)
    ctx = build_context_from_signal(
        symbol="BTC",
        setup_id="hl_trend",
        side="LONG",
        confidence=0.7,
        exchange_ts=0,
        features={"oracle_px": 50000.0},
    )
    passed, score, reason = validator.validate(ctx)
    assert passed is True
    assert score >= 0.0
    assert reason is None


def test_validator_block_when_below_threshold() -> None:
    validator = PreTradeContextValidator(min_completeness_fields=9, blocking=True)
    ctx = build_context_from_signal(
        symbol="BTC",
        setup_id="hl_trend",
        side="LONG",
        confidence=0.6,
        exchange_ts=0,
        features={},
    )
    passed, score, reason = validator.validate(ctx)
    assert passed is False
    assert "pre_trade_incomplete" in (reason or "")
    assert score < 1.0


def test_validator_log_only_always_passes() -> None:
    validator = PreTradeContextValidator(min_completeness_fields=9, blocking=False)
    ctx = build_context_from_signal(
        symbol="BTC",
        setup_id="hl_trend",
        side="LONG",
        confidence=0.6,
        exchange_ts=0,
        features={},
    )
    passed, score, reason = validator.validate(ctx)
    assert passed is True
    assert "pre_trade_incomplete" in (reason or "")
