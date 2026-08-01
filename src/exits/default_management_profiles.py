"""DEFAULT_MANAGEMENT_PROFILES — the canonical per-setup_id DoopieCash mapping.

Single source of truth for which stop style + TP-split each strategy runs
(North Star M0.5), shared by ``run_hl.py`` (live) and
``backtest.pipeline_backtester`` (research). Centralised so the backtest
harness cannot silently drift from live's exit behaviour — a strategy's
``--exit-style ratchet``/``frozen`` A/B is meaningless if the harness never
attaches the same tp_split ladder live actually trades (fix-hl-backtest-
ratchet-exit-style-parity).

DoopieCash mapping: mean-reversion + breakout + range-reversion + v-reversal
bank fast (40/40/20 — counter-trend/retrace-prone); trend continuation,
onderbreking, EWMAC, and funding carry ride a bigger runner (30/30/40). All
use the M0.3 manual ratchet (stop -> entry after TP1, -> TP(k-1) after TPk).
Remove an entry to revert that strategy to the legacy single-TP + trail engine.

ARCHIVED — 1m book retired 2026-07-31 (C1, Net-Edge Reset): the
``hl_trend_continuation`` and ``hl_mean_reversion`` rows below are for a
strategy no longer on the live roster (see the ARCHIVED banner above
``strategies_enabled`` in ``strategy/hl_default_strategy_config.py`` for the
retirement reason — a 1-minute clock's honest round-trip cost is ~0.6R of the
risk unit, structural not tunable). The entries stay in this dict on purpose:
the backtest harness still replays historical 1m runs against them.
"""

from __future__ import annotations

from typing import Any

DEFAULT_MANAGEMENT_PROFILES: dict[str, dict[str, Any]] = {
    "hl_trend_continuation": {"stop_style": "ratchet", "tp_split": "30_30_40"},
    "hl_mean_reversion": {"stop_style": "ratchet", "tp_split": "40_40_20"},
    "hl_range_reversion": {"stop_style": "ratchet", "tp_split": "40_40_20"},
    "hl_breakout": {"stop_style": "ratchet", "tp_split": "40_40_20"},
    "hl_v_reversal": {"stop_style": "ratchet", "tp_split": "40_40_20"},
    "hl_abrupte_ontsnapping": {"stop_style": "ratchet", "tp_split": "40_40_20"},
    "hl_onderbreking": {"stop_style": "ratchet", "tp_split": "30_30_40"},
    "hl_ewmac": {"stop_style": "ratchet", "tp_split": "30_30_40"},
    "hl_funding_carry": {"stop_style": "ratchet", "tp_split": "30_30_40"},
}
