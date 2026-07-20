"""Backtest-level multi-rung ladder + exit_style tests (fix-hl-backtest-ratchet-exit-style).

Drives ``PipelineBacktester._manage_open``/``_manage_ladder`` directly against a
hand-crafted ``_OpenPosition`` (same white-box pattern as
``tests/unit/test_hl_runner_trail.py`` for the live executor) so rung fills,
ratchet/frozen stop management, and journal ``n_exits`` are exercised with
exact, deterministic bars — no strategy/regime pipeline involved.

Round numbers mirror ``test_hl_executor_tranches``/``test_hl_stop_ratchet``:
entry 50_000, stop 49_850 (1R = 150), TP1 50_300, TP2 50_600, initial size 0.01.
Zero-cost config (fee/slippage 0) keeps PnL assertions exact.
"""

from __future__ import annotations

import pytest

from backtest.pipeline_backtester import (
    PipelineBacktester,
    _OpenPosition,
    default_archive_config,
    default_backtest_config,
)
from domain.events import Candle
from domain.types import Side, Timeframe
from exits.default_management_profiles import DEFAULT_MANAGEMENT_PROFILES
from exits.management_profile import resolve_management_profile
from storage import hl_fills_repo, journal_repo
from storage.database import DatabaseManager

ENTRY = 50_000.0
STOP = 49_850.0
R_DIST = 150.0
TP1 = 50_300.0
TP2 = 50_600.0
SIZE = 0.01


def _candle(i: int, o: float, h: float, low: float, c: float) -> Candle:
    return Candle(
        exchange_ts=60_000 + i * 60_000,
        market="BTC",
        timeframe=Timeframe.M1,
        open=o,
        high=h,
        low=low,
        close=c,
        volume=10.0,
        trades=0,
    )


def _bt(*, exit_style: str = "ratchet", chandelier_period: int = 3, db=None) -> PipelineBacktester:
    config = {
        **default_backtest_config(),
        "exit_style": exit_style,
        "chandelier_period": chandelier_period,
        "taker_fee_bps": 0.0,
        "slippage_bps": 0.0,
    }
    bt = PipelineBacktester(config=config, capital_usd=10_000.0, variant="test_ratchet")
    bt._reset("hl_v_reversal", db)
    return bt


def _ladder_pos(
    *,
    exit_style: str = "ratchet",
    stop_px: float = STOP,
    stop_reason: str = "stop_hit",
    tranches_filled: int = 0,
    size: float = SIZE,
    closed_size: float = 0.0,
    closed_notional: float = 0.0,
    tp_fractions: tuple[float, ...] = (0.4, 0.4),
) -> _OpenPosition:
    return _OpenPosition(
        trade_id="BTC-test-1",
        symbol="BTC",
        side=Side.LONG,
        setup_id="hl_v_reversal",
        entry_px=ENTRY,
        entry_ts_ms=0,
        size=size,
        initial_stop_px=STOP,
        r_distance=R_DIST,
        stop_px=stop_px,
        stop_reason=stop_reason,
        target_px=TP1,
        regime="RANGE",
        risk_pct=0.01,
        entry_fee=0.0,
        entry_slippage=0.0,
        breakeven_enabled=False,
        breakeven_at_r=1.0,
        trail=None,
        initial_size=SIZE,
        tp_targets_px=(TP1, TP2),
        tp_fractions=tp_fractions,
        tranches_filled=tranches_filled,
        closed_size=closed_size,
        closed_notional=closed_notional,
        exit_style=exit_style,
    )


class TestGapFill:
    def test_gap_through_two_rungs_banks_both_at_own_prices(self):
        # The LOW stays above the level the second ratchet installs (TP1), so
        # this remains a test of R2 — each rung banks at its own price — alone.
        # It ran on a 49_900 low until v2: beneath the post-TP1 stop at entry,
        # which R5 now closes inside this same bar. That case moved to
        # test_backtest_intrabar_stop_moves; leaving it here would have made
        # this test's real subject the intrabar policy rather than the gap.
        bt = _bt()
        bt._pos = _ladder_pos()
        bt._manage_open(_candle(0, 50_350.0, 50_700.0, 50_320.0, 50_700.0), {"atr_1m": 100.0})

        pos = bt._pos
        assert pos is not None
        assert pos.tranches_filled == 2
        assert pos.size == pytest.approx(0.002)
        assert pos.closed_size == pytest.approx(0.008)
        assert bt._realized_net == pytest.approx(0.004 * 300.0 + 0.004 * 600.0)
        # ratchet after TP1 -> entry, then after TP2 -> TP1, both within the SAME bar.
        assert pos.stop_px == pytest.approx(TP1)
        assert pos.stop_reason == "ratchet_stop"


class TestRatchetStyle:
    def test_tp1_fill_ratchets_to_entry_and_holds_between_fills(self):
        # Low above entry: the subject is that the ratchet HOLDS across later
        # bars, not whether the bar that installed it also breached it (R5).
        bt = _bt()
        bt._pos = _ladder_pos()
        bt._manage_open(_candle(0, 50_100.0, TP1, 50_050.0, TP1), {"atr_1m": 100.0})

        pos = bt._pos
        assert pos.tranches_filled == 1
        assert pos.stop_px == pytest.approx(ENTRY)
        assert pos.stop_reason == "ratchet_stop"

        for i, mark in enumerate((50_400.0, 50_500.0, 50_590.0), start=1):
            bt._manage_open(_candle(i, mark, mark + 5.0, mark - 5.0, mark), {"atr_1m": 100.0})
            assert bt._pos.stop_px == pytest.approx(ENTRY)
            assert bt._pos.tranches_filled == 1

    def test_no_runner_policy_closes_full_at_last_rung_blended(self):
        bt = _bt()
        bt._pos = _ladder_pos(tp_fractions=(0.5, 0.5))
        bt._manage_open(_candle(0, 50_100.0, TP1, 50_050.0, TP1), {"atr_1m": 100.0})
        assert bt._pos.size == pytest.approx(0.005)
        assert bt._pos.tranches_filled == 1

        bt._manage_open(_candle(1, TP1, TP2, TP1, TP2), {"atr_1m": 100.0})
        assert bt._pos is None
        assert bt._closed_count == 1
        assert bt._realized_net == pytest.approx(0.005 * 300.0 + 0.005 * 600.0)

    def test_chandelier_trails_runner_once_ladder_exhausted(self):
        bt = _bt(chandelier_period=1)
        bt._pos = _ladder_pos(
            tranches_filled=2,
            size=0.002,
            closed_size=0.008,
            closed_notional=0.004 * TP1 + 0.004 * TP2,
            stop_px=TP1,
            stop_reason="ratchet_stop",
        )
        bt._manage_open(_candle(0, 50_900.0, 51_000.0, 50_800.0, 50_900.0), {"atr_1m": 100.0})

        pos = bt._pos
        assert pos is not None
        assert pos.stop_px == pytest.approx(50_700.0)  # 51_000 - 3*100
        assert pos.stop_reason == "runner_trail_stop"
        assert pos.runner_trailing is True

    def test_runner_stop_out_after_trail_is_runner_trail_stop(self):
        bt = _bt(chandelier_period=1)
        bt._pos = _ladder_pos(
            tranches_filled=2,
            size=0.002,
            closed_size=0.008,
            closed_notional=0.004 * TP1 + 0.004 * TP2,
            stop_px=TP1,
            stop_reason="ratchet_stop",
        )
        bt._manage_open(_candle(0, 50_900.0, 51_000.0, 50_800.0, 50_900.0), {"atr_1m": 100.0})
        assert bt._pos.stop_px == pytest.approx(50_700.0)

        bt._manage_open(_candle(1, 50_900.0, 50_950.0, 50_600.0, 50_650.0), {"atr_1m": 100.0})
        assert bt._pos is None
        assert bt._closed_count == 1


class TestFrozenStyle:
    def test_frozen_style_never_moves_stop_through_fills_and_runner(self):
        bt = _bt(exit_style="frozen", chandelier_period=1)
        bt._pos = _ladder_pos(exit_style="frozen")
        bt._manage_open(_candle(0, 50_000.0, 50_700.0, 49_900.0, 50_700.0), {"atr_1m": 100.0})

        pos = bt._pos
        assert pos is not None
        assert pos.tranches_filled == 2
        assert pos.stop_px == pytest.approx(STOP)
        assert pos.stop_reason == "stop_hit"

        bt._manage_open(_candle(1, 50_900.0, 51_000.0, 50_800.0, 50_900.0), {"atr_1m": 100.0})
        pos = bt._pos
        assert pos is not None
        assert pos.stop_px == pytest.approx(STOP)
        assert pos.runner_trailing is False

    def test_frozen_style_closes_only_via_original_stop(self):
        bt = _bt(exit_style="frozen")
        bt._pos = _ladder_pos(
            exit_style="frozen",
            tranches_filled=2,
            size=0.002,
            closed_size=0.008,
            closed_notional=0.004 * TP1 + 0.004 * TP2,
            stop_px=STOP,
            stop_reason="stop_hit",
        )
        bt._manage_open(_candle(0, 49_900.0, 49_950.0, 49_800.0, 49_900.0), {"atr_1m": 100.0})

        assert bt._pos is None
        assert bt._closed_count == 1


class TestJournalNExits:
    def test_journal_row_carries_correct_n_exits(self):
        db = DatabaseManager(":memory:")
        hl_fills_repo.initialize_journal(db)
        bt = _bt(db=db)
        bt._pos = _ladder_pos()

        # Each rung's bar keeps its LOW above the stop that rung installs, so the
        # subject stays n_exits across three bars rather than R5's intrabar
        # close. Bar 0 held a 49_900 low (below the post-TP1 stop at entry) and
        # bar 1 a TP1-50 low (below the post-TP2 stop at TP1) — both now exit
        # inside their own bar, which is what test_backtest_intrabar_stop_moves
        # covers deliberately.
        bt._manage_open(_candle(0, 50_100.0, TP1, 50_050.0, TP1), {"atr_1m": 100.0})
        bt._manage_open(_candle(1, 50_350.0, TP2, 50_320.0, TP2), {"atr_1m": 100.0})
        assert bt._pos.tranches_filled == 2
        assert bt._pos.stop_px == pytest.approx(TP1)

        bt._manage_open(_candle(2, TP2, TP2, TP1 - 100.0, TP1 - 100.0), {"atr_1m": 100.0})

        assert bt._pos is None
        rows = journal_repo.get_journal_entries(db)
        assert len(rows) == 1
        row = rows[0]
        assert row["n_exits"] == 3
        assert row["exit_reason"] == "ratchet_stop"


class TestManagementProfileParity:
    """fix-hl-backtest-ratchet-exit-style-parity.

    ``--exit-style`` only branches once a tp_split ladder is attached to a
    position (``_manage_ladder`` is a no-op with no ladder). That ladder comes
    from ``resolve_management_profile(config, setup_id)``, which reads
    ``config["management_profiles"]`` — the same dict run_hl.py wires up live.
    If the harness preset omits it, ratchet vs. frozen silently replay as
    identical single-target trades: a CLI smoke test would show byte-identical
    output for both exit styles, with zero ratchet_stop/runner_trail_stop
    exits in either variant, and never surface the discrepancy.
    """

    def test_backtest_config_carries_the_live_management_profiles(self):
        assert default_backtest_config()["management_profiles"] is DEFAULT_MANAGEMENT_PROFILES
        assert default_archive_config()["management_profiles"] is DEFAULT_MANAGEMENT_PROFILES

    def test_a_laddered_strategy_resolves_a_real_tp_split_in_the_harness(self):
        profile = resolve_management_profile(default_archive_config(), "hl_mean_reversion")
        assert profile is not None
        assert profile.stop_style == "ratchet"
        assert profile.tp_split is not None
