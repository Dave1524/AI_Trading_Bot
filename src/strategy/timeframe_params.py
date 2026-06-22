"""Timeframe-aware strategy parameter resolution (Timeframe Config Mapper).

M1 strategy thresholds are practitioner heuristics calibrated for 1m bars; they
do not transfer to higher timeframes (a 1.8× relative-volume multiplier or a
15 bps retest band means something different at 1d). A strategy resolves its
config through this overlay at construction so each bar interval can carry its
own thresholds, while the live 1m path stays a pure no-op fallback.

Overlay shape (nested interval → setup): mirrors the stop engine's interval
key (``bar_interval``), so neither side invents a second interval source.

    config["timeframe_params"] = {"1d": {"hl_abrupte_ontsnapping": {...}}, ...}

Pure, no I/O. Fail-open: a 1m/absent interval or any missing/malformed overlay
returns the base config object unchanged (identity), so callers can rely on
``is`` to detect the no-op.
"""

from __future__ import annotations

from typing import Any

_LIVE_BAR_INTERVAL = "1m"


def resolve_timeframe_params(config: dict[str, Any], setup_id: str) -> dict[str, Any]:
    """Overlay the interval+setup params onto ``config`` for ``setup_id``.

    Returns the input config unchanged when the interval is 1m/absent or no
    matching override exists; otherwise a shallow merge of the override over the
    base config (the base is never mutated).
    """
    interval = config.get("bar_interval")
    if not interval or str(interval) == _LIVE_BAR_INTERVAL:
        return config
    overlay = config.get("timeframe_params")
    if not isinstance(overlay, dict):
        return config
    by_interval = overlay.get(str(interval))
    if not isinstance(by_interval, dict):
        return config
    override = by_interval.get(setup_id)
    if not isinstance(override, dict):
        return config
    return {**config, **override}
