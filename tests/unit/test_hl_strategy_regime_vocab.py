"""Regime vocabulary regression guard (M1 fix).

Every strategy registered via @register must declare valid_regimes as a subset
of the classifier's output constants {REGIME_TRENDING, REGIME_RANGE, REGIME_VOLATILE}.
A strategy that uses e.g. 'trending' (lowercase) instead of 'TRENDING' will have
StrategyMeta.matches() return False for every RegimeClassifier output — making it
permanently ineligible the moment the allocator wires the regime filter.

This module intentionally has NO autouse isolation fixture so it reads the real
populated registry (the one the TA agent and allocator use at runtime).
"""

from __future__ import annotations

import strategy.breakout  # noqa: F401 — ensure all strategies are imported + registered
import strategy.mean_reversion  # noqa: F401
import strategy.plugins  # noqa: F401 — discovers VReversalStrategy
import strategy.trend  # noqa: F401

from strategy.regime_classifier import REGIME_RANGE, REGIME_TRENDING, REGIME_VOLATILE
from strategy.registry import list_registered

_VALID_VOCAB = frozenset({REGIME_TRENDING, REGIME_RANGE, REGIME_VOLATILE})


def test_all_registered_metas_valid_regimes_use_classifier_constants():
    """Each registered strategy's valid_regimes must be a subset of the classifier's
    output tokens so StrategyMeta.matches() can return True in at least one regime."""
    metas = list_registered()
    assert metas, "Registry is empty — ensure strategy modules are imported above"

    for meta in metas:
        unknown = meta.valid_regimes - _VALID_VOCAB
        assert unknown == frozenset(), (
            f"Strategy '{meta.setup_id}' declares unknown regime tokens {unknown}. "
            f"Use REGIME_TRENDING/REGIME_RANGE/REGIME_VOLATILE from "
            f"strategy.regime_classifier (e.g. 'TRENDING' not 'trending', "
            f"'RANGE' not 'ranging')."
        )


def test_each_registered_strategy_matches_at_least_one_classifier_regime():
    """Confirm StrategyMeta.matches() returns True for at least one real classifier
    output per strategy, so no strategy is permanently locked out."""
    metas = list_registered()
    for meta in metas:
        can_match = any(
            meta.matches(regime=r, venue="hyperliquid", symbol="BTC")
            for r in _VALID_VOCAB
        )
        assert can_match, (
            f"Strategy '{meta.setup_id}' has valid_regimes={sorted(meta.valid_regimes)} "
            f"but matches() returns False for every classifier regime. "
            f"It will never be eligible once the allocator wires the regime filter."
        )
