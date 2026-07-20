"""Bar interval as a DERIVED FACT, not a typed label (HL PR-28 / Snag #57).

PR-25's thesis is that provenance must be *a consequence of the run, not a label
the caller attaches* (``promotion_gate.evaluate_gate``). That was true for
``variant``/``run_id`` and false for interval in four places, which this module
pins:

1. The strategy's REGISTERED cadence was never checked — ``hl_range_reversion``
   registers ``1d`` and ``--source archive`` defaults to ``1m``; the mismatch ran
   silently and manufactured a 97% win rate.
2. The DATA's real spacing is independent of the declared string (OHLC sources
   stamp uniform 60_000 ms regardless of ``--interval``).
3. Funding pro-ration divided by the DECLARED interval — declaring ``1d`` against
   60 s bars over-accrued 1440x. Covered in ``test_backtest_funding``.
4. The gate's ``--bar-interval`` was a fourth, operator-typed copy checked against
   nothing, though the manifest already stored the truth.

The distinction this file draws throughout: the DECLARED interval is a label the
run recorded (it rides along, read off the manifest — never re-typed downstream),
while the OBSERVED spacing is measured from the event stream and is what any
arithmetic uses. Deriving *spacing* is in scope; making bt-row timestamps
calendar-real is NOT (trap #1b stays open by design — see
``test_derived_spacing_leaves_bt_row_timestamps_synthetic``).
"""

from __future__ import annotations

import pytest

from backtest import run_metrics
from backtest.pipeline_backtester import PipelineBacktester, default_backtest_config
from backtest.run_manifest import EXECUTION_MODEL_VERSION
from domain.events import Candle
from domain.types import Timeframe
from research.promotion_gate import PromotionGateError, evaluate_gate
from storage import backtest_run_repo, hl_fills_repo
from storage.database import DatabaseManager

BASE_TS = 60_000
_OBSERVED_SPACING_MS = 60_000


def _candle(i: int, o: float, h: float, low: float, c: float, *, spacing_ms: int = 60_000) -> Candle:
    return Candle(
        exchange_ts=BASE_TS + i * spacing_ms,
        market="BTC",
        timeframe=Timeframe.M1,
        open=o,
        high=h,
        low=low,
        close=c,
        volume=10.0,
        trades=0,
    )


def _v_shape_candles(spacing_ms: int = 60_000) -> list[Candle]:
    """Warmup uptrend → a V (LONG entry) → an intrabar stop_hit that closes it."""
    closes = [100.0 + i * 0.5 for i in range(110)]
    closes += [152.5, 150.5, 148.5]
    closes += [150.5, 152.5, 154.5]
    candles = [
        _candle(i, c, c + 0.4, c - 0.4, c, spacing_ms=spacing_ms)
        for i, c in enumerate(closes)
    ]
    candles.append(
        _candle(len(candles), 154.5, 154.5, 140.0, 142.0, spacing_ms=spacing_ms)
    )
    return candles


class _StaticSource:
    def __init__(self, candles: list[Candle]) -> None:
        self._candles = candles

    def events(self):
        return iter(self._candles)


def _config(bar_interval: str) -> dict:
    return {
        **default_backtest_config(bar_interval=bar_interval),
        "vol_atr_percentile": 101.0,
    }


@pytest.fixture
def journal_db(tmp_path) -> DatabaseManager:
    db = DatabaseManager(str(tmp_path / "interval.db"))
    hl_fills_repo.initialize_journal(db)
    return db


def _run(journal_db: DatabaseManager, bar_interval: str, spacing_ms: int = 60_000):
    """One completed run declaring ``bar_interval`` over ``spacing_ms``-spaced bars."""
    bt = PipelineBacktester(config=_config(bar_interval), capital_usd=10_000.0)
    bt.run("hl_v_reversal", _StaticSource(_v_shape_candles(spacing_ms)), db=journal_db)
    return bt


# ------------------------------------------------------------------
# AC1 — the declared interval rides on the metrics, read off the manifest
# ------------------------------------------------------------------


@pytest.mark.parametrize("declared", ["1m", "1d"])
def test_metrics_carry_the_runs_declared_bar_interval(declared, journal_db) -> None:
    """``bar_interval`` is read back off the completed manifest, not re-typed.

    The manifest already stored the truth in ``config_json`` (and hashed it into
    ``config_sha256``); before PR-28 no reader ever looked, so the gate took the
    operator's word instead. Same treatment as ``variant``/``run_id``.
    """
    bt = _run(journal_db, declared)

    metrics = run_metrics.load_completed_run_metrics(
        journal_db, bt.run_id, require_clean_revision=False
    )

    assert metrics.bar_interval == declared


def test_metrics_carry_observed_spacing_independent_of_the_declaration(journal_db) -> None:
    """Declaring 1d over 60 s bars records the DECLARED label and the OBSERVED 60 s.

    The two facts are deliberately kept apart rather than reconciled into one
    number: the label is what the run claimed, the spacing is what its event
    stream actually did. Collapsing them is how the 1440x funding bug happened.
    """
    bt = _run(journal_db, "1d")

    metrics = run_metrics.load_completed_run_metrics(
        journal_db, bt.run_id, require_clean_revision=False
    )

    assert metrics.bar_interval == "1d"
    assert metrics.observed_bar_ms == _OBSERVED_SPACING_MS


def test_observed_spacing_tracks_a_genuinely_slower_stream(journal_db) -> None:
    """The spacing is MEASURED — a 1 h-spaced stream reports 1 h, not the preset.

    Guards the mutant that hardcodes the synthetic 60_000 ms constant instead of
    reading the stream (which would pass every other test in this file, since
    every other fixture happens to be 1m-spaced).
    """
    bt = _run(journal_db, "1d", spacing_ms=3_600_000)

    metrics = run_metrics.load_completed_run_metrics(
        journal_db, bt.run_id, require_clean_revision=False
    )

    assert metrics.observed_bar_ms == 3_600_000


# ------------------------------------------------------------------
# AC2 — mean_bars_held is derived, never invented
# ------------------------------------------------------------------


def test_mean_bars_held_is_derived_from_the_journal(journal_db) -> None:
    """Derived as (exit_ts - entry_ts) / OBSERVED spacing — a count of BARS.

    Dividing by the DECLARED interval instead is the trap: a 1d-declared run over
    60 s bars would score every hold at ~0.0007 bars, collapse to the
    ``max(1.0, ...)`` floor in ``trades_per_year``, and silently report the
    fallback as if it were a measurement.
    """
    bt = _run(journal_db, "1d")

    metrics = run_metrics.load_completed_run_metrics(
        journal_db, bt.run_id, require_clean_revision=False
    )

    assert metrics.n_trades > 0
    assert metrics.mean_bars_held is not None
    assert metrics.mean_bars_held >= 1.0


def test_mean_bars_held_matches_a_hand_computed_hold(journal_db) -> None:
    """Pin the arithmetic against the journal's own timestamps, not a re-derivation.

    ``a == f(b)`` where ``b`` came from ``a`` pins nothing, so the expected value
    is rebuilt from the raw entry/exit columns rather than from the same helper
    the implementation calls.
    """
    bt = _run(journal_db, "1d")
    rows = journal_db.execute(
        "SELECT entry_ts_ms, exit_ts_ms FROM hl_trade_journal WHERE run_id = ?",
        (bt.run_id,),
    ).fetchall()
    expected = sum(
        (int(r["exit_ts_ms"]) - int(r["entry_ts_ms"])) / _OBSERVED_SPACING_MS for r in rows
    ) / len(rows)

    metrics = run_metrics.load_completed_run_metrics(
        journal_db, bt.run_id, require_clean_revision=False
    )

    assert metrics.mean_bars_held == pytest.approx(expected)


def test_zero_trade_run_has_no_mean_bars_held(journal_db) -> None:
    """No trades → None, never a silent 0.0 or 1.0 standing in for a measurement."""
    bt = PipelineBacktester(config=_config("1d"), capital_usd=10_000.0)
    flat = [_candle(i, 100.0, 100.2, 99.8, 100.0) for i in range(40)]
    bt.run("hl_v_reversal", _StaticSource(flat), db=journal_db)

    metrics = run_metrics.load_completed_run_metrics(
        journal_db, bt.run_id, require_clean_revision=False
    )

    assert metrics.n_trades == 0
    assert metrics.mean_bars_held is None


# ------------------------------------------------------------------
# AC1 — the gate consumes the run's own facts, and REFUSES a contradiction
# ------------------------------------------------------------------


def _gate(metrics, **overrides):
    kwargs = {"n_trials": 3, "trial_sharpes": [0.4, 0.5, 0.6]}
    kwargs.update(overrides)
    return evaluate_gate(metrics, **kwargs)


def test_gate_reads_the_interval_off_the_run(journal_db) -> None:
    """No ``bar_interval`` argument needed — the run already knows its own cadence."""
    bt = _run(journal_db, "1d")
    metrics = run_metrics.load_completed_run_metrics(
        journal_db, bt.run_id, require_clean_revision=False
    )

    report = _gate(metrics)

    assert report.bar_interval == "1d"


def test_gate_refuses_an_interval_contradicting_the_run(journal_db) -> None:
    """A surviving flag must REFUSE on mismatch, never warn and proceed.

    Understating cadence LOWERS the DSR hurdle (measured 0.375 claiming 1m vs
    0.426 at the true 1d), so a mismatch is the promotion-easier direction — the
    one place a warning is worst.
    """
    bt = _run(journal_db, "1d")
    metrics = run_metrics.load_completed_run_metrics(
        journal_db, bt.run_id, require_clean_revision=False
    )

    with pytest.raises(PromotionGateError, match="bar_interval"):
        _gate(metrics, bar_interval="1m")


def test_gate_accepts_an_interval_that_agrees_with_the_run(journal_db) -> None:
    """The assertion form is allowed — it just cannot disagree."""
    bt = _run(journal_db, "1d")
    metrics = run_metrics.load_completed_run_metrics(
        journal_db, bt.run_id, require_clean_revision=False
    )

    report = _gate(metrics, bar_interval="1d")

    assert report.bar_interval == "1d"


def test_gate_report_records_the_holding_period_it_used(journal_db) -> None:
    """The verdict states which holding period produced it (AC2's audit half)."""
    bt = _run(journal_db, "1d")
    metrics = run_metrics.load_completed_run_metrics(
        journal_db, bt.run_id, require_clean_revision=False
    )

    report = _gate(metrics)

    assert report.mean_bars_held == pytest.approx(metrics.mean_bars_held)
    assert report.to_dict()["mean_bars_held"] == pytest.approx(metrics.mean_bars_held)


# ------------------------------------------------------------------
# AC6 — deriving spacing must NOT quietly close trap #1b
# ------------------------------------------------------------------


def test_derived_spacing_leaves_bt_row_timestamps_synthetic(journal_db) -> None:
    """bt-row timestamps stay synthetic — spacing is derived, calendar time is not.

    A 1d-declared run still stamps its journal rows 60 s apart. That remains a
    known-open item (#1b); this test exists so a future change that makes
    timestamps calendar-real cannot land silently under PR-28's banner.
    """
    bt = _run(journal_db, "1d")
    rows = journal_db.execute(
        "SELECT entry_ts_ms, exit_ts_ms FROM hl_trade_journal WHERE run_id = ? "
        "ORDER BY exit_ts_ms ASC",
        (bt.run_id,),
    ).fetchall()

    span_ms = int(rows[-1]["exit_ts_ms"]) - int(rows[0]["entry_ts_ms"])

    assert span_ms < 86_400_000  # a "1d" run that spans well under one real day


# ------------------------------------------------------------------
# The manifest is the single owner — nothing downstream re-types the interval
# ------------------------------------------------------------------


def test_completed_manifest_records_the_observed_spacing(journal_db) -> None:
    """``observed_bar_ms`` is a completion-time fact, like event_count/flags.

    Recorded once, by the only component that watched the stream. Every reader
    downstream gets it from here rather than measuring again (or guessing).
    """
    bt = _run(journal_db, "1d")

    record = backtest_run_repo.load_completed(journal_db, bt.run_id)

    assert record.status == "completed"
    assert record.observed_bar_ms == _OBSERVED_SPACING_MS
    assert record.manifest.config["bar_interval"] == "1d"
    assert record.manifest.execution_model_version == EXECUTION_MODEL_VERSION
