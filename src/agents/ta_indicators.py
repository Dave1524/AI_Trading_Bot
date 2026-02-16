"""SPEC-002: Technical Analyst — lightweight indicators (RSI, EMA, volume).

Uses TA-Lib when available; fallback to pure pandas/numpy for CI or when TA-Lib not installed.
Latency: compute only configured indicators; fallback set drops volume → EMA → keep RSI.
"""

from __future__ import annotations

import logging
from typing import Any

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

try:
    import talib
    _TALIB_AVAILABLE = True
except ImportError:
    _TALIB_AVAILABLE = False
    talib = None


def compute_rsi(prices: pd.Series, period: int) -> float:
    """Compute RSI for the last value. Returns 50.0 if insufficient data or error."""
    if prices is None or len(prices) < period + 1:
        return 50.0
    arr = np.asarray(prices, dtype=np.float64)
    if _TALIB_AVAILABLE and talib is not None:
        rsi_arr = talib.RSI(arr, timeperiod=period)
        out = float(rsi_arr[-1]) if not np.isnan(rsi_arr[-1]) else 50.0
        return max(0.0, min(100.0, out))
    # Fallback: RSI = 100 - 100/(1 + RS), RS = avg_gain / avg_loss
    delta = arr[1:] - arr[:-1]
    gains = np.where(delta > 0, delta, 0.0)
    losses = np.where(delta < 0, -delta, 0.0)
    if len(gains) < period:
        return 50.0
    avg_gain = np.mean(gains[-period:])
    avg_loss = np.mean(losses[-period:])
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    rsi = 100.0 - (100.0 / (1.0 + rs))
    return max(0.0, min(100.0, float(rsi)))


def compute_ema(prices: pd.Series, period: int) -> float:
    """Compute EMA for the last value. Returns last price if insufficient data."""
    if prices is None or len(prices) < 1:
        return 0.0
    arr = np.asarray(prices, dtype=np.float64)
    if _TALIB_AVAILABLE and talib is not None:
        ema_arr = talib.EMA(arr, timeperiod=period)
        out = float(ema_arr[-1]) if len(ema_arr) and not np.isnan(ema_arr[-1]) else float(arr[-1])
        return out
    s = pd.Series(arr)
    ema = s.ewm(span=period, adjust=False).mean()
    return float(ema.iloc[-1])


def compute_volume_profile(volumes: pd.Series, lookback: int) -> dict[str, float]:
    """Compute volume profile for the lookback window. Returns avg and total."""
    if volumes is None or len(volumes) < 1:
        return {"avg_volume": 0.0, "total_volume": 0.0}
    tail = volumes.tail(lookback)
    return {
        "avg_volume": float(tail.mean()),
        "total_volume": float(tail.sum()),
    }


def compute_all_indicators(
    prices: pd.Series,
    volumes: pd.Series | None,
    config: Any,
    indicators_to_use: list[str] | None = None,
) -> dict[str, Any]:
    """Compute only requested indicators. Returns dict with keys used (rsi, ema_fast, ema_slow, volume_profile).

    If indicators_to_use is None, computes all: rsi, ema_fast, ema_slow, and volume_profile (if volumes).
    Used for latency fallback: pass fallback_indicators e.g. ['rsi'] when over budget.
    """
    out: dict[str, Any] = {}
    use = indicators_to_use if indicators_to_use is not None else ["rsi", "ema_fast", "ema_slow", "volume_profile"]
    rsi_period = getattr(config, "rsi_period", 14)
    ema_fast = getattr(config, "ema_fast_period", 9)
    ema_slow = getattr(config, "ema_slow_period", 21)
    volume_lookback = getattr(config, "volume_lookback_bars", 20)

    if "rsi" in use and prices is not None and len(prices) >= rsi_period + 1:
        out["rsi"] = compute_rsi(prices, rsi_period)
        out["_tags"] = out.get("_tags", []) + ["rsi"]

    if "ema_fast" in use and prices is not None and len(prices) >= ema_fast:
        out["ema_fast"] = compute_ema(prices, ema_fast)
        out["_tags"] = out.get("_tags", []) + ["ema"]

    if "ema_slow" in use and prices is not None and len(prices) >= ema_slow:
        out["ema_slow"] = compute_ema(prices, ema_slow)
        if "_tags" not in out or "ema" not in str(out.get("_tags")):
            out["_tags"] = out.get("_tags", []) + ["ema"]

    if "volume_profile" in use and volumes is not None and len(volumes) >= 1:
        out["volume_profile"] = compute_volume_profile(volumes, volume_lookback)
        out["_tags"] = out.get("_tags", []) + ["volume"]
    elif "volume_profile" in use:
        out["volume_profile"] = {"avg_volume": 0.0, "total_volume": 0.0}

    if "_tags" in out:
        out["_tags"] = list(dict.fromkeys(out["_tags"]))  # dedupe, preserve order
    return out
