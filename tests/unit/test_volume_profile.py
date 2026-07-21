"""Unit tests for src/features/volume_profile.py.

Covers RollingVolumeProfile and VolumeProfileLevels per the brief acceptance
criteria (volume-weighted POC / Value Area / LVN-HVN nodes).

Every fixture below is arithmetically determined: the window span, bin width and
per-bin volumes are chosen so the expected POC / value area / node bins follow by
construction, not by observation.
"""

from __future__ import annotations

import pytest

from features.range_levels import RollingRangeLevels
from features.volume_profile import (
    HVN_Z_DEFAULT,
    LVN_POC_FRACTION_DEFAULT,
    VALUE_AREA_PCT_DEFAULT,
    VOLUME_PROFILE_BINS_DEFAULT,
    RollingVolumeProfile,
)

# Bar tuples are (high, low, volume).
_Bar = tuple[float, float, float]


def _feed(vp: RollingVolumeProfile, bars: list[_Bar]):
    """Feed bars in order; return the LAST update()'s result."""
    result = None
    for high, low, volume in bars:
        result = vp.update(high=high, low=low, volume=volume)
    return result


def _wide(n: int, volume: float = 1.0) -> list[_Bar]:
    """n bars spanning the full 90..110 window — sets the span, adds little volume."""
    return [(110.0, 90.0, volume)] * n


# ---------------------------------------------------------------------------
# Module defaults
# ---------------------------------------------------------------------------


def test_volume_profile_default_constants():
    """Module constants have the documented defaults."""
    assert VOLUME_PROFILE_BINS_DEFAULT == 50
    assert VALUE_AREA_PCT_DEFAULT == 0.70
    assert HVN_Z_DEFAULT == 1.0
    assert LVN_POC_FRACTION_DEFAULT == 0.30


# ---------------------------------------------------------------------------
# Warmup (AC #4) — same off-by-one contract as RollingRangeLevels
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("window_bars,min_bars", [
    (100, 10),
    (1440, 60),
    (200, 30),
])
def test_warmup_returns_none_until_min_bars_plus_one(window_bars, min_bars):
    """None until min_bars PRIOR samples exist; non-None on call min_bars+1."""
    vp = RollingVolumeProfile(window_bars=window_bars, min_bars=min_bars)
    for i in range(min_bars):
        result = vp.update(high=101.0 + i, low=99.0 + i, volume=100.0)
        assert result is None, f"Expected None at bar {i + 1} (prior count {i}), got {result}"

    result = vp.update(high=110.0, low=90.0, volume=100.0)
    assert result is not None, "Expected non-None on call min_bars + 1"


# ---------------------------------------------------------------------------
# Spec scenario 1 — one dominant, tightly-clustered volume price
# ---------------------------------------------------------------------------


def test_tight_cluster_poc_lands_in_cluster_with_narrow_value_area():
    """Volume concentrated at ~100 → POC inside the cluster, VA brackets it tightly.

    Window 90..110 (span 20, bin width 0.4) set by two near-empty wide bars; 18
    bars of volume 1000 confined to [99.9, 100.1] straddle the 100.0 bin edge, so
    bins 24 and 25 hold 9000 each and every other bin holds 0.02.
    """
    vp = RollingVolumeProfile(window_bars=100, min_bars=5)
    bars = _wide(2) + [(100.1, 99.9, 1000.0)] * 18
    _feed(vp, bars)
    result = vp.update(high=100.0, low=100.0, volume=1.0)

    assert result is not None
    assert 99.5 <= result.poc <= 100.5, f"POC must land in the volume cluster, got {result.poc}"
    span = 110.0 - 90.0
    assert (result.vah - result.val) < 0.15 * span, (
        f"value area must be tight around a single cluster, got {result.val}..{result.vah}"
    )
    assert result.val <= result.poc <= result.vah


# ---------------------------------------------------------------------------
# Spec scenario 2 — volume spread evenly across the window
# ---------------------------------------------------------------------------


def test_even_spread_value_area_approaches_full_range():
    """Uniform volume → nothing to concentrate, so VA covers ~value_area_pct of the span."""
    vp = RollingVolumeProfile(window_bars=100, min_bars=5)
    _feed(vp, _wide(10, volume=100.0))
    result = vp.update(high=110.0, low=90.0, volume=100.0)

    assert result is not None
    span = 110.0 - 90.0
    assert (result.vah - result.val) >= 0.6 * span, (
        f"uniform volume must give a wide value area, got {result.val}..{result.vah}"
    )


def test_uniform_profile_yields_no_nodes():
    """A perfectly flat profile has no statistically thin or thick bins → all nodes None."""
    vp = RollingVolumeProfile(window_bars=100, min_bars=5)
    _feed(vp, _wide(10, volume=100.0))
    result = vp.update(high=110.0, low=90.0, volume=100.0)

    assert result is not None
    assert result.lvn_above is None
    assert result.lvn_below is None
    assert result.hvn_above is None
    assert result.hvn_below is None


# ---------------------------------------------------------------------------
# Spec scenario 3 — degenerate windows (AC #3): None, never an exception
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bars,reason", [
    ([(100.0, 100.0, 100.0)] * 6, "constant price → zero window span"),
    ([(110.0, 90.0, 0.0)] * 6, "zero total volume"),
    ([(100.0, 100.0, 0.0)] * 6, "zero span AND zero volume"),
])
def test_degenerate_window_returns_none_never_raises(bars, reason):
    vp = RollingVolumeProfile(window_bars=100, min_bars=5)
    assert _feed(vp, bars) is None, f"expected None for: {reason}"


def test_single_flat_bar_window_returns_none():
    """A one-bar prior window with no price span is degenerate, not a crash."""
    vp = RollingVolumeProfile(window_bars=100, min_bars=1)
    vp.update(high=100.0, low=100.0, volume=100.0)
    assert vp.update(high=100.0, low=100.0, volume=100.0) is None


# ---------------------------------------------------------------------------
# AC #5 — prior-window semantics, and the cross-family boundary invariant
# ---------------------------------------------------------------------------


def test_poc_excludes_the_current_bar():
    """A huge-volume bar far from the cluster must NOT move the POC on its own call."""
    vp = RollingVolumeProfile(window_bars=100, min_bars=5)
    _feed(vp, [(101.0, 99.0, 100.0)] * 5)

    result = vp.update(high=200.0, low=190.0, volume=1_000_000.0)
    assert result is not None
    assert 98.0 <= result.poc <= 102.0, (
        f"POC must reflect the prior window, not the current bar, got {result.poc}"
    )


@pytest.mark.parametrize("spike", [
    (200.0, 190.0, 1_000_000.0),
    (60.0, 50.0, 1_000_000.0),
])
def test_volume_profile_and_range_levels_share_the_same_bar_boundary(spike):
    """Both families must include/exclude the SAME bar on every call.

    If one included the current bar while the other excluded it, every comparison
    between vp_* and range_* would be silently off by one bar.
    """
    vp = RollingVolumeProfile(window_bars=100, min_bars=5)
    rr = RollingRangeLevels(window_bars=100, min_bars=5)
    cluster: list[_Bar] = [(101.0, 99.0, 100.0)] * 5
    for high, low, volume in cluster:
        vp.update(high=high, low=low, volume=volume)
        rr.update(high=high, low=low)

    # The spike's own call: neither family may see it yet.
    spike_high, spike_low, spike_vol = spike
    vp_on_spike = vp.update(high=spike_high, low=spike_low, volume=spike_vol)
    rr_on_spike = rr.update(high=spike_high, low=spike_low)
    assert vp_on_spike is not None and rr_on_spike is not None
    assert 98.0 <= vp_on_spike.poc <= 102.0, "VP still excludes the spike bar"
    assert rr_on_spike.high == pytest.approx(101.0), "range levels still exclude the spike bar"
    assert rr_on_spike.low == pytest.approx(99.0)

    # The next call: both families must now see it.
    vp_after = vp.update(high=100.0, low=100.0, volume=1.0)
    rr_after = rr.update(high=100.0, low=100.0)
    assert vp_after is not None and rr_after is not None
    vp_moved = not (98.0 <= vp_after.poc <= 102.0)
    rr_moved = rr_after.high > 101.0 or rr_after.low < 99.0
    assert vp_moved and rr_moved, (
        "both families must admit the spike on the same call — "
        f"vp_moved={vp_moved} rr_moved={rr_moved}"
    )


def test_window_eviction_drops_a_stale_volume_spike():
    """A spike that scrolls past window_bars stops dominating the POC."""
    window = 10
    vp = RollingVolumeProfile(window_bars=window, min_bars=5)
    _feed(vp, [(101.0, 99.0, 100.0)] * 5)
    vp.update(high=200.0, low=190.0, volume=1_000_000.0)

    visible = vp.update(high=101.0, low=99.0, volume=100.0)
    assert visible is not None
    assert visible.poc > 150.0, "spike must dominate the POC while inside the window"

    after = _feed(vp, [(101.0, 99.0, 100.0)] * (window + 1))
    assert after is not None
    assert 98.0 <= after.poc <= 102.0, "spike must be evicted once it scrolls past the window"


# ---------------------------------------------------------------------------
# Value area behaviour (D3)
# ---------------------------------------------------------------------------


def test_value_area_brackets_the_poc():
    vp = RollingVolumeProfile(window_bars=100, min_bars=5)
    _feed(vp, _wide(2) + [(100.1, 99.9, 1000.0)] * 18)
    result = vp.update(high=100.0, low=100.0, volume=1.0)

    assert result is not None
    assert result.val <= result.poc <= result.vah


@pytest.mark.parametrize("narrow_pct,wide_pct", [
    (0.50, 0.70),
    (0.70, 0.90),
    (0.30, 0.95),
])
def test_higher_value_area_pct_never_narrows_the_band(narrow_pct, wide_pct):
    bars = _wide(10, volume=100.0)
    trigger: _Bar = (110.0, 90.0, 100.0)

    narrow = RollingVolumeProfile(window_bars=100, min_bars=5, value_area_pct=narrow_pct)
    wide = RollingVolumeProfile(window_bars=100, min_bars=5, value_area_pct=wide_pct)
    _feed(narrow, bars)
    _feed(wide, bars)
    narrow_result = narrow.update(high=trigger[0], low=trigger[1], volume=trigger[2])
    wide_result = wide.update(high=trigger[0], low=trigger[1], volume=trigger[2])

    assert narrow_result is not None and wide_result is not None
    assert (wide_result.vah - wide_result.val) >= (narrow_result.vah - narrow_result.val)


# ---------------------------------------------------------------------------
# Node classification (D4)
# ---------------------------------------------------------------------------


def _gap_bars() -> list[_Bar]:
    """Two occupied blocks with a genuinely empty [100, 102] gap.

    Window 90..110, bin width 0.4. Bins 0..24 and 30..49 hold 400 each; bins
    25..29 hold exactly 0. The POC bin holds 400, so the thin threshold
    (0.30 x 400 = 120) selects precisely the empty gap bins and nothing else.
    """
    return [(100.0, 90.0, 1000.0)] * 10 + [(110.0, 102.0, 1000.0)] * 8


def test_empty_gap_is_reported_as_a_low_volume_node():
    vp = RollingVolumeProfile(window_bars=100, min_bars=5)
    _feed(vp, _gap_bars())
    result = vp.update(high=100.0, low=100.0, volume=1.0)

    assert result is not None
    assert result.lvn_above is not None
    assert 100.0 < result.lvn_above < 102.0, (
        f"LVN must land inside the empty gap, got {result.lvn_above}"
    )
    assert result.lvn_below is None, "no thin bin exists below the POC in this fixture"
    assert result.hvn_above is None and result.hvn_below is None


def _spiky_bimodal_bars() -> list[_Bar]:
    """A realistically spiky profile: two heavy clusters over a near-empty background.

    Window 90..110, bin width 0.4. Bins hold 0.4 each except bin12=2000.4,
    bin13=bin14=4000.4, bin35=bin36=3200.4, bin37=1600.4 — so mean 360.4 and
    std ~1025.3. This is the shape that killed the symmetric z-score LVN arm:
    ``mean - 1.0*std`` is **-664.9**, and bin volume cannot go below zero, so no
    bin could ever qualify as thin.
    """
    return (
        [(96.0, 95.0, 1000.0)] * 10
        + [(105.0, 104.0, 1000.0)] * 8
        + _wide(2, volume=10.0)
    )


def test_lvn_fires_on_a_spiky_profile():
    """Regression, Snag #65: the thin arm must stay alive when std > mean.

    A threshold of ``mean - z*std`` goes negative on any right-skewed, non-negative
    distribution, silently disabling LVN on exactly the profiles it should describe.
    The thin arm is measured relative to the POC instead, which has no such failure.
    """
    vp = RollingVolumeProfile(window_bars=100, min_bars=5)
    _feed(vp, _spiky_bimodal_bars())
    result = vp.update(high=100.0, low=100.0, volume=1.0)

    assert result is not None
    assert result.lvn_above is not None, "thin arm dead above the POC on a spiky profile"
    assert result.lvn_below is not None, "thin arm dead below the POC on a spiky profile"
    assert result.lvn_below < result.poc < result.lvn_above
    # The thick arm was never affected and must keep working.
    assert result.hvn_above is not None
    assert result.hvn_below is not None


def _two_peak_bars() -> list[_Bar]:
    """The gap fixture plus volume peaks at [98,99] and [104,105]."""
    return _gap_bars() + [(99.0, 98.0, 500.0)] * 5 + [(105.0, 104.0, 500.0)] * 5


def test_nodes_are_side_correct_relative_to_poc():
    """Every non-None node sits on the side of the POC its name claims."""
    vp = RollingVolumeProfile(window_bars=100, min_bars=5)
    _feed(vp, _two_peak_bars())
    result = vp.update(high=100.0, low=100.0, volume=1.0)

    assert result is not None
    # Non-vacuity: this fixture must produce all FOUR nodes, so no arm can pass by
    # being silently None (which is how Snag #65 hid).
    assert result.hvn_above is not None
    assert result.hvn_below is not None
    assert result.lvn_above is not None
    assert result.lvn_below is not None

    assert result.hvn_above > result.poc
    assert result.hvn_below < result.poc
    assert result.lvn_above > result.poc
    assert result.lvn_below < result.poc


def test_hvn_z_threshold_is_honoured():
    """A high z threshold admits fewer thick bins than a low one."""
    bars = _two_peak_bars()
    strict = RollingVolumeProfile(window_bars=100, min_bars=5, hvn_z=3.0)
    loose = RollingVolumeProfile(window_bars=100, min_bars=5, hvn_z=0.5)
    _feed(strict, bars)
    _feed(loose, bars)
    strict_result = strict.update(high=100.0, low=100.0, volume=1.0)
    loose_result = loose.update(high=100.0, low=100.0, volume=1.0)

    assert strict_result is not None and loose_result is not None
    assert strict_result.hvn_above is None, "hvn_z=3.0 must be too strict for this profile"
    assert loose_result.hvn_above is not None


def test_lvn_poc_fraction_threshold_is_honoured():
    """The two arms tighten in OPPOSITE directions — lowering the fraction is stricter.

    The two-peak fixture has three tiers over a 1400-volume POC: a 900 shoulder, a
    400 plateau, and the empty gap. A fraction of 0.1 (threshold 140) admits only
    the gap; 0.5 (threshold 700) also admits the plateau, so the nearest thin bin
    moves CLOSER to the POC. Guards against anyone "widening" the thin arm by
    raising it as if it were a z-score.
    """
    bars = _two_peak_bars()
    strict = RollingVolumeProfile(window_bars=100, min_bars=5, lvn_poc_fraction=0.1)
    loose = RollingVolumeProfile(window_bars=100, min_bars=5, lvn_poc_fraction=0.5)
    _feed(strict, bars)
    _feed(loose, bars)
    strict_result = strict.update(high=100.0, low=100.0, volume=1.0)
    loose_result = loose.update(high=100.0, low=100.0, volume=1.0)

    assert strict_result is not None and loose_result is not None
    # Strict: only the empty gap qualifies, so nothing thin exists below the POC.
    assert strict_result.lvn_below is None
    assert strict_result.lvn_above is not None
    # Loose: the plateau qualifies too, so a thin bin now exists on both sides and
    # the nearest one above sits closer to the POC.
    assert loose_result.lvn_below is not None
    assert loose_result.lvn_above < strict_result.lvn_above


# ---------------------------------------------------------------------------
# Determinism (parity depends on it)
# ---------------------------------------------------------------------------


def test_identical_streams_produce_identical_levels():
    """Tie-breaks are deterministic — two runs on one stream must agree exactly."""
    bars = _two_peak_bars()
    first = RollingVolumeProfile(window_bars=100, min_bars=5)
    second = RollingVolumeProfile(window_bars=100, min_bars=5)
    _feed(first, bars)
    _feed(second, bars)

    assert first.update(high=100.0, low=100.0, volume=1.0) == second.update(
        high=100.0, low=100.0, volume=1.0
    )
