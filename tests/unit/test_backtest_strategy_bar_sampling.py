"""Regression: OHLC-preset bar-sampling parity across every registered strategy.

The OHLC sources (yahoo/hl) stamp synthetic timestamps 60_000 ms apart — one
``Timeframe.M1`` candle per source bar regardless of ``--interval`` (yahoo_source /
hl_source). A strategy that samples ONE close per bar window buckets on
``updated_ts_ms // *_bar_interval_ms``, so that knob MUST equal the 60_000 spacing
or the strategy under-samples the stream and never warms up.

hl_ewmac shipped a 86_400_000 (1d) default → a 1440× under-sample → its 256-bar
warmup was never reached on any OHLC run, so it silently produced 0 trades. The
fix pins every per-strategy bar-window knob to 60_000 in ``default_backtest_config``;
this test pins the invariant for EVERY registered plugin (bucketing or not) so a
future sampling regression — a new plugin with an unpinned bar-window knob — fails
red instead of silently starving its warmup.
"""

from __future__ import annotations

import pytest

import strategy.plugins  # noqa: F401 — registration side effect (populate the registry)
from backtest.pipeline_backtester import default_backtest_config
from strategy import registry

_N_BARS = 400  # > ewmac's 256-bar slow_span warmup, so the fix must let it cross it
_BASE_TS = 1_577_836_800_000  # yahoo/hl synthetic base epoch (2020-01-01 UTC)
_SPACING_MS = 60_000  # the OHLC sources' synthetic bar spacing


def _snapshot(i: int) -> dict:
    """A synthetic OHLC-style snapshot: a 60_000-spaced timestamp, a gentle uptrend,
    and every feature key populated so no strategy bails on a missing feature before
    it samples the bar's close."""
    ts = _BASE_TS + i * _SPACING_MS
    px = 100.0 + i * 0.1
    return {
        "updated_ts_ms": ts,
        "mark_px": px,
        "oracle_px": px,
        "atr_1m": 0.5,
        "atr": 0.5,
        "adx_1m": 30.0,
        "adx_15m": 30.0,
        "ema9_5m": px,
        "ema21_5m": px - 0.5,
        "range_high": px + 5.0,
        "range_low": px - 5.0,
        "range_mid": px,
        "range_pct": 0.5,
        "rel_volume_1m": 1.0,
        "l2_imbalance": 0.2,
        "spread_bps": 1.0,
        "funding_rate": 0.0,
        "symbol": "BTC",
    }


def _feed(strat, n: int = _N_BARS) -> None:
    for i in range(n):
        strat.on_bar(_snapshot(i))


@pytest.mark.parametrize(
    "meta", registry.list_registered(), ids=lambda m: m.setup_id
)
def test_ohlc_preset_samples_one_close_per_synthetic_bar(meta) -> None:
    """Every registered strategy samples one close per synthetic OHLC bar."""
    strat = registry.get(meta.setup_id)(default_backtest_config("1d"))

    # Uniform invariant: a per-strategy bar-window knob must match the synthetic
    # 60_000-ms spacing, or the strategy under-samples the OHLC stream. Strategies
    # that do not bucket by time carry no knob (getattr default passes trivially).
    assert getattr(strat, "_bar_interval_ms", _SPACING_MS) == _SPACING_MS

    _feed(strat)

    # Strategies that bucket closes advance _last_bar_bucket once per sampled bar;
    # after _N_BARS synthetic bars the sampler must sit on the final bar's bucket
    # (one sample per bar — proof of no under-sampling).
    if getattr(strat, "_last_bar_bucket", None) is not None:
        final_bucket = (_BASE_TS + (_N_BARS - 1) * _SPACING_MS) // strat._bar_interval_ms
        assert strat._last_bar_bucket == final_bucket


def test_ewmac_crosses_its_warmup_under_ohlc_preset() -> None:
    """hl_ewmac — the strategy the bug starved — grows bars_seen one per bar and
    crosses its slow_span warmup, so it can finally trade on an OHLC run."""
    strat = registry.get("hl_ewmac")(default_backtest_config("1d"))
    _feed(strat)
    assert strat._bars_seen == _N_BARS  # one sample per synthetic bar
    assert strat._bars_seen >= strat._slow_span  # past warmup → able to signal


def test_unpinned_bar_window_reproduces_the_ewmac_starvation() -> None:
    """The bug's signature: with the old 1d bar-window knob, 400 minute-spaced bars
    fall in a single day-bucket, so ewmac samples ~one bar and never warms up. Guards
    against a preset that forgets to pin the knob."""
    config = {**default_backtest_config("1d"), "ewmac_bar_interval_ms": 86_400_000}
    strat = registry.get("hl_ewmac")(config)
    _feed(strat)
    assert strat._bars_seen < strat._slow_span  # starved — the pre-fix behaviour
