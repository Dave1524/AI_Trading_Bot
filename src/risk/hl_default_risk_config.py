"""Default HL risk-config dict shared by run_hl.py, the reset-halt script,
and the dashboard /api/hl/reset-halt route.

Centralised here to avoid drift between the long-running executor and the
operator reset paths — both must agree on cooldowns and trip thresholds.
"""

from __future__ import annotations

from typing import Any

DEFAULT_HL_RISK_CONFIG: dict[str, Any] = {
    "daily_loss_cap_pct": 0.03,
    "session_drawdown_pause_pct": 0.02,
    "max_position_pct": 0.05,
    "max_total_exposure_pct": 0.20,
    "position_size_anomaly_multiplier": 3.0,
    "position_size_anomaly_window": 50,
    "cooldown_sec": 300,
    "max_consecutive_rejects": 5,
    "max_slippage_breaches_in_window": 3,
    "slippage_window": 10,
    "max_ws_disconnects_in_window": 3,
    "ws_disconnect_window_sec": 60,
    "risk_pct": 0.01,
    "k_atr": 2.0,
    # SPEC-009 S6 perps guards (Story 05)
    "liq_buffer_mult": 2.5,            # stop must be <= 1/2.5 of the liquidation distance
    "funding_r_threshold": 0.20,       # ADVISORY: flag when funding > 20% of initial R
    "maintenance_margin_rate": 0.005,  # [VERIFY] per-asset HL maintenance-margin tier (Tier-1 ~0.5%)
    # SPEC-009 S10/S13 portfolio + sector heat (Story 07). Symbol -> sector label;
    # unmapped symbols fall into PortfolioHeatEngine.DEFAULT_SECTOR ("other").
    # Portfolio/sector R caps (max_portfolio_heat_R / max_sector_heat_R) live in
    # GlobalConfig.risk; the heat gates COMPUTE+CARRY this wave (enforcement is Story 06).
    "sector_assignments": {"BTC": "large_cap", "ETH": "large_cap"},
    # SPEC-009 S8/S9 executor lifecycle + failure-safe (Story 06).
    "stop_verify_timeout_sec": 5.0,   # seconds after fill to confirm the stop is live
    "breakeven_at_r": 1.0,            # move stop to breakeven when MFE reaches this R
    "max_consecutive_stop_hits": 5,   # anomalous stop-hit kill-switch threshold
    "stop_hit_window_sec": 300,       # sliding window for the stop-hit counter
    # Anti-churn whipsaw guards (mean-reversion churn fix). Same-side re-fires are
    # ALWAYS suppressed (no knob). min_hold_sec blocks an opposite-side reversal
    # while a position is younger than the window. entry_cooldown_sec (0 = off)
    # blocks any re-entry for a symbol after its last exit. Neither gates protective
    # stop/target/flatten exits.
    "min_hold_sec": 30,
    "entry_cooldown_sec": 0,
}
