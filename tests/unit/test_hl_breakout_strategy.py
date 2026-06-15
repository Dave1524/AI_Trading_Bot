"""Unit tests for HL breakout strategy (ATR compression + range break).

Covers all gates in on_bar() order:
  1. Volatility lockout (always-first, blocks accumulation too)
  2. Warmup guard (window not yet full)
  3. ATR compression gate (Option B threshold: 0.90)
  4. Spread cap gate
  5. L2 imbalance direction gate
  6. Signal shape / field values
"""

from __future__ import annotations

import pytest

from domain.types import Side
from strategy.breakout import BreakoutStrategy

# ---------------------------------------------------------------------------
# Test config / factory helpers
# ---------------------------------------------------------------------------

_BASE_CONFIG = {
    "compression_ratio": 0.90,
    "atr_window": 20,
    "spread_cap_bps": 15.0,
    "imbalance_threshold": 0.05,
    "confidence": 0.65,
    "default_size": 1.0,
    "spread_bps_lockout": 20.0,
    "vol_lockout_atr_bps": 100.0,
}


def _strategy(overrides: dict | None = None) -> BreakoutStrategy:
    config = {**_BASE_CONFIG, **(overrides or {})}
    return BreakoutStrategy(config)


def _features(
    *,
    atr_5m: float = 100.0,
    spread_bps: float = 5.0,
    l2_imbalance: float = 0.10,
    symbol: str = "BTC",
) -> dict:
    """Minimal feature snapshot with no lockout triggers and sane defaults."""
    return {
        "atr_5m": atr_5m,
        "spread_bps": spread_bps,
        "l2_imbalance": l2_imbalance,
        # atr_1m and oracle_px both None → vol-lockout ATR branch is skipped safely
        "atr_1m": None,
        "oracle_px": None,
        "symbol": symbol,
        "updated_ts_ms": 1_000_000,
    }


def _prime(s: BreakoutStrategy, n: int, *, atr_5m: float = 100.0) -> None:
    """Feed n bars into strategy without asserting output."""
    for _ in range(n):
        s.on_bar(_features(atr_5m=atr_5m))


# ---------------------------------------------------------------------------
# 1. Volatility lockout (must fire before history accumulation)
# ---------------------------------------------------------------------------

def test_volatility_lockout_blocks_first():
    s = _strategy()
    result = s.on_bar(_features(spread_bps=25.0, atr_5m=100.0))
    assert result is None


def test_volatility_lockout_does_not_accumulate_history():
    s = _strategy()
    s.on_bar(_features(spread_bps=25.0, atr_5m=100.0))
    assert len(s._atr_history) == 0


# ---------------------------------------------------------------------------
# 2. Warmup guard (window not yet full)
# ---------------------------------------------------------------------------

def test_warmup_guard_returns_none_until_window_full():
    s = _strategy()
    results = [s.on_bar(_features(atr_5m=100.0)) for _ in range(19)]
    assert all(r is None for r in results)


def test_warmup_guard_allows_signal_after_full_window():
    s = _strategy()
    _prime(s, 19, atr_5m=100.0)
    # 20th bar: atr_5m=65 → ratio 65/98.25 ≈ 0.662 < 0.90 → compression passes
    signal = s.on_bar(_features(atr_5m=65.0, spread_bps=5.0, l2_imbalance=0.1))
    assert signal is not None


# ---------------------------------------------------------------------------
# 3. ATR compression gate (Option B: threshold 0.90)
# ---------------------------------------------------------------------------

def test_compression_gate_blocks_uncompressed():
    s = _strategy()
    _prime(s, 19, atr_5m=100.0)
    # atr_5m=105 → ratio ≈ 105/100.25 = 1.047 >= 0.90 → blocked
    result = s.on_bar(_features(atr_5m=105.0, l2_imbalance=0.1))
    assert result is None


def test_compression_gate_passes_squeezed():
    s = _strategy()
    _prime(s, 19, atr_5m=100.0)
    # atr_5m=65 → ratio ≈ 65/98.25 = 0.662 < 0.90 → passes
    result = s.on_bar(_features(atr_5m=65.0, spread_bps=5.0, l2_imbalance=0.1))
    assert result is not None


def test_compression_gate_boundary_just_below_ratio():
    s = _strategy()
    _prime(s, 19, atr_5m=100.0)
    # atr_5m that produces ratio just below 0.90: 0.89 × 98.25 ≈ 87.44
    # (mean after append: (100*19 + 87.44) / 20 = 98.122; ratio = 87.44/98.122 ≈ 0.8911 < 0.90)
    result = s.on_bar(_features(atr_5m=87.0, spread_bps=5.0, l2_imbalance=0.1))
    assert result is not None


def test_compression_gate_blocks_at_ratio_threshold():
    s = _strategy()
    _prime(s, 19, atr_5m=100.0)
    # atr_5m=95 → mean after append ≈ 99.75; ratio = 95/99.75 ≈ 0.952 >= 0.90 → blocked
    result = s.on_bar(_features(atr_5m=95.0, l2_imbalance=0.1))
    assert result is None


# ---------------------------------------------------------------------------
# 4. Spread cap gate
# ---------------------------------------------------------------------------

def test_spread_cap_blocks():
    s = _strategy()
    _prime(s, 19, atr_5m=100.0)
    # compression passes, spread_bps=16.0 >= 15.0 → blocked
    result = s.on_bar(_features(atr_5m=65.0, spread_bps=16.0, l2_imbalance=0.1))
    assert result is None


def test_spread_cap_passes_at_boundary():
    s = _strategy()
    _prime(s, 19, atr_5m=100.0)
    # spread_bps=14.9 < 15.0 → passes
    result = s.on_bar(_features(atr_5m=65.0, spread_bps=14.9, l2_imbalance=0.1))
    assert result is not None


# ---------------------------------------------------------------------------
# 5. L2 imbalance direction gate
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("imbalance,expected_side", [
    (0.03, None),         # neutral (< 0.05 threshold) — no signal
    (0.06, Side.LONG),    # positive → LONG
    (-0.06, Side.SHORT),  # negative → SHORT
])
def test_imbalance_gate(imbalance, expected_side):
    s = _strategy()
    _prime(s, 19, atr_5m=100.0)
    result = s.on_bar(_features(atr_5m=65.0, spread_bps=5.0, l2_imbalance=imbalance))
    if expected_side is None:
        assert result is None
    else:
        assert result is not None
        assert result.side == expected_side


# ---------------------------------------------------------------------------
# 6. Signal shape
# ---------------------------------------------------------------------------

def test_signal_shape():
    s = _strategy()
    _prime(s, 19, atr_5m=100.0)
    signal = s.on_bar(_features(atr_5m=65.0, spread_bps=5.0, l2_imbalance=0.10))

    assert signal is not None
    assert signal.setup_id == "hl_breakout"
    assert signal.side == Side.LONG
    assert signal.confidence == 0.65
    assert signal.symbol == "BTC"
    assert signal.entry_conditions is not None
    assert len(signal.entry_conditions) == 3
    assert all(c.met for c in signal.entry_conditions)
    condition_names = {c.name for c in signal.entry_conditions}
    assert condition_names == {"compression", "spread_bps", "l2_imbalance"}


def test_signal_short_shape():
    s = _strategy()
    _prime(s, 19, atr_5m=100.0)
    signal = s.on_bar(_features(atr_5m=65.0, spread_bps=5.0, l2_imbalance=-0.10))

    assert signal is not None
    assert signal.side == Side.SHORT
    assert signal.setup_id == "hl_breakout"
