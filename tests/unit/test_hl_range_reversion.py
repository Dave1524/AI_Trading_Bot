"""TDD tests for hl_range_reversion plugin (Phase 2, structural-R program).

Range Reversion enters the structural range extremes (LONG at range_pct <= 0.20,
SHORT at range_pct >= 0.80), using an L2-imbalance confirmation gate, with
stop_px = Level-2 beyond the extreme (range_low/range_high ± buffer_bps) and
targets[0] = range_mid.

Test structure mirrors test_hl_v_reversal_plugin.py and test_abrupte_ontsnapping.py.
All via `make test-hl` / `make test-unit` — NEVER raw pytest.
"""

from __future__ import annotations

import pytest

from domain.types import Side
from exits.stop_engine import StopPlan
from exits.trade_intent_hints import BASIS_STRATEGY_HINT, apply_stop_hint
from strategy.meta import StrategyMeta
from strategy.regime_classifier import REGIME_RANGE
from strategy.registry import build_enabled, get, get_meta
from allocator.families import DEFAULT_FAMILIES
from allocator.deterministic import _ALL_KNOWN_SETUPS
from risk.hl_no_trade_zone import no_trade_zone_reason

from tests.unit.test_hl_strategies import make_features

# Import triggers the @register decorator — must succeed before any other test.
from strategy.plugins import hl_range_reversion  # noqa: F401
from strategy.plugins.hl_range_reversion import SETUP_ID, RangeReversionStrategy


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _config(**overrides) -> dict:
    """Minimal config dict for RangeReversionStrategy, with sane defaults."""
    base = {
        "range_reversion_long_max": 0.20,
        "range_reversion_short_min": 0.80,
        "range_reversion_imbalance_min": 0.10,
        "range_reversion_stop_buffer_bps": 10.0,
        "confidence": 0.65,
        "default_size": 1.0,
        "spread_bps_lockout": 20.0,
        "vol_lockout_atr_bps": 100.0,
        "management_profiles": {
            SETUP_ID: {"stop_style": "ratchet", "tp_split": "40_40_20"}
        },
    }
    base.update(overrides)
    return base


def _config_1m(**overrides) -> dict:
    """Config that forces the strategy onto the 1m path (falling-knife gate ACTIVE).

    The live meta is bar_interval="1d" (gate OFF, B8c). Passing bar_interval="1m"
    exercises the retained 1m-path gate so a future re-base re-enables it.
    """
    return _config(bar_interval="1m", **overrides)


def _features(
    range_pct: float | None = 0.10,
    range_low: float | None = 90.0,
    range_high: float | None = 110.0,
    mark_px: float | None = 92.0,
    l2_imbalance: float | None = 0.20,
    **overrides,
) -> dict:
    """Build a feature snapshot with structural range levels and confirmation."""
    range_mid = (
        (range_low + range_high) / 2.0
        if range_low is not None and range_high is not None
        else None
    )
    base = dict(
        atr_1m=0.5,           # stays inside vol_lockout_atr_bps
        adx_1m=25.0,
        spread_bps=2.0,
        oracle_px=mark_px,
        symbol="BTC",
        updated_ts_ms=1_700_000_000_000,
        range_pct=range_pct,
        range_low=range_low,
        range_high=range_high,
        range_mid=range_mid,
        mark_px=mark_px,
        l2_imbalance=l2_imbalance,
    )
    base.update(overrides)
    return make_features(**base)


def _fire(strategy: RangeReversionStrategy, **feature_kwargs):
    """Single on_bar call; returns the result."""
    return strategy.on_bar(_features(**feature_kwargs))


# ---------------------------------------------------------------------------
# 1. Registration / wiring
# ---------------------------------------------------------------------------

def test_setup_id_is_registered():
    """get(SETUP_ID) returns the new class (registry-level)."""
    assert get(SETUP_ID) is RangeReversionStrategy


def test_meta_family_is_reversion():
    meta = get_meta(SETUP_ID)
    assert isinstance(meta, StrategyMeta)
    assert meta.family == "reversion"


def test_meta_valid_regimes_is_range_only():
    meta = get_meta(SETUP_ID)
    assert meta.valid_regimes == frozenset({REGIME_RANGE})


def test_build_enabled_instantiates_it():
    cfg = _config()
    cfg["strategies_enabled"] = [SETUP_ID]
    instances = build_enabled(cfg)
    assert len(instances) == 1
    assert isinstance(instances[0], RangeReversionStrategy)


def test_default_families_entry():
    """DEFAULT_FAMILIES must list hl_range_reversion → 'reversion'."""
    assert DEFAULT_FAMILIES.get("hl_range_reversion") == "reversion"


def test_all_known_setups_entry():
    """_ALL_KNOWN_SETUPS must include hl_range_reversion."""
    assert "hl_range_reversion" in _ALL_KNOWN_SETUPS


# ---------------------------------------------------------------------------
# 2. Entry band — basic fire / no-fire
# ---------------------------------------------------------------------------

def test_long_fires_at_deep_support():
    """range_pct=0.10 (deep support) with confirmation → LONG signal."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.10, l2_imbalance=0.20)
    assert sig is not None
    assert sig.side == Side.LONG
    assert sig.setup_id == SETUP_ID


def test_short_fires_at_deep_resistance():
    """range_pct=0.90 (deep resistance) with confirmation → SHORT signal."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.90, mark_px=108.0, l2_imbalance=-0.20)
    assert sig is not None
    assert sig.side == Side.SHORT


def test_no_signal_at_mid_range():
    """range_pct=0.50 (mid-range) → None (not an extreme)."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.50, l2_imbalance=0.20)
    assert sig is None


def test_no_signal_at_long_shoulder():
    """range_pct=0.30 (shoulder, above 0.20 band) → None for LONG."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.30, l2_imbalance=0.20)
    assert sig is None


def test_no_signal_at_short_shoulder():
    """range_pct=0.70 (shoulder, below 0.80 band) → None for SHORT."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.70, l2_imbalance=-0.20)
    assert sig is None


def test_long_fires_at_exact_long_max_boundary():
    """range_pct == range_reversion_long_max (0.20) fires inclusive <=."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.20, l2_imbalance=0.20)
    assert sig is not None
    assert sig.side == Side.LONG


def test_short_fires_at_exact_short_min_boundary():
    """range_pct == range_reversion_short_min (0.80) fires inclusive >=."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.80, mark_px=106.0, l2_imbalance=-0.20)
    assert sig is not None
    assert sig.side == Side.SHORT


# ---------------------------------------------------------------------------
# 3. Falling-knife gate — interval-aware (B8c)
#
# The gate confirms a fade with an *instantaneous* l2_imbalance. At the live 1d
# interval that single once-per-bar sample degenerates into a permanent veto in a
# trending book (report §3 B8c), and the backtest that validated the strategy's
# edge ran with the gate OFF. So the gate is ACTIVE only on the 1m path; at 1d
# (the live meta) a non-confirming / missing l2_imbalance no longer blocks.
# ---------------------------------------------------------------------------

# --- 3a. 1m path: the gate still confirms and blocks (retained behaviour) -----

def test_1m_long_fires_with_positive_imbalance():
    """1m LONG: buyers stepping in (l2_imbalance > imbalance_min) → fires."""
    s = RangeReversionStrategy(_config_1m())
    sig = _fire(s, range_pct=0.10, l2_imbalance=0.20)
    assert sig is not None
    assert sig.side == Side.LONG


def test_1m_long_blocked_with_negative_imbalance():
    """1m LONG: sellers still in charge (l2_imbalance < 0) → None (falling knife)."""
    s = RangeReversionStrategy(_config_1m())
    sig = _fire(s, range_pct=0.10, l2_imbalance=-0.20)
    assert sig is None


def test_1m_short_fires_with_negative_imbalance():
    """1m SHORT: sellers stepping in → fires."""
    s = RangeReversionStrategy(_config_1m())
    sig = _fire(s, range_pct=0.90, mark_px=108.0, l2_imbalance=-0.20)
    assert sig is not None
    assert sig.side == Side.SHORT


def test_1m_short_blocked_with_positive_imbalance():
    """1m SHORT: buyers still in charge → None (rising knife)."""
    s = RangeReversionStrategy(_config_1m())
    sig = _fire(s, range_pct=0.90, mark_px=108.0, l2_imbalance=0.20)
    assert sig is None


def test_1m_long_at_exactly_imbalance_min_is_blocked():
    """1m: l2_imbalance exactly at imbalance_min (0.10) → None (strict >)."""
    s = RangeReversionStrategy(_config_1m())
    sig = _fire(s, range_pct=0.10, l2_imbalance=0.10)
    assert sig is None


def test_1m_long_just_above_imbalance_min_fires():
    """1m: l2_imbalance just above imbalance_min → fires."""
    s = RangeReversionStrategy(_config_1m())
    sig = _fire(s, range_pct=0.10, l2_imbalance=0.11)
    assert sig is not None


def test_1m_short_at_exactly_minus_imbalance_min_is_blocked():
    """1m: l2_imbalance exactly at -imbalance_min (-0.10) → None (strict <)."""
    s = RangeReversionStrategy(_config_1m())
    sig = _fire(s, range_pct=0.90, mark_px=108.0, l2_imbalance=-0.10)
    assert sig is None


def test_1m_short_just_below_minus_imbalance_min_fires():
    """1m: l2_imbalance just below -imbalance_min → fires."""
    s = RangeReversionStrategy(_config_1m())
    sig = _fire(s, range_pct=0.90, mark_px=108.0, l2_imbalance=-0.11)
    assert sig is not None


def test_1m_missing_l2_imbalance_returns_none():
    """1m: l2_imbalance=None → no confirmation possible → None."""
    s = RangeReversionStrategy(_config_1m())
    sig = _fire(s, range_pct=0.10, l2_imbalance=None)
    assert sig is None


# --- 3b. 1d path (live meta): the gate is OFF — imbalance never blocks --------

def test_1d_long_fires_despite_negative_imbalance():
    """1d LONG at a support extreme fires even with an opposing (falling-knife)
    l2_imbalance — the degenerate once/day sample no longer vetoes (B8c)."""
    s = RangeReversionStrategy(_config())  # default → bar_interval="1d"
    sig = _fire(s, range_pct=0.10, l2_imbalance=-0.89)
    assert sig is not None
    assert sig.side == Side.LONG


def test_1d_short_fires_despite_positive_imbalance():
    """1d SHORT at a resistance extreme fires even with an opposing imbalance."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.90, mark_px=108.0, l2_imbalance=0.89)
    assert sig is not None
    assert sig.side == Side.SHORT


def test_1d_fires_with_missing_l2_imbalance():
    """1d: a missing l2_imbalance (no order book) no longer blocks — matches the
    price-action harness that validated the edge."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.10, l2_imbalance=None)
    assert sig is not None
    assert sig.side == Side.LONG


def test_1d_at_imbalance_min_boundary_fires():
    """1d: l2_imbalance at the 1m block boundary (0.10) still fires (gate inert)."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.10, l2_imbalance=0.10)
    assert sig is not None


def test_1d_still_gated_by_range_band():
    """1d: dropping the falling-knife gate does NOT open mid-range entries — the
    structural extreme band (range_pct) is the surviving selector."""
    s = RangeReversionStrategy(_config())
    assert _fire(s, range_pct=0.50, l2_imbalance=-0.89) is None  # mid-range → None
    assert _fire(s, range_pct=0.30, l2_imbalance=-0.89) is None  # shoulder → None


def test_default_meta_bar_interval_is_1d():
    """Guard: the live meta stays 1d — if it flips to 1m the gate re-activates and
    the 3b assertions above must be revisited."""
    assert get_meta(SETUP_ID).bar_interval == "1d"


# ---------------------------------------------------------------------------
# 4. Warmup / lockout / failure-safe
# ---------------------------------------------------------------------------

def test_range_pct_none_warmup_returns_none():
    """range_pct=None (feature engine still warming up) → None."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=None, l2_imbalance=0.20)
    assert sig is None


def test_range_low_none_returns_none():
    """range_low=None (cannot build stop hint) → None."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.10, range_low=None, l2_imbalance=0.20)
    assert sig is None


def test_range_high_none_returns_none():
    """range_high=None → None."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.90, range_high=None, mark_px=108.0, l2_imbalance=-0.20)
    assert sig is None


def test_volatility_lockout_returns_none():
    """RegimeFilter.volatility_lockout blocks entry first (wide spread)."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.10, l2_imbalance=0.20, spread_bps=50.0)
    assert sig is None


def test_degenerate_range_low_equals_high_no_crash():
    """range_low == range_high (zero-width range) — must not raise."""
    s = RangeReversionStrategy(_config())
    try:
        _fire(s, range_pct=0.10, range_low=100.0, range_high=100.0, l2_imbalance=0.20)
        # May return None or a signal — must not raise regardless.
    except Exception as exc:
        pytest.fail(f"on_bar raised on degenerate range: {exc}")


def test_missing_mark_px_no_crash_no_signal():
    """Missing mark_px — must not raise."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.10, mark_px=None, l2_imbalance=0.20)
    # Either None or a valid signal — the critical thing is no raise.
    assert sig is None or hasattr(sig, "side")


def test_all_none_features_no_crash():
    """Fully-None snapshot (make_features default) → None, never raises."""
    s = RangeReversionStrategy(_config())
    result = s.on_bar(make_features())
    assert result is None


# ---------------------------------------------------------------------------
# 5. Stop & target hints (Phase-1 reuse)
# ---------------------------------------------------------------------------

def test_long_stop_px_is_below_range_low():
    """LONG stop_px is strictly below range_low by ~stop_buffer_bps."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.10, range_low=90.0, l2_imbalance=0.20)
    assert sig is not None
    assert sig.stop_px is not None
    # stop = range_low * (1 - buf/10000) → strictly below range_low
    expected = 90.0 * (1 - 10.0 / 10_000.0)
    assert sig.stop_px == pytest.approx(expected)
    assert sig.stop_px < 90.0


def test_short_stop_px_is_above_range_high():
    """SHORT stop_px is strictly above range_high by ~stop_buffer_bps."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.90, range_high=110.0, mark_px=108.0, l2_imbalance=-0.20)
    assert sig is not None
    assert sig.stop_px is not None
    expected = 110.0 * (1 + 10.0 / 10_000.0)
    assert sig.stop_px == pytest.approx(expected)
    assert sig.stop_px > 110.0


def test_stop_buffer_bps_is_configurable():
    """stop_buffer_bps knob is honoured."""
    s = RangeReversionStrategy(_config(range_reversion_stop_buffer_bps=20.0))
    sig = _fire(s, range_pct=0.10, range_low=90.0, l2_imbalance=0.20)
    assert sig is not None
    assert sig.stop_px == pytest.approx(90.0 * (1 - 20.0 / 10_000.0))


def test_first_target_equals_range_mid():
    """targets[0] must equal the feature-snapshot's range_mid."""
    s = RangeReversionStrategy(_config())
    range_low, range_high = 90.0, 110.0
    expected_mid = (range_low + range_high) / 2.0  # 100.0
    sig = _fire(s, range_pct=0.10, range_low=range_low, range_high=range_high, l2_imbalance=0.20)
    assert sig is not None
    assert len(sig.targets) >= 1
    assert sig.targets[0] == pytest.approx(expected_mid)


def test_targets_hint_set_on_short_signal():
    """SHORT targets[0] equals range_mid as well."""
    s = RangeReversionStrategy(_config())
    range_low, range_high = 90.0, 110.0
    expected_mid = 100.0
    sig = _fire(s, range_pct=0.90, range_low=range_low, range_high=range_high,
                mark_px=108.0, l2_imbalance=-0.20)
    assert sig is not None
    assert len(sig.targets) >= 1
    assert sig.targets[0] == pytest.approx(expected_mid)


# ---------------------------------------------------------------------------
# 6. End-to-end through the risk planner (stop hint honoured / rejected)
# ---------------------------------------------------------------------------

def test_valid_stop_hint_wider_than_floor_is_honoured():
    """Given a wide stop hint (past min_atr_pct floor), apply_stop_hint picks it."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.10, range_low=90.0, l2_imbalance=0.20)
    assert sig is not None and sig.stop_px is not None

    entry = 92.0  # mark_px in _features defaults
    # ATR plan that is tighter than the structural stop
    atr_plan = StopPlan(
        stop_px=entry - 0.5, stop_distance=0.5, k_used=2.0,
        basis="atr", regime="RANGE", reduce_size_signal=False,
    )
    # sig.stop_px ≈ 89.91, entry=92.0, distance ≈ 2.09 → well above min_atr_pct=0.001
    out = apply_stop_hint(atr_plan, sig.stop_px, entry, "LONG", {"min_atr_pct": 0.001})
    assert out.basis == BASIS_STRATEGY_HINT
    assert out.stop_px == pytest.approx(sig.stop_px)


def test_stop_hint_tighter_than_floor_keeps_atr_plan():
    """When stop hint is too tight (inside min_atr_pct floor), ATR plan stands.

    Proves structure can NEVER make the stop tighter (which would INCREASE size).
    """
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.10, range_low=90.0, l2_imbalance=0.20)
    assert sig is not None and sig.stop_px is not None

    # Entry very close to stop — the hint's distance is sub-floor.
    entry = 90.001  # nearly at range_low; hint ≈ range_low * (1 - 10bps) ≈ 89.991
    atr_plan = StopPlan(
        stop_px=entry - 5.0, stop_distance=5.0, k_used=2.0,
        basis="atr", regime="RANGE", reduce_size_signal=False,
    )
    # Force a very high min_atr_pct so the hint is considered too tight
    out = apply_stop_hint(atr_plan, sig.stop_px, entry, "LONG", {"min_atr_pct": 0.10})
    assert out is atr_plan
    assert out.basis == "atr"


# ---------------------------------------------------------------------------
# 7. Self-veto proof (MANDATORY — couples with hl_no_trade_zone defaults)
# ---------------------------------------------------------------------------

def _veto_config() -> dict:
    """Default no-trade-zone risk config."""
    return {
        "no_trade_zone_enabled": True,
        "no_trade_zone_mid_low": 0.40,
        "no_trade_zone_mid_high": 0.60,
        "no_trade_zone_long_max": 0.70,
        "no_trade_zone_short_min": 0.30,
    }


def test_long_at_range_pct_0p10_passes_no_trade_zone():
    """A LONG at range_pct=0.10 is in the allowed zone (no self-veto)."""
    features = _features(range_pct=0.10, l2_imbalance=0.20)
    reason = no_trade_zone_reason(Side.LONG, 92.0, features, _veto_config())
    assert reason is None, f"Expected no veto, got {reason!r}"


def test_short_at_range_pct_0p90_passes_no_trade_zone():
    """A SHORT at range_pct=0.90 is in the allowed zone (no self-veto)."""
    features = _features(range_pct=0.90, mark_px=108.0, l2_imbalance=-0.20)
    reason = no_trade_zone_reason(Side.SHORT, 108.0, features, _veto_config())
    assert reason is None, f"Expected no veto, got {reason!r}"


def test_coupling_guard_long_max_inside_mid_low():
    """Regression pin: range_reversion_long_max < no_trade_zone_mid_low.

    If a future edit pushes mid_low below long_max (0.20), the plugin's LONG band
    would overlap the veto's mid-range, causing a self-veto. This assertion fails
    loudly before that happens.
    """
    veto_cfg = _veto_config()
    plugin_long_max = _config()["range_reversion_long_max"]
    no_trade_mid_low = veto_cfg["no_trade_zone_mid_low"]
    assert plugin_long_max < no_trade_mid_low, (
        f"Self-veto overlap: range_reversion_long_max ({plugin_long_max}) "
        f">= no_trade_zone_mid_low ({no_trade_mid_low}) — plugin's LONG band "
        "would be vetoed by the mid-range gate"
    )


def test_coupling_guard_short_min_outside_mid_high():
    """Regression pin: range_reversion_short_min > no_trade_zone_mid_high.

    If a future edit pushes mid_high above short_min (0.80), the plugin's SHORT
    band would overlap the veto's mid-range.
    """
    veto_cfg = _veto_config()
    plugin_short_min = _config()["range_reversion_short_min"]
    no_trade_mid_high = veto_cfg["no_trade_zone_mid_high"]
    assert plugin_short_min > no_trade_mid_high, (
        f"Self-veto overlap: range_reversion_short_min ({plugin_short_min}) "
        f"<= no_trade_zone_mid_high ({no_trade_mid_high}) — plugin's SHORT band "
        "would be vetoed by the mid-range gate"
    )


# ---------------------------------------------------------------------------
# 8. Signal quality fields
# ---------------------------------------------------------------------------

def test_signal_carries_rationale():
    """Emitted signal has a non-empty rationale string."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.10, l2_imbalance=0.20)
    assert sig is not None
    assert sig.rationale  # non-empty


def test_signal_carries_management_profile():
    """management_profile is resolved from config (ratchet / 40_40_20)."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.10, l2_imbalance=0.20)
    assert sig is not None
    assert sig.management_profile is not None
    assert sig.management_profile.stop_style == "ratchet"


def test_signal_has_entry_conditions():
    """entry_conditions (M2.3 diagnostic) is a non-empty list on a fired signal."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.10, l2_imbalance=0.20)
    assert sig is not None
    assert sig.entry_conditions is not None
    assert len(sig.entry_conditions) > 0
    # All conditions on a fired signal should be met=True
    for cond in sig.entry_conditions:
        assert cond.met is True


# ---------------------------------------------------------------------------
# 9. A2 — HTF stop-hint geometry (side-correct + entry-relative)
#
# At daily bars the session range adapts slower than the day's move, so the
# *entry price* (mark_px) can sit BEYOND the recorded structural extreme:
#   - SHORT near the top: range_pct >= 0.80 but mark_px has pierced ABOVE
#     range_high → the old `range_high * (1 + buf)` hint lands BELOW entry =
#     wrong side → side-violation warning + ATR-planner fallback.
#   - LONG near the bottom: mark_px has pierced BELOW range_low → the old
#     `range_low * (1 - buf)` hint lands ABOVE entry = wrong side.
# The fix anchors the hint to the side-relevant level OR the entry, whichever
# is further into the loss direction, so the hint is always on the correct
# side of entry. The non-pierce path (the normal case) is unchanged.
# ---------------------------------------------------------------------------

def test_short_stop_hint_side_correct_when_price_pierced_above_high():
    """SHORT at a daily bar where mark_px has pierced ABOVE range_high: the
    emitted stop_px must sit ABOVE entry (loss direction), not below."""
    s = RangeReversionStrategy(_config())
    # range_pct >= short_min, but mark_px (112) > range_high (110): price pierced.
    sig = _fire(s, range_pct=0.95, range_low=90.0, range_high=110.0,
                mark_px=112.0, l2_imbalance=-0.20)
    assert sig is not None
    assert sig.side == Side.SHORT
    assert sig.stop_px is not None
    # Stop MUST be strictly above the entry price (correct loss side for a SHORT).
    assert sig.stop_px > 112.0, (
        f"SHORT stop_px {sig.stop_px} must be above pierced entry 112.0"
    )


def test_long_stop_hint_side_correct_when_price_pierced_below_low():
    """LONG at a daily bar where mark_px has pierced BELOW range_low: the
    emitted stop_px must sit BELOW entry (loss direction), not above."""
    s = RangeReversionStrategy(_config())
    # range_pct <= long_max, but mark_px (88) < range_low (90): price pierced.
    sig = _fire(s, range_pct=0.05, range_low=90.0, range_high=110.0,
                mark_px=88.0, l2_imbalance=0.20)
    assert sig is not None
    assert sig.side == Side.LONG
    assert sig.stop_px is not None
    assert sig.stop_px < 88.0, (
        f"LONG stop_px {sig.stop_px} must be below pierced entry 88.0"
    )


def test_short_pierced_stop_hint_passes_apply_stop_hint_side_check():
    """The pierced-price SHORT hint must SURVIVE apply_stop_hint's side check
    (no fallback to the ATR planner) — the whole point of the A2 fix."""
    s = RangeReversionStrategy(_config())
    entry = 112.0
    sig = _fire(s, range_pct=0.95, range_low=90.0, range_high=110.0,
                mark_px=entry, l2_imbalance=-0.20)
    assert sig is not None and sig.stop_px is not None
    # ATR plan tighter than the structural stop; min_atr_pct floor is permissive.
    atr_plan = StopPlan(
        stop_px=entry + 0.5, stop_distance=0.5, k_used=2.0,
        basis="atr", regime="RANGE", reduce_size_signal=False,
    )
    # min_atr_pct=0.0001 → floor 0.0112; the pierced hint distance (~0.112) clears
    # it comfortably, so only the side check is under test here.
    out = apply_stop_hint(atr_plan, sig.stop_px, entry, "SHORT", {"min_atr_pct": 0.0001})
    assert out.basis == BASIS_STRATEGY_HINT, (
        "pierced SHORT hint should be accepted, not fall back to the ATR plan"
    )
    assert out.stop_px == pytest.approx(sig.stop_px)


def test_short_non_pierce_geometry_unchanged():
    """Regression: when mark_px is INSIDE the range (the normal case), the SHORT
    stop hint is still anchored to range_high (existing behaviour preserved)."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.90, range_low=90.0, range_high=110.0,
                mark_px=108.0, l2_imbalance=-0.20)
    assert sig is not None
    assert sig.stop_px == pytest.approx(110.0 * (1 + 10.0 / 10_000.0))


def test_long_non_pierce_geometry_unchanged():
    """Regression: LONG with mark_px inside the range still anchors to range_low."""
    s = RangeReversionStrategy(_config())
    sig = _fire(s, range_pct=0.10, range_low=90.0, range_high=110.0,
                mark_px=92.0, l2_imbalance=0.20)
    assert sig is not None
    assert sig.stop_px == pytest.approx(90.0 * (1 - 10.0 / 10_000.0))
