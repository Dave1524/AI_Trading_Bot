"""Default HL regime-classifier config dict.

Extracted verbatim from ``scripts/run_hl.py::_DEFAULT_REGIME_CONFIG`` (HL PR-25
slice 3, P5).  While it lived in a script the backtest harness could not read it,
so ``RegimeClassifier`` fell back to its own ``adx_1m``/``atr_1m`` defaults and
research classified regime on the 1m clock while live read the 15m one — the exact
two-clock split HL-PR-06/07 fixed for live.  Regime selects k_atr (trend 2.5 vs
range 1.5), so that skew moved every backtested stop, size, and R multiple.

Sibling of ``risk/hl_default_risk_config.py`` and ``strategy/hl_default_strategy_config.py``;
composed into one resolved dict by ``config/hl_runtime_defaults.py``.
"""

from __future__ import annotations

from typing import Any

DEFAULT_HL_REGIME_CONFIG: dict[str, Any] = {
    # HL-PR-06: read the 15m ADX, not the 1m. Regime is a higher-timeframe structural
    # concept; a 14-period ADX on 1m bars runs hot inside an HTF range and pinned the
    # classifier TRENDING → mean-reversion allocator-vetoed → zero trades for days.
    "regime_adx_key": "adx_15m",
    # HL-PR-07: the ATR-percentile VOLATILE axis follows ADX onto the 15m clock. A
    # 100-entry deque of 1m ATR is a ~100-minute window, so one spiky 1m candle ranks
    # at the top and flickers VOLATILE <-> TRENDING every cycle (zero-trades deadlock).
    # 100 x 15m = 25 h — a slow window that ignores single-candle wicks. The absolute
    # vol_lockout axis (atr_1m) stays on the 1m clock; that is acute risk, not regime.
    "regime_atr_key": "atr_15m",
    "regime_volatile_exit_bars": 3,
    "adx_trend_min": 25.0,
    "adx_range_max": 20.0,
    "spread_bps_lockout": 20.0,
    "vol_lockout_atr_bps": 100.0,
    "vol_atr_percentile": 80.0,
    # vol_rel_spike_mult: the relative atr_percentile VOLATILE trigger ALSO requires
    # the current ATR to be >= this multiple of the window median. Pure rank flips a
    # clean ADX-65+ trend to VOLATILE because its ATR is routinely top-20% of its own
    # history (smoothed ATR ranges only ~2x its median in a trend); 1.8x sits at that
    # distribution's ~p95, so clean-trend wiggle stays TRENDING and only a genuine
    # spike trips the veto. The absolute vol_lockout_atr_bps gate is unaffected.
    "vol_rel_spike_mult": 1.8,
    "regime_atr_window": 100,
    "regime_atr_min_samples": 20,
    # WI-4 regime ADX source. "hl" (default) = HL-derived value under regime_adx_key
    # (adx_15m on the gated path; current behavior). "binance" sources a clean,
    # immediately-warm 15m ADX from the Binance USD-M perp via the shared StreamingADX,
    # injected into regime_adx_key, with fail-safe fallback on any Binance error. Regime
    # LABEL only — signals/execution + the VOLATILE (atr_1m) axis stay on HL data.
    "regime_source": "hl",
    "regime_binance_interval": "15m",
}
