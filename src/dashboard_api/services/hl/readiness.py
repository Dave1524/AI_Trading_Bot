"""HL entry-readiness state machine — the one honest posture enum for the terminal.

`derive_readiness_state` collapses six already-published inputs (feed staleness,
kill switch, pause / circuit-breaker, open-position presence, regime warmth,
and the newest signal vs the allocator active-set + risk feedback) into exactly
one operator-facing state, by a fixed precedence (first match wins):

    feed_stale > halted > paused > in_position > warming_up
              > armed > blocked > suppressed > watching

Pure: no Redis, no I/O, no wall clock. The terminal orchestrator reads the keys
and passes the parsed values in; this module only decides. Keeping it pure makes
every state a table-test instead of a Redis-seeded integration test.
"""

from __future__ import annotations

from typing import Any, Literal

ReadinessState = Literal[
    "feed_stale",
    "halted",
    "paused",
    "in_position",
    "warming_up",
    "armed",
    "blocked",
    "suppressed",
    "watching",
]

# Regime is "warming up" until the classifier reports at least this confidence.
# The 15m ADX / ATR-percentile classifier needs ~30 bars (~first hour after a
# restart) to warm; below this floor — or with no regime published at all — the
# posture is warming_up, not a tradeable read. See project memory: regime goes
# dark ~1h after every restart.
WARMUP_CONFIDENCE_FLOOR = 0.5

# Fixed-confidence stub emitted by the price-action strategies (trend / range /
# breakout) until a real model confidence exists. Surfacing it as a trustworthy
# number is a lie, so we flag it instead of hiding the provenance.
STUB_CONFIDENCE = 0.65

# Newest signal age (seconds) at/under which a signal still counts as "live" for
# arming. Mirrors status.HL_STALE_SIGNAL_AGE_SEC; the caller passes the live value
# in so this module stays Redis-free.
DEFAULT_STALE_SIGNAL_AGE_SEC = 120.0

# A risk-feedback reject (hl:risk:feedback hash, TTL 300s) counts as "fresh" within
# this window. Matches the key's TTL so presence ≈ fresh.
DEFAULT_RISK_REJECT_FRESH_SEC = 300.0


def active_setups_for(alloc: Any, symbol: str) -> list[str]:
    """Explicitly-active setup ids for a symbol (sorted) per the allocator config.

    Reads the per-symbol active map (WI-3). Returns [] when the allocator has no
    per-symbol opinion for this symbol — a floor / cold-start config — which the
    derivation treats as "no opinion → don't suppress", NOT "nothing active".
    """
    per_symbol = alloc.active_by_symbol.get(symbol, {})
    return sorted(sid for sid, on in per_symbol.items() if on)


def is_stub_confidence(confidence: float | None) -> bool:
    """True when the surfaced confidence is the known fixed 0.65 stub."""
    if confidence is None:
        return False
    return abs(confidence - STUB_CONFIDENCE) < 1e-9


def derive_readiness_state(
    *,
    system_status: dict[str, Any],
    has_position: bool,
    regime: dict[str, Any] | None,
    active_setups: list[str],
    signal: dict[str, Any],
    now_ms: int,
    stale_age_sec: float = DEFAULT_STALE_SIGNAL_AGE_SEC,
    warmup_confidence_floor: float = WARMUP_CONFIDENCE_FLOOR,
    risk_reject_fresh_sec: float = DEFAULT_RISK_REJECT_FRESH_SEC,
) -> ReadinessState:
    """Return exactly one readiness state by the module precedence (first match wins)."""
    if system_status.get("hlFeedStale"):
        return "feed_stale"
    if system_status.get("killSwitchActive"):
        return "halted"
    if _is_paused(system_status):
        return "paused"
    if has_position:
        return "in_position"
    if _is_warming(regime, warmup_confidence_floor):
        return "warming_up"

    setup_id = signal.get("setupId")
    fresh = _signal_fresh(signal, stale_age_sec)
    active = _signal_setup_active(setup_id, active_setups)
    reject = _has_fresh_reject(signal, now_ms, risk_reject_fresh_sec)

    if fresh and active and _all_conditions_met(signal) and not reject:
        return "armed"
    if fresh and active and reject:
        return "blocked"
    if _is_suppressed(setup_id, active_setups):
        return "suppressed"
    return "watching"


def _is_paused(system_status: dict[str, Any]) -> bool:
    if system_status.get("paused"):
        return True
    circuit_breaker = system_status.get("circuitBreaker") or {}
    return bool(circuit_breaker.get("active"))


def _is_warming(regime: dict[str, Any] | None, floor: float) -> bool:
    if not regime:
        return True
    confidence = regime.get("confidence")
    if confidence is None:
        return True
    try:
        return float(confidence) < floor
    except (TypeError, ValueError):
        return True


def _signal_fresh(signal: dict[str, Any], stale_age_sec: float) -> bool:
    age = signal.get("signalAgeSec")
    if age is None:
        return False
    return float(age) <= stale_age_sec


def _signal_setup_active(setup_id: str | None, active_setups: list[str]) -> bool:
    """Whether the signal's setup is in the allocator's active set.

    No setup → not active. No explicit active set (floor / cold-start) → no
    opinion, treat as active so a fail-safe config never falsely suppresses.
    """
    if setup_id is None:
        return False
    if not active_setups:
        return True
    return setup_id in active_setups


def _is_suppressed(setup_id: str | None, active_setups: list[str]) -> bool:
    """A real signal whose setup is explicitly excluded from the active set.

    Requires a non-empty active set — under a floor config (empty) there is no
    opinion to suppress against, so the posture falls through to watching.
    """
    if setup_id is None:
        return False
    if not active_setups:
        return False
    return setup_id not in active_setups


def _all_conditions_met(signal: dict[str, Any]) -> bool:
    """All entry-condition leaves met. Vacuously true when none were emitted."""
    conditions = signal.get("entryConditions")
    if not conditions:
        return True
    return all(bool(leaf.get("met")) for leaf in conditions)


def _has_fresh_reject(signal: dict[str, Any], now_ms: int, fresh_sec: float) -> bool:
    """A risk-feedback reject present and within the freshness window."""
    if not signal.get("lastRejectReason"):
        return False
    ts_ms = signal.get("lastRejectTsMs")
    if ts_ms is None:
        return True
    return (now_ms - ts_ms) <= fresh_sec * 1000.0
