"""hl_v_reversal PARKED (2026-07-16) — out of the live allocator regime rules.

Why this test exists
--------------------
The 2026-07-16 target-geometry + 1h screens killed hl_v_reversal (dead at 1h
under both target rules; its 4h KEEP-3R pocket adjudicated as bull-window
runner mirage; it had already FAILED the 07-08 daily gate read), so it was
removed from ``strategies_enabled``. But the TA-agent park alone leaves it in
``allocator_regime_rules`` — the first post-deploy heartbeat showed the
allocator assigning it 46% of TRENDING book weight while it can never signal:
the exact WI-5 dead-config dilution trap, in the opposite direction (phantom
weight starving the live strategies instead of un-vetted signals entering).

Decision: park it in BOTH gates. Code retained (v_reversal.py); re-entry
requires a new pre-registered gate read and a conscious, test-breaking re-add
here. Pins run against the LIVE config dict, mirroring
``test_hl_breakout_dormant_allocator.py``.

Self-contained: pure ``compute_allocation`` against ``DEFAULT_HL_RISK_CONFIG``
— no Redis, no SQLite, no network.
"""
from __future__ import annotations

from allocator.deterministic import compute_allocation
from risk.hl_default_risk_config import DEFAULT_HL_RISK_CONFIG


def test_v_reversal_not_active_in_trending_regime() -> None:
    """TRENDING book after the park = hl_ewmac alone; no phantom v_reversal weight."""
    result = compute_allocation(
        {"BTC": "TRENDING", "ETH": "TRENDING"},
        {},
        DEFAULT_HL_RISK_CONFIG,
        ts_ms=1_000,
    )
    assert result.active.get("hl_v_reversal") is False
    # The surviving TRENDING sleeve is still live — guards against an over-broad edit.
    assert result.active.get("hl_ewmac") is True


def test_v_reversal_not_active_in_unknown_cold_start() -> None:
    """Cold-start / missing-key fallback must not activate hl_v_reversal either."""
    result = compute_allocation(
        {"BTC": "unknown"},
        {},
        DEFAULT_HL_RISK_CONFIG,
        ts_ms=1_000,
    )
    assert result.active.get("hl_v_reversal") is False
    assert result.active.get("hl_range_reversion") is True
    assert result.active.get("hl_ewmac") is True


def test_v_reversal_absent_from_live_regime_rule_lists() -> None:
    """Config-level guard: hl_v_reversal must be in NO allocator_regime_rules list."""
    regime_rules = DEFAULT_HL_RISK_CONFIG["allocator_regime_rules"]
    for regime, setups in regime_rules.items():
        assert "hl_v_reversal" not in setups, (
            f"hl_v_reversal is PARKED but listed under {regime!r}: {setups}"
        )
