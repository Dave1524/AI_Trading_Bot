"""Unit tests for scripts/run_backtest.py's ``_print_summary`` (HL PR-25 slice 2 / P3,
disposition site 5): relabels the one truly-gross field (``total_r``) clearly, adds the
B-DIRTY warning line, and reconciles the DB-side ``run_metrics`` service against the
in-process simulator before printing — the one place the two worlds meet.
"""

from __future__ import annotations

import argparse
import os
import sys

import pytest

# Ensure scripts/ is importable as a module (mirrors test_tier0_screen.py's pattern).
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _REPO_ROOT)

from scripts import run_backtest as rb_mod  # noqa: E402

from backtest.pipeline_backtester import PipelineBacktester, default_backtest_config  # noqa: E402
from domain.events import Candle  # noqa: E402
from domain.types import Timeframe  # noqa: E402
from storage import hl_fills_repo  # noqa: E402
from storage.database import DatabaseManager  # noqa: E402

BASE_TS = 60_000


def _candle(i: int, o: float, h: float, low: float, c: float) -> Candle:
    return Candle(
        exchange_ts=BASE_TS + i * 60_000,
        market="BTC",
        timeframe=Timeframe.M1,
        open=o,
        high=h,
        low=low,
        close=c,
        volume=10.0,
        trades=0,
    )


def _v_shape_candles() -> list[Candle]:
    closes = [100.0 + i * 0.5 for i in range(110)]
    closes += [152.5, 150.5, 148.5]
    closes += [150.5, 152.5, 154.5]
    candles = [_candle(i, c, c + 0.4, c - 0.4, c) for i, c in enumerate(closes)]
    down_index = len(candles)
    candles.append(_candle(down_index, 154.5, 154.5, 140.0, 142.0))
    return candles


class _StaticSource:
    def __init__(self, candles: list[Candle]) -> None:
        self._candles = candles

    def events(self):
        return iter(self._candles)


def _args(**overrides) -> argparse.Namespace:
    base = dict(
        strategy="hl_v_reversal",
        source="yahoo",
        symbols="BTC-USD",
        start="2020-01-01",
        end="2020-01-02",
        interval="1d",
        data_dir="data/raw",
        capital=10_000.0,
        taker_fee_bps=None,
        slippage_bps=5.0,
        variant=None,
        gates_off=False,
        exit_style="ratchet",
        db="data/hl_trading.db",
        report=False,
    )
    base.update(overrides)
    return argparse.Namespace(**base)


@pytest.fixture
def journal_db(tmp_path) -> DatabaseManager:
    db = DatabaseManager(str(tmp_path / "rb_summary.db"))
    hl_fills_repo.initialize_journal(db)
    return db


def test_print_summary_relabels_total_r_and_reconciles(
    journal_db: DatabaseManager, capsys
) -> None:
    config = {**default_backtest_config(), "vol_atr_percentile": 101.0, "slippage_bps": 5.0}
    bt = PipelineBacktester(config=config, capital_usd=10_000.0, variant="bt_yahoo")
    result = bt.run("hl_v_reversal", _StaticSource(_v_shape_candles()), db=journal_db)

    rb_mod._print_summary(_args(), "1d", "bt_yahoo", bt, result, journal_db)

    out = capsys.readouterr().out
    # total_r must be labelled GROSS/observational, never printed as a bare "total R:"
    # under the net headers (win rate / expectancy / net P&L) with no qualifier.
    assert "total R (GROSS" in out
    assert "NOT the promotion series" in out
    assert f"run_id={bt.run_id}" in out
    assert "net P&L:" in out


def test_print_summary_shows_dirty_line_for_unclean_revision(
    journal_db: DatabaseManager, capsys, monkeypatch
) -> None:
    """B-DIRTY warning line: run_backtest.py passes ``require_clean_revision=False``
    and warns instead of refusing.

    The revision is pinned via ``HL_CODE_REVISION`` rather than relying on the
    worktree being dirty. An earlier version of this test depended on real
    ``git status`` output, which made it pass only while the tree had uncommitted
    changes — green during development, red on any clean checkout, and (worse)
    green again under any source mutation, since mutating dirties the tree.
    A test whose result depends on VCS state cannot pin behaviour."""
    monkeypatch.setenv("HL_CODE_REVISION", "deadbee-dirty")
    config = {**default_backtest_config(), "vol_atr_percentile": 101.0, "slippage_bps": 5.0}
    bt = PipelineBacktester(config=config, capital_usd=10_000.0, variant="bt_yahoo")
    result = bt.run("hl_v_reversal", _StaticSource(_v_shape_candles()), db=journal_db)

    rb_mod._print_summary(_args(), "1d", "bt_yahoo", bt, result, journal_db)

    out = capsys.readouterr().out
    assert "DIRTY, not promotable" in out


def test_print_summary_omits_dirty_line_for_clean_revision(
    journal_db: DatabaseManager, capsys, monkeypatch
) -> None:
    """The negative half — without it, unconditionally printing the DIRTY banner
    on every run would pass the positive test above while making the warning
    meaningless."""
    monkeypatch.setenv("HL_CODE_REVISION", "deadbee")
    config = {**default_backtest_config(), "vol_atr_percentile": 101.0, "slippage_bps": 5.0}
    bt = PipelineBacktester(config=config, capital_usd=10_000.0, variant="bt_yahoo")
    result = bt.run("hl_v_reversal", _StaticSource(_v_shape_candles()), db=journal_db)

    rb_mod._print_summary(_args(), "1d", "bt_yahoo", bt, result, journal_db)

    out = capsys.readouterr().out
    assert "DIRTY, not promotable" not in out


def test_print_summary_raises_on_reconciliation_mismatch(
    journal_db: DatabaseManager, monkeypatch
) -> None:
    """If the two independent legs ever disagreed, this is where it would surface —
    pins that run_backtest.py actually calls reconcile() rather than only computing
    its own ad hoc net_pnl."""
    config = {**default_backtest_config(), "vol_atr_percentile": 101.0, "slippage_bps": 5.0}
    bt = PipelineBacktester(config=config, capital_usd=10_000.0, variant="bt_yahoo")
    result = bt.run("hl_v_reversal", _StaticSource(_v_shape_candles()), db=journal_db)

    # Corrupt the caller's own capital_usd leg so it disagrees with the DB leg.
    args = _args(capital=10_000.0)
    monkeypatch.setattr(args, "capital", 10_000.0 + 1.0)

    with pytest.raises(rb_mod.run_metrics.RunMetricsError):
        rb_mod._print_summary(args, "1d", "bt_yahoo", bt, result, journal_db)
