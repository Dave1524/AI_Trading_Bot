"""M1 — StrategyMeta: a strategy's data-only declaration.

A strategy DECLARES metadata (North Star §5): which regimes / venues / symbols it
is valid in, its authored capital ceiling (capital_pct), a family / correlation
tag, and the key of the management profile it runs. Small, serializable, no I/O.
"""

from __future__ import annotations

import pytest

from strategy.meta import ALL_SYMBOLS, StrategyMeta


def _meta(**overrides) -> StrategyMeta:
    base = dict(
        setup_id="hl_test_setup",
        display_name="Test Setup",
        family="trend",
        valid_regimes=("trending",),
        capital_pct=0.30,
        management_profile_key="hl_test_setup",
    )
    base.update(overrides)
    return StrategyMeta(**base)


# ---------------------------------------------------------------------------
# Construction + defaults
# ---------------------------------------------------------------------------

def test_meta_carries_declared_fields():
    m = _meta()
    assert m.setup_id == "hl_test_setup"
    assert m.display_name == "Test Setup"
    assert m.family == "trend"
    assert m.capital_pct == 0.30
    assert m.management_profile_key == "hl_test_setup"


def test_valid_regimes_normalized_to_frozenset():
    m = _meta(valid_regimes=("trending", "ranging", "trending"))
    assert m.valid_regimes == frozenset({"trending", "ranging"})


def test_venues_defaults_to_hyperliquid():
    m = _meta()
    assert m.venues == frozenset({"hyperliquid"})


def test_symbols_defaults_to_all_symbols_sentinel():
    m = _meta()
    assert m.symbols is ALL_SYMBOLS


def test_explicit_symbols_normalized_to_frozenset():
    m = _meta(symbols=("BTC", "ETH"))
    assert m.symbols == frozenset({"BTC", "ETH"})


def test_meta_is_frozen():
    m = _meta()
    with pytest.raises(Exception):
        m.setup_id = "other"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# matches() — the allocator/registry filter
# ---------------------------------------------------------------------------

def test_matches_when_all_dimensions_align():
    m = _meta(valid_regimes=("trending",), symbols=("BTC",))
    assert m.matches(regime="trending", venue="hyperliquid", symbol="BTC") is True


def test_matches_false_on_wrong_regime():
    m = _meta(valid_regimes=("trending",))
    assert m.matches(regime="ranging", venue="hyperliquid", symbol="BTC") is False


def test_matches_false_on_wrong_venue():
    m = _meta()
    assert m.matches(regime="trending", venue="polymarket", symbol="BTC") is False


def test_matches_all_symbols_sentinel_accepts_any_symbol():
    m = _meta(symbols=ALL_SYMBOLS)
    assert m.matches(regime="trending", venue="hyperliquid", symbol="DOGE") is True


def test_matches_false_on_symbol_not_in_explicit_set():
    m = _meta(symbols=("BTC",))
    assert m.matches(regime="trending", venue="hyperliquid", symbol="ETH") is False


def test_matches_regime_none_skips_regime_check():
    """A caller that does not know the regime (regime=None) only filters on venue/symbol."""
    m = _meta(valid_regimes=("trending",))
    assert m.matches(regime=None, venue="hyperliquid", symbol="BTC") is True


# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------

def test_to_dict_is_serializable_and_round_trips_scalars():
    import json

    m = _meta(valid_regimes=("trending", "ranging"), symbols=("BTC", "ETH"))
    d = m.to_dict()
    raw = json.dumps(d)  # must not raise — frozensets become sorted lists
    again = json.loads(raw)
    assert again["setup_id"] == "hl_test_setup"
    assert again["family"] == "trend"
    assert again["capital_pct"] == 0.30
    assert sorted(again["valid_regimes"]) == ["ranging", "trending"]
    assert sorted(again["symbols"]) == ["BTC", "ETH"]
    assert sorted(again["venues"]) == ["hyperliquid"]


def test_to_dict_all_symbols_serializes_as_null():
    m = _meta(symbols=ALL_SYMBOLS)
    assert m.to_dict()["symbols"] is None
