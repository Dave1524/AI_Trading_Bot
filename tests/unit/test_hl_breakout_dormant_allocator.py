"""WI-5 — hl_breakout DORMANT in the live allocator regime rules.

Why this test exists
--------------------
hl_breakout was listed in ``allocator_regime_rules["TRENDING"]`` (and "unknown")
but it is a 5m ATR-compression / range-break setup that has NEVER cleared the
backtest harness net of the ~12 bps fee floor. The validated TRENDING book is
hl_v_reversal + hl_ewmac (HTF, 1d). Measurement (8000 BTC/ETH 5m bars, Binance,
2026-06) showed its ATR-compression gate is *regime-mismatched* — it fires more
in RANGING (~30%) than TRENDING (~18-20%) — so the only way to "raise its fire
rate" is to loosen the compression gate, which would trade MORE sub-fee-floor 5m
signals: exactly what the keystone (net-of-fee edge) forbids.

Decision (brief WI-5 path b): keep the code, but remove hl_breakout from the
live allocator active sets so it is DORMANT, not dead config diluting the
validated TRENDING book with un-vetted signals. These tests pin that contract
against the LIVE config (not a synthetic fixture) so a future re-add is a
conscious, test-breaking decision rather than silent drift.

Self-contained: pure ``compute_allocation`` call against the real
``DEFAULT_HL_RISK_CONFIG`` dict — no Redis, no SQLite, no network.
"""
from __future__ import annotations

from allocator.deterministic import compute_allocation
from risk.hl_default_risk_config import DEFAULT_HL_RISK_CONFIG


def test_breakout_not_active_in_trending_regime() -> None:
    """A TRENDING book must NOT activate hl_breakout (dormant, not allocator-live)."""
    result = compute_allocation(
        {"BTC": "TRENDING", "ETH": "TRENDING"},
        {},
        DEFAULT_HL_RISK_CONFIG,
        ts_ms=1_000,
    )
    assert result.active.get("hl_breakout") is False
    # The surviving TRENDING sleeve is still live — guards against an over-broad edit.
    # (hl_v_reversal PARKED 2026-07-16 — its pin moved to
    # test_hl_v_reversal_parked_allocator.py; TRENDING book is now hl_ewmac alone.)
    assert result.active.get("hl_ewmac") is True


def test_breakout_not_active_in_unknown_cold_start() -> None:
    """Cold-start / missing-key fallback must not activate hl_breakout either."""
    result = compute_allocation(
        {"BTC": "unknown"},
        {},
        DEFAULT_HL_RISK_CONFIG,
        ts_ms=1_000,
    )
    assert result.active.get("hl_breakout") is False


def test_breakout_absent_from_live_regime_rule_lists() -> None:
    """Config-level guard: hl_breakout must be in NO allocator_regime_rules list."""
    regime_rules = DEFAULT_HL_RISK_CONFIG["allocator_regime_rules"]
    for regime, setups in regime_rules.items():
        assert "hl_breakout" not in setups, (
            f"hl_breakout must be dormant but is listed under {regime!r}: {setups}"
        )
