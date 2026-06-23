"""B2 Part 2 — Funding Carry strategy plugin (HTF re-basing epic).

Carry holds the side that is *paid* funding, gated by carry-vs-cost: it enters only
when expected accrued carry over the expected hold clears the round-trip cost.

Covers the brief's strategy TDD list:
  - side follows funding sign (positive → SHORT, negative → LONG)
  - cost-clearing gate (carry below cost → no signal; above → fires)
  - slow cadence (one eval per bar window — snag #47)
  - warmup / absent feed is silent (failure-safe)
  - registration + meta declares the carry family

Gate: make test + make lint.
"""

from __future__ import annotations

from domain.types import Side
from strategy.meta import StrategyMeta
from strategy.plugins.funding_carry import SETUP_ID, FundingCarryStrategy
from strategy.registry import get, get_meta

from tests.unit.test_hl_strategies import make_features


def _config(**overrides) -> dict:
    base = {
        # Tuned so a 0.0001/8h rate over 7 daily bars clears 12 bps comfortably:
        #   carry = 0.0001 × (7×24 / 8) = 0.0021 = 21 bps > 12 bps.
        "carry_hold_bars": 7,
        "carry_round_trip_bps": 12.0,
        "carry_stop_atr_mult": 3.0,
        "carry_bar_interval_ms": 86_400_000,  # 1d windows
        "confidence": 0.65,
        "default_size": 1.0,
        "spread_bps_lockout": 20.0,
        "vol_lockout_atr_bps": 100.0,
        "management_profiles": {SETUP_ID: {"stop_style": "ratchet", "tp_split": "30_30_40"}},
    }
    base.update(overrides)
    return base


def _features(rate, *, bar: int = 0, **overrides) -> dict:
    return make_features(
        predicted_funding_rate=rate,
        mark_px=30_000.0,
        oracle_px=30_000.0,
        atr_1m=50.0,  # low enough that the vol lockout never fires
        spread_bps=2.0,
        symbol="BTC",
        updated_ts_ms=1_700_000_000_000 + bar * 86_400_000,
        **overrides,
    )


# ---------------------------------------------------------------------------
# Registration + meta
# ---------------------------------------------------------------------------

def test_carry_is_registered():
    assert get(SETUP_ID) is FundingCarryStrategy


def test_carry_meta_declares_carry_family():
    meta = get_meta(SETUP_ID)
    assert isinstance(meta, StrategyMeta)
    assert meta.family == "carry"
    assert meta.setup_id == SETUP_ID
    assert 0.0 < meta.capital_pct <= 1.0


def test_carry_dormant_until_go():
    """B2 gate: DORMANT pending the harness GO/NO-GO verdict → bar_interval='1m'
    and absent from any live regime rule. Flip to a slow interval only on a GO."""
    assert get_meta(SETUP_ID).bar_interval == "1m"


# ---------------------------------------------------------------------------
# Side follows funding sign
# ---------------------------------------------------------------------------

def test_positive_funding_goes_short():
    s = FundingCarryStrategy(_config())
    sig = s.on_bar(_features(0.0001))
    assert sig is not None
    assert sig.side == Side.SHORT  # longs pay shorts → SHORT collects


def test_negative_funding_goes_long():
    s = FundingCarryStrategy(_config())
    sig = s.on_bar(_features(-0.0001))
    assert sig is not None
    assert sig.side == Side.LONG  # shorts pay longs → LONG collects


# ---------------------------------------------------------------------------
# Cost-clearing gate
# ---------------------------------------------------------------------------

def test_carry_below_cost_no_signal():
    s = FundingCarryStrategy(_config())
    # 0.000001/8h × (7×24/8) = 0.21 bps ≪ 12 bps → no signal.
    assert s.on_bar(_features(0.000001)) is None


def test_carry_above_cost_fires():
    s = FundingCarryStrategy(_config())
    assert s.on_bar(_features(0.0002)) is not None


def test_zero_funding_no_signal():
    s = FundingCarryStrategy(_config())
    assert s.on_bar(_features(0.0)) is None


# ---------------------------------------------------------------------------
# Slow cadence (snag #47 — one eval per bar window)
# ---------------------------------------------------------------------------

def test_evaluates_once_per_bar_window():
    s = FundingCarryStrategy(_config())
    # First tick of bar 0 fires.
    assert s.on_bar(_features(0.0001, bar=0)) is not None
    # A second snapshot in the SAME 1d window is suppressed (intra-bar tick).
    same_window = _features(0.0001, bar=0)
    same_window["updated_ts_ms"] += 60_000  # +1m, still same day bucket
    assert s.on_bar(same_window) is None
    # The next day's window fires again.
    assert s.on_bar(_features(0.0001, bar=1)) is not None


# ---------------------------------------------------------------------------
# Warmup / absent feed is silent (failure-safe)
# ---------------------------------------------------------------------------

def test_absent_feed_is_silent():
    s = FundingCarryStrategy(_config())
    # No predicted_funding_rate AND no spot funding_rate → silent, no error.
    feats = make_features(
        mark_px=30_000.0, oracle_px=30_000.0, atr_1m=50.0, spread_bps=2.0, symbol="BTC"
    )
    assert s.on_bar(feats) is None


def test_falls_back_to_spot_funding_rate():
    s = FundingCarryStrategy(_config())
    feats = _features(None, funding_rate=0.0002)
    sig = s.on_bar(feats)
    assert sig is not None
    assert sig.side == Side.SHORT


# ---------------------------------------------------------------------------
# Stop hint
# ---------------------------------------------------------------------------

def test_emits_interval_aware_stop_hint():
    s = FundingCarryStrategy(_config())
    sig = s.on_bar(_features(0.0001))  # SHORT
    assert sig is not None
    # SHORT stop is ABOVE entry: 30_000 + 3.0×50 = 30_150.
    assert sig.stop_px == 30_150.0
