"""Feature registry: canonical list of all feature snapshot keys.

Downstream consumers use FEATURE_NAMES to validate snapshot completeness.
The list must stay in sync with the snapshot dict produced by OnlineFeatureEngine.get_snapshot().
"""

from __future__ import annotations

FEATURE_NAMES: list[str] = [
    # 1-minute TA indicators
    "atr_1m",
    "ema9_1m",
    "ema20_1m",
    "ema21_1m",
    "vwap_1m",
    "adx_1m",
    "bb_upper_1m",
    "bb_mid_1m",
    "bb_lower_1m",
    # 5-minute TA indicators
    "atr_5m",
    "ema9_5m",
    "ema20_5m",
    "ema21_5m",
    # 15-minute TA indicators
    "atr_15m",
    "ema9_15m",
    "ema20_15m",
    "ema21_15m",
    "adx_15m",  # HTF regime ADX (HL-PR-06): the regime gate reads this, not adx_1m

    # Microstructure
    "spread_bps",
    "l2_imbalance",
    "ofi",
    "depth_bid_50bps",
    "depth_ask_50bps",
    # Macro (from activeAssetCtx / OI events)
    "funding_rate",
    "open_interest",
    "mark_px",
    "oracle_px",
    # Funding-history feed (B2 carry sleeve)
    "predicted_funding_rate",
    "cumulative_funding",
    "funding_interval_count",
    # Metadata
    "symbol",
    "updated_ts_ms",
    # Volume
    "volume_1m",
    "rel_volume_1m",
    # Structural range (DoopieCash 5 levels)
    "range_high",
    "range_low",
    "range_mid",
    "range_key_upper",
    "range_key_lower",
    "range_pct",
    "range_span_bps",
    # Volume profile (market-profile structural levels)
    "vp_poc",
    "vp_vah",
    "vp_val",
    "vp_lvn_above",
    "vp_lvn_below",
    "vp_hvn_above",
    "vp_hvn_below",
]
