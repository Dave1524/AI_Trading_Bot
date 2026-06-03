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
}
