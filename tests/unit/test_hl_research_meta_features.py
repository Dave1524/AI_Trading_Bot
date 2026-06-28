"""Price-feature vectorizer tests — RESEARCH-001 §3 S3, §6.

Proves the meta-labeler's feature contract: a fixed ordered vector of price-derivable, stationary
features; directional features oriented by ``side``; microstructure/macro keys excluded (GARCH
validity); and a finite ``0.0`` for every missing/zero-denominator input. Named ``test_hl_*`` so
the ``make test-hl`` gate collects it. Pure — synthetic snapshots, no dataset or ML deps.
"""

from __future__ import annotations

import math

from research.label_row import LabeledRow
from research.meta_features import META_FEATURE_NAMES, vectorize_row


def _row(features: dict, *, side: str = "LONG", entry_px: float = 100.0) -> LabeledRow:
    return LabeledRow(
        features=features, y=1, t0_ms=0, t1_ms=500, symbol="BTC", side=side,
        setup_id="hl_trend_continuation", regime="TRENDING", entry_px=entry_px,
        stop_px=99.0, target_px=102.0, gross_r=1.0, net_r=0.5, cost_r=0.3,
        exit_reason="target_hit", bars_held=3, complete=True,
    )


_FULL = {
    "atr_1m": 2.0, "ema9_1m": 96.0, "ema20_1m": 94.0, "vwap_1m": 95.0, "adx_1m": 30.0,
    "bb_upper_1m": 104.0, "bb_lower_1m": 92.0, "rel_volume_1m": 1.5,
    "range_pct": 0.7, "range_span_bps": 120.0,
    # microstructure/macro present in a real snapshot but MUST be ignored:
    "l2_imbalance": 0.4, "ofi": -3.0, "spread_bps": 1.2, "funding_rate": 0.0001,
    "open_interest": 1_000_000.0,
}


def test_hl_research_meta_features_vector_length_matches_names() -> None:
    vec = vectorize_row(_row(_FULL))
    assert len(vec) == len(META_FEATURE_NAMES)
    assert all(math.isfinite(v) for v in vec)


def test_hl_research_meta_features_named_values_match_hand_computation() -> None:
    vec = dict(zip(META_FEATURE_NAMES, vectorize_row(_row(_FULL))))
    # LONG, entry 100, atr 2 → (100-96)/2 = 2.0 ; (100-94)/2 = 3.0 ; (96-94)/2 = 1.0 ; (100-95)/2 = 2.5
    assert vec["trend_close_ema9_atr"] == 2.0
    assert vec["trend_close_ema20_atr"] == 3.0
    assert vec["trend_ema9_ema20_atr"] == 1.0
    assert vec["trend_close_vwap_atr"] == 2.5
    assert vec["adx"] == 30.0
    assert vec["bb_pctb"] == (100.0 - 92.0) / (104.0 - 92.0)  # %B
    assert vec["bb_width_atr"] == (104.0 - 92.0) / 2.0
    assert vec["atr_pct"] == 2.0 / 100.0
    assert vec["rel_volume"] == 1.5
    assert vec["range_pct"] == 0.7
    assert vec["range_span_bps"] == 120.0


def test_hl_research_meta_features_side_orients_directional_features() -> None:
    long_vec = dict(zip(META_FEATURE_NAMES, vectorize_row(_row(_FULL, side="LONG"))))
    short_vec = dict(zip(META_FEATURE_NAMES, vectorize_row(_row(_FULL, side="SHORT"))))
    # SHORT flips the sign of every ATR-distance trend feature; non-directional ones are unchanged.
    assert short_vec["trend_close_ema9_atr"] == -long_vec["trend_close_ema9_atr"]
    assert short_vec["trend_ema9_ema20_atr"] == -long_vec["trend_ema9_ema20_atr"]
    assert short_vec["adx"] == long_vec["adx"]
    assert short_vec["range_pct"] == long_vec["range_pct"]


def test_hl_research_meta_features_excludes_microstructure_and_macro() -> None:
    excluded = {"l2_imbalance", "ofi", "spread_bps", "depth_bid_50bps", "depth_ask_50bps",
                "funding_rate", "open_interest"}
    assert excluded.isdisjoint(META_FEATURE_NAMES)


def test_hl_research_meta_features_missing_inputs_are_neutral_zero() -> None:
    vec = vectorize_row(_row({}))  # empty snapshot → every feature guarded to 0.0
    assert vec == [0.0] * len(META_FEATURE_NAMES)


def test_hl_research_meta_features_zero_atr_does_not_divide_by_zero() -> None:
    snapshot = {**_FULL, "atr_1m": 0.0}
    vec = dict(zip(META_FEATURE_NAMES, vectorize_row(_row(snapshot))))
    assert vec["trend_close_ema9_atr"] == 0.0
    assert vec["bb_width_atr"] == 0.0
    assert vec["atr_pct"] == 0.0
    # %B has its own denominator (band width), so it still computes:
    assert vec["bb_pctb"] == (100.0 - 92.0) / (104.0 - 92.0)


def test_hl_research_meta_features_none_values_are_neutral() -> None:
    snapshot = {"atr_1m": None, "ema9_1m": None, "adx_1m": None, "range_pct": None}
    assert vectorize_row(_row(snapshot)) == [0.0] * len(META_FEATURE_NAMES)


def test_hl_research_meta_features_deterministic() -> None:
    assert vectorize_row(_row(_FULL)) == vectorize_row(_row(_FULL))
