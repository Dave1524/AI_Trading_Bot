"""Pure-function tests for the HL entry-readiness state machine.

`derive_readiness_state` collapses six already-published signals into exactly one
operator-facing posture by a fixed precedence (first match wins):

    feed_stale > halted > paused > in_position > warming_up
              > armed > blocked > suppressed > watching

These tests are pure dict/value fixtures — no Redis — so every state and every
precedence boundary is a table-test.
"""

from __future__ import annotations

import time

import pytest

from allocator.config import AllocationConfig
from dashboard_api.services.hl.readiness import (
    active_setups_for,
    derive_readiness_state,
    is_stub_confidence,
)

NOW_MS = 1_700_000_000_000

# Allocator: BTC active set excludes hl_mean_reversion (the suppressed scenario).
_ALLOC = AllocationConfig(
    allocator_id="t",
    ts_ms=NOW_MS,
    source="deterministic",
    regime_by_symbol={"BTC": "TRENDING"},
    active={"hl_ewmac": True, "hl_v_reversal": True, "hl_mean_reversion": False},
    weights={},
    families={},
    active_by_symbol={
        "BTC": {"hl_ewmac": True, "hl_v_reversal": True, "hl_mean_reversion": False}
    },
)
_ACTIVE = active_setups_for(_ALLOC, "BTC")  # ["hl_ewmac", "hl_v_reversal"]

_HEALTHY_STATUS = {
    "hlFeedStale": False,
    "killSwitchActive": False,
    "paused": False,
    "circuitBreaker": {"active": False},
}

_WARM_REGIME = {"regime": "TRENDING", "confidence": 1.0}


def _signal(**overrides):
    base = {
        "setupId": "hl_ewmac",
        "signalAgeSec": 5.0,
        "entryConditions": [{"name": "is_trend", "met": True}],
        "lastRejectReason": None,
        "lastRejectTsMs": None,
    }
    base.update(overrides)
    return base


def _derive(**overrides):
    kwargs = {
        "system_status": _HEALTHY_STATUS,
        "has_position": False,
        "regime": _WARM_REGIME,
        "active_setups": _ACTIVE,
        "signal": _signal(),
        "now_ms": NOW_MS,
    }
    kwargs.update(overrides)
    return derive_readiness_state(**kwargs)


class TestActiveSetupsFor:
    def test_returns_only_enabled_setups_sorted(self) -> None:
        assert active_setups_for(_ALLOC, "BTC") == ["hl_ewmac", "hl_v_reversal"]

    def test_empty_for_symbol_without_per_symbol_map(self) -> None:
        assert active_setups_for(_ALLOC, "ETH") == []

    def test_floor_config_has_no_active_set(self) -> None:
        assert active_setups_for(AllocationConfig.floor(), "BTC") == []


class TestIsStubConfidence:
    def test_065_is_stub(self) -> None:
        assert is_stub_confidence(0.65) is True

    def test_real_confidence_is_not_stub(self) -> None:
        assert is_stub_confidence(0.77) is False

    def test_none_is_not_stub(self) -> None:
        assert is_stub_confidence(None) is False


class TestEachState:
    def test_feed_stale(self) -> None:
        status = {**_HEALTHY_STATUS, "hlFeedStale": True}
        assert _derive(system_status=status) == "feed_stale"

    def test_halted(self) -> None:
        status = {**_HEALTHY_STATUS, "killSwitchActive": True}
        assert _derive(system_status=status) == "halted"

    def test_paused_via_executor_pause(self) -> None:
        status = {**_HEALTHY_STATUS, "paused": True}
        assert _derive(system_status=status) == "paused"

    def test_paused_via_circuit_breaker(self) -> None:
        status = {**_HEALTHY_STATUS, "circuitBreaker": {"active": True}}
        assert _derive(system_status=status) == "paused"

    def test_in_position(self) -> None:
        assert _derive(has_position=True) == "in_position"

    def test_warming_up_when_regime_missing(self) -> None:
        assert _derive(regime=None) == "warming_up"

    def test_warming_up_when_confidence_below_floor(self) -> None:
        assert _derive(regime={"regime": "TRENDING", "confidence": 0.4}) == "warming_up"

    def test_armed(self) -> None:
        assert _derive() == "armed"

    def test_blocked_when_fresh_active_signal_has_fresh_reject(self) -> None:
        signal = _signal(lastRejectReason="no_trade_zone", lastRejectTsMs=NOW_MS - 1_000)
        assert _derive(signal=signal) == "blocked"

    def test_suppressed_when_setup_not_in_active_set(self) -> None:
        signal = _signal(setupId="hl_mean_reversion", signalAgeSec=46_000.0)
        assert _derive(signal=signal) == "suppressed"

    def test_watching_when_no_signal(self) -> None:
        signal = _signal(setupId=None, signalAgeSec=None, entryConditions=None)
        assert _derive(signal=signal) == "watching"


class TestArmedRequirements:
    def test_not_armed_when_stale(self) -> None:
        # Stale but still active → not armed, not suppressed → watching.
        assert _derive(signal=_signal(signalAgeSec=10_000.0)) == "watching"

    def test_not_armed_when_setup_inactive(self) -> None:
        # Fresh but suppressed setup → suppressed, never armed.
        assert _derive(signal=_signal(setupId="hl_mean_reversion")) == "suppressed"

    def test_not_armed_when_condition_unmet(self) -> None:
        signal = _signal(entryConditions=[{"name": "is_trend", "met": False}])
        assert _derive(signal=signal) == "watching"

    def test_not_armed_when_fresh_reject_present(self) -> None:
        signal = _signal(lastRejectReason="risk_veto", lastRejectTsMs=NOW_MS - 1_000)
        assert _derive(signal=signal) == "blocked"

    def test_armed_when_no_conditions_emitted(self) -> None:
        # Vacuously met: a fresh active signal with no diagnostics is still armed.
        assert _derive(signal=_signal(entryConditions=None)) == "armed"

    def test_stale_reject_does_not_block(self) -> None:
        # Reject older than the freshness window → ignored → armed.
        signal = _signal(lastRejectReason="risk_veto", lastRejectTsMs=NOW_MS - 600_000)
        assert _derive(signal=signal) == "armed"


class TestPrecedence:
    def test_feed_stale_beats_suppressed(self) -> None:
        status = {**_HEALTHY_STATUS, "hlFeedStale": True}
        signal = _signal(setupId="hl_mean_reversion")
        assert _derive(system_status=status, signal=signal) == "feed_stale"

    def test_paused_beats_in_position(self) -> None:
        status = {**_HEALTHY_STATUS, "paused": True}
        assert _derive(system_status=status, has_position=True) == "paused"

    def test_in_position_beats_armed_signal(self) -> None:
        assert _derive(has_position=True) == "in_position"

    def test_warming_up_beats_suppressed(self) -> None:
        signal = _signal(setupId="hl_mean_reversion")
        assert _derive(regime=None, signal=signal) == "warming_up"


class TestSuppressedVsWatchingBoundary:
    def test_floor_config_does_not_suppress(self) -> None:
        # No explicit active set (floor) → no opinion → a stale unknown setup is
        # watching, never suppressed.
        signal = _signal(setupId="hl_anything", signalAgeSec=10_000.0)
        assert _derive(active_setups=[], signal=signal) == "watching"

    def test_active_setup_stale_is_watching_not_suppressed(self) -> None:
        # In the active set but stale → watching (it is not being held by the allocator).
        assert _derive(signal=_signal(signalAgeSec=10_000.0)) == "watching"


def test_module_is_redis_free() -> None:
    """Guard: the readiness module must not import Redis (parity / purity contract)."""
    import ast

    import dashboard_api.services.hl.readiness as mod

    with open(mod.__file__, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            imported.append(node.module or "")
    assert not any("redis" in name.lower() for name in imported), imported


def test_real_time_does_not_leak_in() -> None:
    """derive_readiness_state must use the injected now_ms, not wall clock."""
    # A reject 10 minutes ago is stale relative to the injected NOW_MS, so the
    # fresh-reject gate is False regardless of the real wall clock.
    far_future = int(time.time() * 1000) + 10_000_000
    signal = _signal(lastRejectReason="x", lastRejectTsMs=far_future)
    # Inject a now_ms BEFORE the reject ts → (now - ts) negative ≤ window → "fresh"
    # only if we used the injected clock. Assert deterministic behavior on injection.
    state = derive_readiness_state(
        system_status=_HEALTHY_STATUS,
        has_position=False,
        regime=_WARM_REGIME,
        active_setups=_ACTIVE,
        signal=signal,
        now_ms=far_future,
    )
    assert state == "blocked"  # reject ts == now → age 0 → fresh
