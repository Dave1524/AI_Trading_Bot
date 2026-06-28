"""Price-derivable feature vectorizer for the meta-labeler (RESEARCH-001 §3 S3, §6).

Research-only (§9). Maps a ``LabeledRow``'s entry-time serve snapshot to a fixed, ordered,
**price-derivable** feature vector for the secondary (meta-labeling) model. Two hard rules from
the spec drive the feature set:

  - **Price-derivable only (§6):** the GARCH robustness ensemble synthesizes *price paths*, not
    L2/trade microstructure, so the meta-labeler may only use features computable from OHLCV.
    Microstructure (``l2_imbalance`` / ``ofi`` / ``spread_bps`` / ``depth_*``) and macro
    (``funding_rate`` / ``open_interest``) are deliberately EXCLUDED.
  - **Stationary / scale-free:** raw price levels (``ema20_1m`` ≈ 60_000) are non-stationary and
    unlearnable across time, so every feature is a ratio — distance-in-ATR, Bollinger %B, ATR%,
    relative volume, range position. The directional ``trend_*`` features are oriented by the
    signal ``side`` so a positive value always means "price action in the trade's favour".

Any missing/None input or a ~zero denominator yields a neutral ``0.0`` — the matrix is always
finite. Pure stdlib (``math``); the model (``meta_labeler``) is the only numpy consumer.
"""

from __future__ import annotations

import math

from research.label_row import LabeledRow

# Ordered feature names — the column contract the meta-labeler trains on. Price-derivable only.
META_FEATURE_NAMES: tuple[str, ...] = (
    "trend_close_ema9_atr",   # side-oriented (close - ema9) / atr
    "trend_close_ema20_atr",  # side-oriented (close - ema20) / atr
    "trend_ema9_ema20_atr",   # side-oriented (ema9 - ema20) / atr
    "trend_close_vwap_atr",   # side-oriented (close - vwap) / atr
    "adx",                    # trend strength (0-100, stationary)
    "bb_pctb",                # Bollinger %B = (close - lower) / (upper - lower)
    "bb_width_atr",           # (upper - lower) / atr — band width in ATR units
    "atr_pct",                # atr / close — volatility regime
    "rel_volume",             # volume / rolling SMA — relative participation
    "range_pct",              # position within the rolling range (0-1)
    "range_span_bps",         # range width in bps
)

_EPS = 1e-12


def vectorize_row(row: LabeledRow) -> list[float]:
    """Map one labeled row's serve snapshot to the ordered price-derivable feature vector."""
    f = row.features
    sign = 1.0 if row.side == "LONG" else -1.0
    entry = _num(row.entry_px)
    atr = _num(f.get("atr_1m"))
    ema9 = _num(f.get("ema9_1m"))
    ema20 = _num(f.get("ema20_1m"))
    return [
        _oriented(sign, entry, ema9, atr),
        _oriented(sign, entry, ema20, atr),
        _oriented(sign, ema9, ema20, atr),
        _oriented(sign, entry, _num(f.get("vwap_1m")), atr),
        _num(f.get("adx_1m")) or 0.0,
        _pctb(entry, _num(f.get("bb_lower_1m")), _num(f.get("bb_upper_1m"))),
        _ratio(_bb_width(f), atr),
        _ratio(atr, entry),
        _num(f.get("rel_volume_1m")) or 0.0,
        _num(f.get("range_pct")) or 0.0,
        _num(f.get("range_span_bps")) or 0.0,
    ]


def _num(x: object) -> float | None:
    """Coerce to a finite float, else None (None/bool/NaN/inf/non-numeric → None)."""
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    v = float(x)
    return v if math.isfinite(v) else None


def _oriented(sign: float, a: float | None, b: float | None, atr: float | None) -> float:
    """``sign × (a - b) / atr`` — a side-oriented, ATR-normalized distance; 0.0 if any input bad."""
    if a is None or b is None or atr is None or abs(atr) < _EPS:
        return 0.0
    return sign * (a - b) / atr


def _ratio(num: float | None, den: float | None) -> float:
    if num is None or den is None or abs(den) < _EPS:
        return 0.0
    return num / den


def _pctb(close: float | None, lower: float | None, upper: float | None) -> float:
    if close is None or lower is None or upper is None:
        return 0.0
    width = upper - lower
    if abs(width) < _EPS:
        return 0.0
    return (close - lower) / width


def _bb_width(f: dict) -> float | None:
    upper = _num(f.get("bb_upper_1m"))
    lower = _num(f.get("bb_lower_1m"))
    if upper is None or lower is None:
        return None
    return upper - lower
