"""Fee-floor roster-admission guard (Net-Edge Reset, story C1 — 2026-07-31).

Why this exists
----------------
A strategy's protective stop must be wide enough that the honest round-trip
cost (``edge_vs_cost_round_trip_bps``) stays a small, bounded fraction of the
risk unit R. On a fee-doomed timeframe (a 1-minute clock, ~12 bps honest round
trip) that arithmetic cannot be satisfied — it is structural, not a tuning
problem (see the C1 brief's "Why"). This module is the pure guard: derive the
live roster from the real config dicts, compute each roster strategy's stop
floor via the SAME arithmetic the live stop engine uses, and report which
roster strategies fall under the required multiple.

Delegates, never re-implements
-------------------------------
``stop_floor_bps`` calls ``exits.stop_engine.min_stop_distance`` — the floor's
one owner. A second copy of that ``max(min_atr_pct, min_stop_cost_mult *
round_trip_bps)`` arithmetic here would be exactly the drift this epic exists
to kill.

No I/O: importable by ``tests/unit/test_hl_fee_floor_guard.py`` and by any
future startup assertion. The guard is a *test* today by design (a startup
crash on a config typo is a worse failure mode than a red suite pre-merge —
see the C1 brief's "Notes / preconditions"); ``fee_floor_violations`` is
already the pure function a runtime check would call if one is ever wanted.
"""

from __future__ import annotations

from typing import Any

from exits.stop_engine import min_stop_distance
from strategy import registry

_BPS = 10_000.0
# Fallback if a caller's risk_config omits the key — mirrors stop_engine's own
# reuse of this knob name so the stop floor and the entry gate never read two
# different cost numbers.
_DEFAULT_ROUND_TRIP_BPS = 12.0


class FeeFloorNotConfiguredError(ValueError):
    """``fee_floor_stop_mult`` is missing from the risk config handed to the guard.

    Fail CLOSED. This knob used to default to 0.0, which set ``required_bps`` to
    zero and made every roster strategy trivially compliant — a guard reporting
    "no violations" for a config it cannot actually evaluate is worse than no
    guard, because that green is indistinguishable from a real pass. Raising
    keeps the only two outcomes "evaluated and clean" or "loud" (C-review,
    2026-08-01).
    """


def roster_setup_ids(
    strategy_config: dict[str, Any], risk_config: dict[str, Any]
) -> list[str]:
    """The live roster: ``strategies_enabled`` UNION every ``allocator_regime_rules`` id.

    De-duplicated, sorted. Pure set algebra over the config dicts — no registry
    read — so this is safe to call at pytest COLLECTION time to parametrize a
    test. A strategy added to either config surface is covered by the fee-floor
    guard automatically, with zero test edits.
    """
    setup_ids: set[str] = set(strategy_config.get("strategies_enabled") or [])
    regime_rules = risk_config.get("allocator_regime_rules") or {}
    for setups in regime_rules.values():
        setup_ids.update(setups)
    return sorted(setup_ids)


def stop_floor_bps(bar_interval: str, risk_config: dict[str, Any]) -> float:
    """The protective-stop floor for ``bar_interval``, in bps of entry price.

    Delegates to ``exits.stop_engine.min_stop_distance`` with a unit entry
    price (1.0) — the returned absolute distance scales linearly with entry,
    so ``distance * 1e4`` at entry=1.0 is exactly the bps floor. Stamping
    ``bar_interval`` onto the config lets ``min_stop_distance`` resolve the
    same ``stop_params_by_interval`` overlay the live stop engine uses.
    """
    cfg = {**risk_config, "bar_interval": bar_interval}
    return min_stop_distance(1.0, cfg) * _BPS


def fee_floor_violations(
    strategy_config: dict[str, Any], risk_config: dict[str, Any]
) -> list[tuple[str, str, float, float]]:
    """Roster strategies whose stop floor cannot clear the fee-floor multiple.

    Returns ``(setup_id, bar_interval, floor_bps, required_bps)`` for each
    roster strategy under the bar. ``bar_interval`` is read from the
    registered ``StrategyMeta`` (``strategy.registry.get_meta``) — a derived
    fact, never a second declaration.
    """
    if "fee_floor_stop_mult" not in risk_config:
        raise FeeFloorNotConfiguredError(
            "risk_config has no 'fee_floor_stop_mult' — the fee-floor guard cannot "
            "evaluate this roster. Add the knob (see hl_default_risk_config.py) "
            "rather than calling the guard with a config it cannot judge."
        )
    fee_floor_stop_mult = float(risk_config["fee_floor_stop_mult"])
    round_trip_bps = float(
        risk_config.get("edge_vs_cost_round_trip_bps", _DEFAULT_ROUND_TRIP_BPS)
    )
    required_bps = fee_floor_stop_mult * round_trip_bps

    violations: list[tuple[str, str, float, float]] = []
    for setup_id in roster_setup_ids(strategy_config, risk_config):
        bar_interval = registry.get_meta(setup_id).bar_interval
        floor_bps = stop_floor_bps(bar_interval, risk_config)
        if floor_bps < required_bps:
            violations.append((setup_id, bar_interval, floor_bps, required_bps))
    return violations
