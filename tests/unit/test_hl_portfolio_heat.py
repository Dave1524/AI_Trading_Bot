"""Unit tests for the portfolio + sector heat engine (SPEC-009 S10).

Pure synthetic inputs — no Redis, no I/O. Covers the per-position R build
(with / without stop_px), the portfolio + sector heat sums, the default-sector
bucket for unmapped symbols, the two list-based gates
(``check_portfolio_heat`` / ``check_sector_heat`` on ``HLRiskLimits``), and the
fail-open / safe-snapshot error paths.

Authority: SPEC-009 S10 (S10.1/S10.2/S10.3) + S13 + the Story-07 RESOLVED FACTS
— all OVERRIDE the brief body where they diverge on signatures/defaults/formulas.

R formula (S10.1):
    R_i = |entry_px - stop_px| * size_units / (risk_per_trade_pct * capital_usd)
    FALLBACK R = 1.0 when stop_px is missing (an unprotected position is >= 1R).
Sector grouping (S10.2):
    sector = sector_assignments.get(symbol, DEFAULT_SECTOR).
Limits (S13): max_portfolio_heat_R = 4.0, max_sector_heat_R = 2.0.
Gates (S10.3, list-based):
    check_portfolio_heat(open_positions_r, new_trade_r): reject when
        sum(open_positions_r) + new_trade_r > max_portfolio_heat_R.
    check_sector_heat(sector_positions_r, new_trade_r): reject when
        sum(sector_positions_r) + new_trade_r > max_sector_heat_R.
Fail-safe: FAIL-OPEN — any exception -> RiskDecision(approved=True, reason="gate_error").
"""

from __future__ import annotations

import pytest

from risk.hl_limits import HLRiskLimits, RiskDecision
from risk.portfolio_heat import (
    DEFAULT_FAMILY,
    DEFAULT_SECTOR,
    HeatSnapshot,
    PortfolioHeatEngine,
)

# A sector map matching the SPEC S10.2 large-cap / alt split used in tests.
_SECTOR_MAP = {
    "BTC": "large_cap",
    "ETH": "large_cap",
    "SOL": "crypto_alts",
}

# 1R in USD for the default test fixture: 0.01 * 10_000 = 100.0.
_RISK_PCT = 0.01
_CAPITAL = 10_000.0


def _position(side: str, size: float, entry_px: float, stop_px: float | None = None) -> dict:
    """Build a single hl:executor:positions entry; omit stop_px when None."""
    pos: dict = {"side": side, "size": size, "entry_px": entry_px}
    if stop_px is not None:
        pos["stop_px"] = stop_px
    return pos


# ---------------------------------------------------------------------------
# PortfolioHeatEngine.compute_heat — per-position R + grouping
# ---------------------------------------------------------------------------


def test_empty_positions_zero_heat() -> None:
    """No open positions -> portfolio + all sector heat = 0.0."""
    engine = PortfolioHeatEngine({})
    snap = engine.compute_heat({}, _RISK_PCT, _CAPITAL, _SECTOR_MAP)
    assert isinstance(snap, HeatSnapshot)
    assert snap.portfolio_heat_R == 0.0
    assert snap.sector_heat == {}
    assert snap.per_position_R == {}


def test_single_position_with_stop_px() -> None:
    """stop_px present -> R from the S10.1 formula; portfolio == that single R."""
    engine = PortfolioHeatEngine({})
    # |50000 - 49500| * 0.2 / (0.01 * 10000) = 500 * 0.2 / 100 = 1.0
    positions = {"BTC": _position("LONG", 0.2, 50_000.0, 49_500.0)}
    snap = engine.compute_heat(positions, _RISK_PCT, _CAPITAL, _SECTOR_MAP)
    assert snap.per_position_R["BTC"] == pytest.approx(1.0)
    assert snap.portfolio_heat_R == pytest.approx(1.0)
    assert snap.sector_heat["large_cap"] == pytest.approx(1.0)


def test_single_position_with_stop_px_above_one_r() -> None:
    """Wider stop distance / larger size -> R > 1.0 from the formula."""
    engine = PortfolioHeatEngine({})
    # |50000 - 49000| * 0.3 / (0.01 * 10000) = 1000 * 0.3 / 100 = 3.0
    positions = {"BTC": _position("LONG", 0.3, 50_000.0, 49_000.0)}
    snap = engine.compute_heat(positions, _RISK_PCT, _CAPITAL, _SECTOR_MAP)
    assert snap.per_position_R["BTC"] == pytest.approx(3.0)
    assert snap.portfolio_heat_R == pytest.approx(3.0)


def test_single_position_no_stop_px_fallback() -> None:
    """Missing stop_px -> fallback R = 1.0 (do NOT guard on stop_px; Snag #36)."""
    engine = PortfolioHeatEngine({})
    positions = {"BTC": _position("LONG", 0.2, 50_000.0)}
    snap = engine.compute_heat(positions, _RISK_PCT, _CAPITAL, _SECTOR_MAP)
    assert snap.per_position_R["BTC"] == pytest.approx(1.0)
    assert snap.portfolio_heat_R == pytest.approx(1.0)


def test_portfolio_heat_sum() -> None:
    """Two positions each contributing 1.5R -> portfolio_heat_R == 3.0."""
    engine = PortfolioHeatEngine({})
    # Each: |entry - stop| * size / 100 = 1.5  ->  500 * 0.3 / 100 = 1.5
    positions = {
        "BTC": _position("LONG", 0.3, 50_000.0, 49_500.0),
        "ETH": _position("LONG", 0.3, 3_000.0, 2_500.0),
    }
    snap = engine.compute_heat(positions, _RISK_PCT, _CAPITAL, _SECTOR_MAP)
    assert snap.per_position_R["BTC"] == pytest.approx(1.5)
    assert snap.per_position_R["ETH"] == pytest.approx(1.5)
    assert snap.portfolio_heat_R == pytest.approx(3.0)


def test_sector_heat_grouping() -> None:
    """BTC + ETH in large_cap, SOL in crypto_alts -> per-sector sums."""
    engine = PortfolioHeatEngine({})
    positions = {
        "BTC": _position("LONG", 0.2, 50_000.0, 49_500.0),  # 1.0R
        "ETH": _position("LONG", 0.2, 3_000.0, 2_500.0),    # |500|*0.2/100 = 1.0R
        "SOL": _position("LONG", 1.0, 150.0, 50.0),         # |100|*1.0/100 = 1.0R
    }
    snap = engine.compute_heat(positions, _RISK_PCT, _CAPITAL, _SECTOR_MAP)
    assert snap.sector_heat["large_cap"] == pytest.approx(2.0)
    assert snap.sector_heat["crypto_alts"] == pytest.approx(1.0)
    assert snap.portfolio_heat_R == pytest.approx(3.0)


def test_unmapped_symbol_defaults_to_default_sector() -> None:
    """A symbol absent from sector_assignments is still counted under DEFAULT_SECTOR."""
    engine = PortfolioHeatEngine({})
    positions = {"DOGE": _position("LONG", 1.0, 150.0, 50.0)}  # 1.0R, unmapped
    snap = engine.compute_heat(positions, _RISK_PCT, _CAPITAL, _SECTOR_MAP)
    assert snap.sector_heat[DEFAULT_SECTOR] == pytest.approx(1.0)
    assert snap.portfolio_heat_R == pytest.approx(1.0)


def test_empty_sector_map_all_in_default_sector() -> None:
    """With no sector map, every position falls into DEFAULT_SECTOR."""
    engine = PortfolioHeatEngine({})
    positions = {
        "BTC": _position("LONG", 0.2, 50_000.0, 49_500.0),  # 1.0R
        "ETH": _position("LONG", 0.2, 3_000.0, 2_500.0),    # 1.0R
    }
    snap = engine.compute_heat(positions, _RISK_PCT, _CAPITAL, {})
    assert snap.sector_heat == {DEFAULT_SECTOR: pytest.approx(2.0)}


def test_compute_heat_exception_returns_safe_snapshot() -> None:
    """A corrupt positions dict must not raise -> safe HeatSnapshot of zeros."""
    engine = PortfolioHeatEngine({})
    # entry_px is a non-numeric string -> arithmetic raises inside the loop.
    positions = {"BTC": {"side": "LONG", "size": 0.2, "entry_px": "oops", "stop_px": 49_500.0}}
    snap = engine.compute_heat(positions, _RISK_PCT, _CAPITAL, _SECTOR_MAP)
    assert isinstance(snap, HeatSnapshot)
    assert snap.portfolio_heat_R == 0.0
    assert snap.sector_heat == {}
    assert snap.per_position_R == {}


def test_compute_heat_zero_risk_denominator_safe() -> None:
    """risk_per_trade_pct * capital == 0 would divide by zero -> safe zeros snapshot."""
    engine = PortfolioHeatEngine({})
    positions = {"BTC": _position("LONG", 0.2, 50_000.0, 49_500.0)}
    snap = engine.compute_heat(positions, 0.0, _CAPITAL, _SECTOR_MAP)
    assert isinstance(snap, HeatSnapshot)
    assert snap.portfolio_heat_R == 0.0


# ---------------------------------------------------------------------------
# HLRiskLimits.check_portfolio_heat (S10.3 — list-based)
# ---------------------------------------------------------------------------


def test_check_portfolio_heat_approved() -> None:
    """Heat at 2R + new 1R = 3R <= limit 4.0 -> approved 'ok'."""
    limits = HLRiskLimits({})
    decision = limits.check_portfolio_heat([1.0, 1.0], 1.0)
    assert isinstance(decision, RiskDecision)
    assert decision.approved is True
    assert decision.reason == "ok"


def test_check_portfolio_heat_at_limit_approved() -> None:
    """Exactly at the limit (4.0) is allowed — only strictly greater rejects."""
    limits = HLRiskLimits({})
    decision = limits.check_portfolio_heat([1.5, 1.5], 1.0)  # 4.0 total
    assert decision.approved is True
    assert decision.reason == "ok"


def test_check_portfolio_heat_rejected() -> None:
    """Heat at 3.5R + new 1R = 4.5R > limit 4.0 -> portfolio_heat_exceeded."""
    limits = HLRiskLimits({})
    decision = limits.check_portfolio_heat([2.0, 1.5], 1.0)
    assert decision.approved is False
    assert decision.reason == "portfolio_heat_exceeded"


def test_check_portfolio_heat_empty_positions() -> None:
    """Zero open positions + a 1R trade is well under the limit -> approved."""
    limits = HLRiskLimits({})
    decision = limits.check_portfolio_heat([], 1.0)
    assert decision.approved is True


def test_check_portfolio_heat_zero_R_warmup_no_trip() -> None:
    """ATR-warmup new_trade_r = 0.0 never trips the gate, even at the limit."""
    limits = HLRiskLimits({})
    decision = limits.check_portfolio_heat([4.0], 0.0)  # 4.0 + 0.0 == limit
    assert decision.approved is True


def test_check_portfolio_heat_exception_fail_open(monkeypatch) -> None:
    """A deliberate exception in the heat path -> fail-open (approved, gate_error)."""
    limits = HLRiskLimits({})
    # A non-iterable open list forces sum() to raise inside the gate.
    decision = limits.check_portfolio_heat(object(), 1.0)  # type: ignore[arg-type]
    assert decision.approved is True
    assert decision.reason == "gate_error"


# ---------------------------------------------------------------------------
# HLRiskLimits.check_sector_heat (S10.3 — list-based)
# ---------------------------------------------------------------------------


def test_check_sector_heat_approved() -> None:
    """Sector at 1R + new 1R = 2R <= limit 2.0 -> approved 'ok'."""
    limits = HLRiskLimits({})
    decision = limits.check_sector_heat([1.0], 1.0)
    assert decision.approved is True
    assert decision.reason == "ok"


def test_check_sector_heat_rejected() -> None:
    """Sector at 1.5R + new 1R = 2.5R > limit 2.0 -> sector_heat_exceeded."""
    limits = HLRiskLimits({})
    decision = limits.check_sector_heat([1.5], 1.0)
    assert decision.approved is False
    assert decision.reason == "sector_heat_exceeded"


def test_check_sector_heat_zero_R_warmup_no_trip() -> None:
    """ATR-warmup new_trade_r = 0.0 never trips the sector gate."""
    limits = HLRiskLimits({})
    decision = limits.check_sector_heat([2.0], 0.0)  # 2.0 + 0.0 == limit
    assert decision.approved is True


def test_check_sector_heat_exception_fail_open() -> None:
    """A deliberate exception -> fail-open (approved, gate_error)."""
    limits = HLRiskLimits({})
    decision = limits.check_sector_heat(object(), 1.0)  # type: ignore[arg-type]
    assert decision.approved is True
    assert decision.reason == "gate_error"


# ---------------------------------------------------------------------------
# M3.2: compute_heat family grouping (alongside sector — both axes coexist)
# ---------------------------------------------------------------------------

# Family map mirroring DEFAULT_FAMILIES: momentum (trend_continuation + breakout)
# vs reversion (mean_reversion). Keyed by SYMBOL here because compute_heat groups
# by symbol; the agent builds {symbol: family} from each position's setup_id.
_FAMILY_MAP = {
    "BTC": "momentum",
    "ETH": "momentum",
    "SOL": "reversion",
}


def test_family_heat_grouping_alongside_sector() -> None:
    """compute_heat builds family_heat without disturbing sector_heat (both axes)."""
    engine = PortfolioHeatEngine({})
    positions = {
        "BTC": _position("LONG", 0.2, 50_000.0, 49_500.0),  # 1.0R momentum / large_cap
        "ETH": _position("LONG", 0.2, 3_000.0, 2_500.0),    # 1.0R momentum / large_cap
        "SOL": _position("LONG", 1.0, 150.0, 50.0),         # 1.0R reversion / crypto_alts
    }
    snap = engine.compute_heat(
        positions, _RISK_PCT, _CAPITAL, _SECTOR_MAP, _FAMILY_MAP
    )
    # Sector axis is untouched.
    assert snap.sector_heat["large_cap"] == pytest.approx(2.0)
    assert snap.sector_heat["crypto_alts"] == pytest.approx(1.0)
    # Family axis is a parallel grouping of the same per-position R.
    assert snap.family_heat["momentum"] == pytest.approx(2.0)
    assert snap.family_heat["reversion"] == pytest.approx(1.0)
    assert snap.portfolio_heat_R == pytest.approx(3.0)


def test_family_heat_unmapped_symbol_defaults_to_default_family() -> None:
    """A symbol absent from family_assignments is counted under DEFAULT_FAMILY."""
    engine = PortfolioHeatEngine({})
    positions = {"DOGE": _position("LONG", 1.0, 150.0, 50.0)}  # 1.0R, unmapped
    snap = engine.compute_heat(positions, _RISK_PCT, _CAPITAL, _SECTOR_MAP, _FAMILY_MAP)
    assert snap.family_heat[DEFAULT_FAMILY] == pytest.approx(1.0)


def test_family_heat_absent_assignments_all_default_family() -> None:
    """No family map (None) -> every position falls into DEFAULT_FAMILY."""
    engine = PortfolioHeatEngine({})
    positions = {
        "BTC": _position("LONG", 0.2, 50_000.0, 49_500.0),  # 1.0R
        "ETH": _position("LONG", 0.2, 3_000.0, 2_500.0),    # 1.0R
    }
    snap = engine.compute_heat(positions, _RISK_PCT, _CAPITAL, _SECTOR_MAP)
    assert snap.family_heat == {DEFAULT_FAMILY: pytest.approx(2.0)}


# ---------------------------------------------------------------------------
# M3.2: PortfolioHeatEngine.check_family_heat (correlation via family tags)
# ---------------------------------------------------------------------------


def test_check_family_heat_momentum_over_cap_rejected() -> None:
    """Two momentum positions summing past max_family_heat_R + new -> rejected."""
    engine = PortfolioHeatEngine({})
    # momentum already at 1.5R; new 1.0R momentum trade -> 2.5R > 2.0 cap.
    decision = engine.check_family_heat(
        {"momentum": 1.5, "reversion": 0.5}, 1.0, "momentum", 2.0
    )
    assert isinstance(decision, RiskDecision)
    assert decision.approved is False
    assert decision.reason == "family_heat_exceeded"


def test_check_family_heat_different_family_approved() -> None:
    """A reversion trade with momentum already loaded -> approved (different family)."""
    engine = PortfolioHeatEngine({})
    # momentum loaded at 2.0R, but the new trade is reversion (only 0.0R there).
    decision = engine.check_family_heat(
        {"momentum": 2.0}, 1.0, "reversion", 2.0
    )
    assert decision.approved is True
    assert decision.reason == "ok"


def test_check_family_heat_at_cap_approved() -> None:
    """Exactly at the cap is allowed — only strictly greater rejects."""
    engine = PortfolioHeatEngine({})
    decision = engine.check_family_heat({"momentum": 1.0}, 1.0, "momentum", 2.0)
    assert decision.approved is True
    assert decision.reason == "ok"


def test_check_family_heat_empty_positions_approved() -> None:
    """No open family R + a 1R trade under the cap -> approved."""
    engine = PortfolioHeatEngine({})
    decision = engine.check_family_heat({}, 1.0, "momentum", 2.0)
    assert decision.approved is True


def test_check_family_heat_zero_R_warmup_no_trip() -> None:
    """ATR-warmup new_trade_r = 0.0 never trips the family gate, even at the cap."""
    engine = PortfolioHeatEngine({})
    decision = engine.check_family_heat({"momentum": 2.0}, 0.0, "momentum", 2.0)
    assert decision.approved is True


def test_check_family_heat_exception_fail_open() -> None:
    """A deliberate exception -> fail-open (approved, gate_error) — house style."""
    engine = PortfolioHeatEngine({})
    # A non-dict family map forces .get() to raise inside the gate.
    decision = engine.check_family_heat(object(), 1.0, "momentum", 2.0)  # type: ignore[arg-type]
    assert decision.approved is True
    assert decision.reason == "gate_error"


def test_check_family_heat_via_hl_limits_delegate() -> None:
    """HLRiskLimits.check_family_heat delegates to the engine (same result)."""
    limits = HLRiskLimits({})
    decision = limits.check_family_heat(
        {"momentum": 1.5}, 1.0, "momentum", 2.0
    )
    assert decision.approved is False
    assert decision.reason == "family_heat_exceeded"


# ---------------------------------------------------------------------------
# M3.2: PortfolioHeatEngine.check_concurrency (capital-fragmentation floor)
# ---------------------------------------------------------------------------


def test_check_concurrency_new_distinct_setup_rejected_at_cap() -> None:
    """At max_concurrent distinct setups, a NEW distinct setup is rejected."""
    engine = PortfolioHeatEngine({})
    open_setups = {"hl_trend_continuation", "hl_breakout", "hl_mean_reversion"}
    decision = engine.check_concurrency(open_setups, "hl_new_setup", 3)
    assert isinstance(decision, RiskDecision)
    assert decision.approved is False
    assert decision.reason == "concurrency_cap_exceeded"


def test_check_concurrency_same_setup_add_not_blocked() -> None:
    """A same-setup add (already open) is never blocked by concurrency."""
    engine = PortfolioHeatEngine({})
    open_setups = {"hl_trend_continuation", "hl_breakout", "hl_mean_reversion"}
    decision = engine.check_concurrency(open_setups, "hl_breakout", 3)
    assert decision.approved is True
    assert decision.reason == "ok"


def test_check_concurrency_below_cap_new_setup_approved() -> None:
    """Below the cap, a new distinct setup is admitted."""
    engine = PortfolioHeatEngine({})
    open_setups = {"hl_trend_continuation"}
    decision = engine.check_concurrency(open_setups, "hl_breakout", 3)
    assert decision.approved is True


def test_check_concurrency_empty_book_approved() -> None:
    """An empty open book always admits the first setup."""
    engine = PortfolioHeatEngine({})
    decision = engine.check_concurrency(set(), "hl_trend_continuation", 3)
    assert decision.approved is True


def test_check_concurrency_accepts_list_input() -> None:
    """Duplicate setup_ids in a list collapse to distinct count (list accepted)."""
    engine = PortfolioHeatEngine({})
    # 3 entries but only 2 distinct -> below a cap of 3 -> new distinct OK.
    open_setups = ["hl_trend_continuation", "hl_trend_continuation", "hl_breakout"]
    decision = engine.check_concurrency(open_setups, "hl_mean_reversion", 3)
    assert decision.approved is True


def test_check_concurrency_exception_fail_open() -> None:
    """A deliberate exception -> fail-open (approved, gate_error)."""
    engine = PortfolioHeatEngine({})
    decision = engine.check_concurrency(object(), "hl_breakout", 3)  # type: ignore[arg-type]
    assert decision.approved is True
    assert decision.reason == "gate_error"


def test_check_concurrency_via_hl_limits_delegate() -> None:
    """HLRiskLimits.check_concurrency delegates to the engine (same result)."""
    limits = HLRiskLimits({})
    open_setups = {"hl_trend_continuation", "hl_breakout", "hl_mean_reversion"}
    decision = limits.check_concurrency(open_setups, "hl_new_setup", 3)
    assert decision.approved is False
    assert decision.reason == "concurrency_cap_exceeded"
