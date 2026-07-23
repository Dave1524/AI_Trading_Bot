"""Unit tests for the HL scorecard service — ComputedMetrics + orchestration (M2.1).

Covers the off-critical-path pure metrics (sharpe / sortino / maxdd / risk_score)
computed from an ordered realized_R series, plus get_scorecard() assembly from the
journal repo. :memory: DatabaseManager; no Redis. Mirrors test_hl_journal_repo.py
fixtures.
"""

from __future__ import annotations

import math

import pytest

from dashboard_api.models.hl_journal_models import ScorecardResponse, ScorecardRow
from dashboard_api.services.hl import scorecard_service
from exits.trade_journal import ClosedTrade
from storage import hl_fills_repo, journal_repo
from storage.database import DatabaseManager


@pytest.fixture
def journal_db() -> DatabaseManager:
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize_journal(db)
    return db


def _closed(
    trade_id: str,
    *,
    setup_id: str | None = "trend_continuation",
    regime: str | None = "TRENDING",
    realized_R: float = 1.0,
    net_realized_R: float | None = None,
    exit_ts_ms: int = 1_000,
    exit_reason: str = "stop_hit",
    time_in_trade_sec: float = 100.0,
    variant: str = "live",
) -> ClosedTrade:
    return ClosedTrade(
        trade_id=trade_id,
        symbol="BTC",
        side="LONG",
        entry_px=50_000.0,
        exit_px=51_000.0,
        entry_ts_ms=0,
        exit_ts_ms=exit_ts_ms,
        time_in_trade_sec=time_in_trade_sec,
        capital_usd=10_000.0,
        risk_pct=0.01,
        r_unit=500.0,
        realized_R=realized_R,
        net_realized_R=net_realized_R,
        mae_R=-0.5,
        mfe_R=1.5,
        exit_reason=exit_reason,
        regime=regime,
        setup_id=setup_id,
        variant=variant,
    )


# --- ComputedMetrics: sharpe --------------------------------------------------


def test_sharpe_matches_hand_computed() -> None:
    # series [1,1,-1,2,-0.5]: mean=0.5, sample stdev=sqrt(1.5)=1.224745
    assert scorecard_service.sharpe([1, 1, -1, 2, -0.5]) == pytest.approx(0.40824829)


def test_sharpe_n_lt_2_is_zero() -> None:
    assert scorecard_service.sharpe([]) == 0.0
    assert scorecard_service.sharpe([1.0]) == 0.0


def test_sharpe_zero_variance_is_zero() -> None:
    # All-equal series -> stdev 0 -> guarded to 0.0, not a ZeroDivisionError.
    assert scorecard_service.sharpe([1.0, 1.0, 1.0]) == 0.0


# --- ComputedMetrics: sortino -------------------------------------------------


def test_sortino_matches_hand_computed() -> None:
    # downside dev = sqrt((1 + 0.25)/(5-1)) = 0.559017; sortino = 0.5/0.559017
    assert scorecard_service.sortino([1, 1, -1, 2, -0.5]) == pytest.approx(0.89442719)


def test_sortino_n_lt_2_is_zero() -> None:
    assert scorecard_service.sortino([1.0]) == 0.0


def test_sortino_no_downside_is_zero() -> None:
    # No losers -> downside deviation 0 -> guarded to 0.0 (no infinite Sortino).
    assert scorecard_service.sortino([1.0, 2.0, 3.0]) == 0.0


# --- ComputedMetrics: maxdd ---------------------------------------------------


def test_maxdd_matches_hand_computed() -> None:
    # cum [1,2,1,3,2.5]; peak-minus-cum max = 1.0
    assert scorecard_service.max_drawdown([1, 1, -1, 2, -0.5]) == pytest.approx(1.0)


def test_maxdd_monotonic_up_is_zero() -> None:
    assert scorecard_service.max_drawdown([1.0, 1.0, 1.0]) == 0.0


def test_maxdd_empty_is_zero() -> None:
    assert scorecard_service.max_drawdown([]) == 0.0


def test_maxdd_is_non_negative() -> None:
    assert scorecard_service.max_drawdown([-1.0, -2.0, -3.0]) >= 0.0


# --- ComputedMetrics: risk_score ----------------------------------------------


def test_risk_score_in_unit_range() -> None:
    score = scorecard_service.risk_score(win_rate=0.6, rr_ratio=2.0, maxdd=1.0, count=20)
    assert 0.0 <= score <= 100.0


def test_risk_score_good_strategy_beats_bad() -> None:
    good = scorecard_service.risk_score(win_rate=0.7, rr_ratio=2.5, maxdd=0.5, count=40)
    bad = scorecard_service.risk_score(win_rate=0.2, rr_ratio=0.4, maxdd=6.0, count=3)
    assert good > bad


def test_risk_score_band_good_is_safe() -> None:
    good = scorecard_service.risk_score(win_rate=0.8, rr_ratio=3.0, maxdd=0.0, count=50)
    assert scorecard_service.risk_band(good) == "safe"


def test_risk_score_band_bad_is_elevated() -> None:
    bad = scorecard_service.risk_score(win_rate=0.1, rr_ratio=0.2, maxdd=8.0, count=2)
    assert scorecard_service.risk_band(bad) == "elevated"


def test_risk_band_thresholds() -> None:
    assert scorecard_service.risk_band(80.0) == "safe"
    assert scorecard_service.risk_band(55.0) == "moderate"
    assert scorecard_service.risk_band(20.0) == "elevated"


# --- get_scorecard orchestration ----------------------------------------------


def test_get_scorecard_db_none_is_empty() -> None:
    resp = scorecard_service.get_scorecard(None)
    assert isinstance(resp, ScorecardResponse)
    assert resp.rows == []
    assert resp.total_trades == 0


def test_get_scorecard_returns_rows(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("w1", realized_R=1.0))
    journal_repo.insert_journal_entry(journal_db, _closed("w2", realized_R=2.0))
    journal_repo.insert_journal_entry(journal_db, _closed("l1", realized_R=-1.0))
    journal_db.commit()

    resp = scorecard_service.get_scorecard(journal_db)
    assert resp.total_trades == 3
    assert len(resp.rows) == 1
    row = resp.rows[0]
    assert isinstance(row, ScorecardRow)
    assert row.setup_id == "trend_continuation"
    assert row.regime == "TRENDING"
    assert row.count == 3
    assert row.win_rate == pytest.approx(2 / 3)
    assert row.equity_R == pytest.approx(2.0)
    assert row.avg_win_R == pytest.approx(1.5)
    assert row.avg_loss_R == pytest.approx(-1.0)
    assert row.rr_ratio == pytest.approx(1.5)  # 1.5 / abs(-1.0)


def test_get_scorecard_rr_ratio_zero_when_no_losers(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("w1", realized_R=1.0))
    journal_repo.insert_journal_entry(journal_db, _closed("w2", realized_R=2.0))
    journal_db.commit()
    resp = scorecard_service.get_scorecard(journal_db)
    assert resp.rows[0].rr_ratio == 0.0  # no losers -> avg_loss_R 0 -> guarded


def test_get_scorecard_metrics_attached(journal_db: DatabaseManager) -> None:
    """ComputedMetrics ride each row, derived from the ordered R series."""
    series = [1, 1, -1, 2, -0.5]
    for i, r in enumerate(series):
        journal_repo.insert_journal_entry(
            journal_db, _closed(f"t{i}", realized_R=float(r), exit_ts_ms=1_000 + i)
        )
    journal_db.commit()
    resp = scorecard_service.get_scorecard(journal_db)
    row = resp.rows[0]
    assert row.sharpe == pytest.approx(0.40824829)
    assert row.sortino == pytest.approx(0.89442719)
    assert row.maxdd == pytest.approx(1.0)
    assert 0.0 <= row.risk_score <= 100.0


def test_get_scorecard_low_sample_metrics_zero(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("solo", realized_R=1.0))
    journal_db.commit()
    resp = scorecard_service.get_scorecard(journal_db)
    row = resp.rows[0]
    assert row.count == 1
    assert row.sharpe == 0.0
    assert row.sortino == 0.0


def test_get_scorecard_variant_default_excludes_shadow(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("live1", variant="live"))
    journal_repo.insert_journal_entry(journal_db, _closed("shadow1", variant="shadow_trail"))
    journal_db.commit()
    resp = scorecard_service.get_scorecard(journal_db)
    assert resp.total_trades == 1
    assert resp.variant == "live"


def test_get_scorecard_variant_all_includes_shadow(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("live1", variant="live"))
    journal_repo.insert_journal_entry(journal_db, _closed("shadow1", variant="shadow_trail"))
    journal_db.commit()
    resp = scorecard_service.get_scorecard(journal_db, variant="all")
    assert resp.total_trades == 2
    assert resp.variant == "all"


def test_get_scorecard_two_regimes_two_rows(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("t", regime="TRENDING"))
    journal_repo.insert_journal_entry(journal_db, _closed("r", regime="RANGE"))
    journal_db.commit()
    resp = scorecard_service.get_scorecard(journal_db)
    assert {row.regime for row in resp.rows} == {"TRENDING", "RANGE"}


def test_get_scorecard_null_regime_bucketed_unknown(journal_db: DatabaseManager) -> None:
    journal_repo.insert_journal_entry(journal_db, _closed("t", regime=None))
    journal_db.commit()
    resp = scorecard_service.get_scorecard(journal_db)
    assert resp.rows[0].regime == "unknown"


def test_get_scorecard_net_realized_R_passthrough(journal_db: DatabaseManager) -> None:
    """avg_net_realized_R flows through as the AVG over net rows (A4)."""
    journal_repo.insert_journal_entry(journal_db, _closed("a", realized_R=1.0, net_realized_R=0.8))
    journal_repo.insert_journal_entry(journal_db, _closed("b", realized_R=2.0, net_realized_R=1.6))
    journal_db.commit()
    resp = scorecard_service.get_scorecard(journal_db)
    assert resp.rows[0].avg_realized_R == pytest.approx(1.5)
    assert resp.rows[0].avg_net_realized_R == pytest.approx(1.2)


def test_get_scorecard_net_none_preserved_not_zero(journal_db: DatabaseManager) -> None:
    """A setup with no net rows keeps avg_net_realized_R None (never 0.0) → 'net n/a'."""
    journal_repo.insert_journal_entry(journal_db, _closed("a", realized_R=1.0, net_realized_R=None))
    journal_repo.insert_journal_entry(journal_db, _closed("b", realized_R=2.0, net_realized_R=None))
    journal_db.commit()
    resp = scorecard_service.get_scorecard(journal_db)
    assert resp.rows[0].avg_net_realized_R is None


def test_get_scorecard_query_error_is_empty() -> None:
    """A DB whose query raises yields an empty response, never a 500."""

    class _Boom:
        def execute(self, *_a, **_k):
            raise RuntimeError("db gone")

    resp = scorecard_service.get_scorecard(_Boom())  # type: ignore[arg-type]
    assert resp.rows == []
    assert resp.total_trades == 0
