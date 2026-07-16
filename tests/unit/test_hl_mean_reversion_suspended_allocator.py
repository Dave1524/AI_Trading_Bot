"""B3 (kill-list #1) — hl_mean_reversion SUSPENDED from the live allocator regime rules.

Why this test exists
--------------------
hl_mean_reversion (1m) is the active bleeder: live N=188, net -$1,419, PF 0.59
(-$1,371 in July), $1,269 fees on -$151 gross (2026-07-12 deep-research report
§3 B3). It has no 1d migration path — its own always-on ``vol_cap_bps=100`` check
vetoes 100% of daily bars (real daily ATR 171-847 bps). Suspending it stops the
only active bleed; the code is retained (src/strategy/mean_reversion.py) for a
future RESEARCH-001 meta-label SKIP re-entry over the archive replay.

Decision: remove hl_mean_reversion from the live ``allocator_regime_rules`` (RANGE
+ unknown) and from run_hl ``strategies_enabled``. These tests pin that contract
against the LIVE config (not a synthetic fixture) so a future re-add is a
conscious, test-breaking decision rather than silent drift — the same guard shape
as ``test_hl_breakout_dormant_allocator.py``.

Self-contained: pure ``compute_allocation`` call against the real
``DEFAULT_HL_RISK_CONFIG`` dict — no Redis, no SQLite, no network.
"""
from __future__ import annotations

from allocator.deterministic import compute_allocation
from risk.hl_default_risk_config import DEFAULT_HL_RISK_CONFIG


def test_mean_reversion_not_active_in_range_regime() -> None:
    """A RANGE book must NOT activate hl_mean_reversion (suspended, code retained)."""
    result = compute_allocation(
        {"BTC": "RANGE", "ETH": "RANGE"},
        {},
        DEFAULT_HL_RISK_CONFIG,
        ts_ms=1_000,
    )
    assert result.active.get("hl_mean_reversion") is False
    # The validated range fade is still live — guards against an over-broad edit.
    assert result.active.get("hl_range_reversion") is True


def test_mean_reversion_not_active_in_unknown_cold_start() -> None:
    """Cold-start / missing-key fallback must not activate hl_mean_reversion either."""
    result = compute_allocation(
        {"BTC": "unknown"},
        {},
        DEFAULT_HL_RISK_CONFIG,
        ts_ms=1_000,
    )
    assert result.active.get("hl_mean_reversion") is False
    # Cold-start still covers the validated structural + trend book.
    # (hl_v_reversal PARKED 2026-07-16 — pinned in test_hl_v_reversal_parked_allocator.py.)
    assert result.active.get("hl_range_reversion") is True
    assert result.active.get("hl_ewmac") is True


def test_mean_reversion_absent_from_live_regime_rule_lists() -> None:
    """Config-level guard: hl_mean_reversion must be in NO allocator_regime_rules list."""
    regime_rules = DEFAULT_HL_RISK_CONFIG["allocator_regime_rules"]
    for regime, setups in regime_rules.items():
        assert "hl_mean_reversion" not in setups, (
            f"hl_mean_reversion must be suspended but is listed under {regime!r}: {setups}"
        )
