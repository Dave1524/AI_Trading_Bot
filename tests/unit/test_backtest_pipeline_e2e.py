"""End-to-end backtest pipeline over an engineered V-shape (test plan #6, AC1/5/6/7).

A registered ``hl_v_reversal`` runs through the full pipeline (price-action mode,
no order book) over synthetic candles: it opens on a clean V, the protective stop
resolves intrabar on the next bar, and the closed trade lands in hl_trade_journal
where the existing analysis stack reads it back. Deterministic by construction.
"""

from __future__ import annotations

import os

import pytest

from backtest import reports
from backtest.pipeline_backtester import (
    PipelineBacktester,
    _OpenPosition,
    default_backtest_config,
)
from backtest.run_manifest import BacktestRunError, config_hash
from domain.events import Candle
from domain.types import Side, Timeframe
from storage import backtest_run_repo, hl_fills_repo, journal_repo
from storage.database import DatabaseManager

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
    """110 warmup bars (5m EMAs warm + bullish), a clean V, then a stop-piercing bar."""
    closes = [100.0 + i * 0.5 for i in range(110)]   # steady uptrend → 154.5
    closes += [152.5, 150.5, 148.5]                  # descent into the trough
    closes += [150.5, 152.5, 154.5]                  # impulse out (entry on the last)
    candles = [_candle(i, c, c + 0.4, c - 0.4, c) for i, c in enumerate(closes)]
    # The down bar pierces the V-trough stop intrabar (bar.low well below the stop).
    down_index = len(candles)
    candles.append(_candle(down_index, 154.5, 154.5, 140.0, 142.0))
    return candles


class _StaticSource:
    def __init__(self, candles: list[Candle]) -> None:
        self._candles = candles

    def events(self):
        return iter(self._candles)


def _config() -> dict:
    # vol_atr_percentile high so the relative-spike VOLATILE path never fires —
    # keeps the engineered run deterministically TRENDING/RANGE.
    return {**default_backtest_config(), "vol_atr_percentile": 101.0}


@pytest.fixture
def journal_db() -> DatabaseManager:
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize_journal(db)
    return db


def _run(db: DatabaseManager | None = None) -> tuple[PipelineBacktester, object]:
    bt = PipelineBacktester(config=_config(), capital_usd=10_000.0)
    result = bt.run("hl_v_reversal", _StaticSource(_v_shape_candles()), db=db)
    return bt, result


def test_pipeline_opens_and_closes_one_trade(journal_db: DatabaseManager) -> None:
    bt, result = _run(journal_db)
    assert bt.closed_trades == 1
    assert len(result.equity_curve) == len(_v_shape_candles())


def test_journal_row_has_correct_r_accounting(journal_db: DatabaseManager) -> None:
    _, result = _run(journal_db)
    rows = journal_repo.get_journal_entries(journal_db)
    assert len(rows) == 1
    row = rows[0]
    assert row["setup_id"] == "hl_v_reversal"
    assert row["side"] == "LONG"
    assert row["variant"] == "bt_yahoo"
    assert row["entry_px"] == pytest.approx(154.5)
    # Intrabar stop fill at the V-trough hint stop (AC5: fills at the stop price).
    assert row["exit_reason"] == "stop_hit"
    assert row["exit_px"] == pytest.approx(148.42575)
    assert row["realized_R"] == pytest.approx(-1.0, abs=1e-6)
    # Promotion consumes net R.  Gross R remains intact for MAE/MFE and execution
    # analysis, but it cannot stand in for a fee-bearing outcome.
    entry = result.trade_ledger.iloc[0]
    close = result.trade_ledger.iloc[-1]
    expected_net_r = close["realized_pnl_usd"] / (row["r_unit"] * entry["filled_qty"])
    assert row["net_realized_R"] == pytest.approx(expected_net_r)
    assert row["net_realized_R"] < row["realized_R"]
    assert row["regime"] == "TRENDING"


def test_existing_analysis_stack_consumes_backtest_rows(journal_db: DatabaseManager) -> None:
    _, result = _run(journal_db)

    scorecard = journal_repo.get_scorecard_rows(journal_db, variant="bt_yahoo")
    assert [r["setup_id"] for r in scorecard] == ["hl_v_reversal"]

    expectancy = journal_repo.get_expectancy_by_setup(journal_db)
    assert any(r["setup_id"] == "hl_v_reversal" for r in expectancy)

    metrics = reports.compute_metrics(result)
    assert metrics.win_rate == 0.0  # the single trade was a stop-out
    assert metrics.expectancy < 0.0


def test_backtest_rows_isolated_from_live_variant(journal_db: DatabaseManager) -> None:
    _run(journal_db)
    assert journal_repo.get_scorecard_rows(journal_db, variant="live") == []


def test_two_strategies_same_variant_symbol_do_not_collide(journal_db: DatabaseManager) -> None:
    """Two strategies run under the SAME (variant, symbol) must land distinct rows.

    hl_trade_journal's UNIQUE(trade_id, variant) silently drops (INSERT OR IGNORE)
    a colliding row, so a trade_id keyed only on (symbol, variant, seq) let a second
    strategy's rows overwrite the first's by sequence number. Embedding the setup_id
    in the trade_id keeps them distinct.
    """
    for setup_id in ("hl_v_reversal", "hl_range_reversion"):
        bt = PipelineBacktester(config=_config(), capital_usd=10_000.0, variant="bt_shared")
        bt.run(setup_id, _StaticSource(_v_shape_candles()), db=journal_db)

    rows = journal_repo.get_journal_entries(journal_db)
    setups = {r["setup_id"] for r in rows}
    trade_ids = [r["trade_id"] for r in rows]
    assert {"hl_v_reversal", "hl_range_reversion"} <= setups  # neither run was dropped
    assert len(trade_ids) == len(set(trade_ids))  # every trade_id is unique
    assert all(r["symbol"] == "BTC" for r in rows)  # symbol not mangled by the id parse


def test_rerunning_same_strategy_variant_creates_a_distinct_run(
    journal_db: DatabaseManager,
) -> None:
    """A revised strategy run cannot silently evaluate rows from its earlier replay."""
    first, _ = _run(journal_db)
    second, _ = _run(journal_db)

    rows = journal_repo.get_journal_entries(journal_db)
    assert len(rows) == 2
    assert first.run_id != second.run_id
    assert {row["run_id"] for row in rows} == {first.run_id, second.run_id}
    assert len({row["trade_id"] for row in rows}) == 2


def test_run_is_deterministic() -> None:
    first, first_result = _run()
    second, second_result = _run()
    assert first.closed_trades == second.closed_trades
    assert first.total_r == pytest.approx(second.total_r)
    assert list(first_result.equity_curve) == list(second_result.equity_curve)


# ------------------------------------------------------------------
# P2 — run manifest lifecycle (HL PR-25 slice 1)
# ------------------------------------------------------------------


class _RaisesOnFirstEventSource:
    """Simulates ArchiveDataSource's corrupt-gzip failure: the generator body only
    executes on the first ``next()`` call — the exception surfaces from the
    iteration protocol itself, not from inside ``_on_candle``."""

    def events(self):
        def _gen():
            raise ValueError("corrupt gzip: truncated stream")
            yield  # pragma: no cover — unreachable, makes this a generator function

        return _gen()


class _RaisesAfterCandlesSource:
    """Yields every real candle (so a full trade opens, closes, and its journal
    row commits) then raises once the loop asks for the next event — proving a
    late failure is an exclusion marker, not a rollback."""

    def __init__(self, candles: list[Candle]) -> None:
        self._candles = candles

    def events(self):
        yield from self._candles
        raise RuntimeError("late failure after the trade already committed")


def test_run_creates_completed_manifest_matching_journal(journal_db: DatabaseManager) -> None:
    bt, _ = _run(journal_db)

    record = backtest_run_repo.load_completed(journal_db, bt.run_id)

    assert record.status == "completed"
    assert record.manifest.strategy_id == "hl_v_reversal"
    assert record.manifest.variant == "bt_yahoo"
    assert record.expected_trade_count == bt.closed_trades == 1
    assert record.persisted_trade_count == bt.closed_trades

    rows = journal_repo.get_journal_entries(journal_db)
    matching = [r for r in rows if r["run_id"] == bt.run_id]
    assert len(matching) == bt.closed_trades


def test_source_raising_on_first_event_marks_run_failed_not_dropped(
    journal_db: DatabaseManager,
) -> None:
    bt = PipelineBacktester(config=_config(), capital_usd=10_000.0)

    with pytest.raises(ValueError, match="corrupt gzip"):
        bt.run("hl_v_reversal", _RaisesOnFirstEventSource(), db=journal_db)

    record = backtest_run_repo.load(journal_db, bt.run_id)
    assert record is not None
    assert record.status == "failed"
    assert record.error_summary is not None
    assert "corrupt gzip" in record.error_summary


def test_late_failure_after_trade_commit_leaves_row_and_marks_run_failed(
    journal_db: DatabaseManager,
) -> None:
    bt = PipelineBacktester(config=_config(), capital_usd=10_000.0)

    with pytest.raises(RuntimeError, match="late failure"):
        bt.run("hl_v_reversal", _RaisesAfterCandlesSource(_v_shape_candles()), db=journal_db)

    # The trade committed before the late failure — no rollback.
    rows = journal_repo.get_journal_entries(journal_db)
    matching = [r for r in rows if r["run_id"] == bt.run_id]
    assert len(matching) == 1

    record = backtest_run_repo.load(journal_db, bt.run_id)
    assert record is not None
    assert record.status == "failed"


def test_db_none_returns_result_without_touching_manifest_repo() -> None:
    """Nearly every existing backtest test runs db=None — the manifest path must
    stay gated on ``is not None``, never a truthy check, or this is silently dead
    code on the majority of the suite."""
    bt, result = _run(db=None)
    assert bt.closed_trades == 1
    assert result is not None
    assert len(result.equity_curve) == len(_v_shape_candles())


def test_duck_typed_source_without_provenance_yields_fallback_provenance(
    journal_db: DatabaseManager,
) -> None:
    """``_StaticSource`` implements no ``provenance()`` method — the manifest must
    still get a non-null source/source_params_json via the tolerant fallback
    (locks the seam slice 2 hardens onto the Protocol)."""
    bt, _ = _run(journal_db)

    record = backtest_run_repo.load_completed(journal_db, bt.run_id)

    assert record.manifest.provenance.source == "_StaticSource"
    assert record.manifest.provenance.parameters == {}


def test_rerun_creates_second_completed_manifest_leaving_first_untouched(
    journal_db: DatabaseManager,
) -> None:
    first, _ = _run(journal_db)
    second, _ = _run(journal_db)

    first_record = backtest_run_repo.load_completed(journal_db, first.run_id)
    second_record = backtest_run_repo.load_completed(journal_db, second.run_id)

    assert first_record.manifest.run_id != second_record.manifest.run_id
    assert first_record.status == "completed"
    assert second_record.status == "completed"
    assert first_record.persisted_trade_count == 1
    assert second_record.persisted_trade_count == 1


def test_persisted_count_diverging_from_journal_raises_and_marks_the_run_failed(
    journal_db: DatabaseManager,
) -> None:
    """FIX 1 (PR-25 slice-1 review): ``complete()``'s reconcile is only meaningful
    if ``persisted_trade_count`` is a REAL ``hl_trade_journal`` query, not a mirror
    of the pipeline's own ``_closed_count``. A prior mutation replaced
    ``_persisted_trade_count()``'s SQL ``COUNT(*)`` body with
    ``return self._closed_count`` and all existing tests still passed, because none
    of them ever made the two diverge — comparing a value against itself always
    matches.

    This test forces a REAL divergence: after the trade's journal row has already
    committed (inside ``_build_result``) but before ``_complete_manifest`` runs,
    delete the row straight out of ``hl_trade_journal``. ``expected_trade_count``
    (1, from ``_closed_count``) then no longer matches ``persisted_trade_count``
    (0, from the real query) — proving the reconcile actually inspects the
    journal instead of trusting the pipeline's own bookkeeping.

    FIX 2 (Snag #58): the run must land at 'failed' WITH an ``error_summary``.
    This test previously asserted ``status == 'running'`` — it pinned the defect
    rather than the requirement, because ``_complete_manifest`` sat outside the
    ``try`` and its exception never reached ``_fail_manifest``. Both statuses are
    equally fail-closed to every reader, so nothing unpromotable ever became
    promotable; what was lost was the audit trail on the one failure mode that
    means the journal and the pipeline disagree.
    """
    bt = PipelineBacktester(config=_config(), capital_usd=10_000.0)
    real_build_result = bt._build_result

    def _sabotaged_build_result():
        result = real_build_result()
        journal_db.execute("DELETE FROM hl_trade_journal WHERE run_id = ?", (bt.run_id,))
        journal_db.commit()
        return result

    bt._build_result = _sabotaged_build_result

    with pytest.raises(BacktestRunError):
        bt.run("hl_v_reversal", _StaticSource(_v_shape_candles()), db=journal_db)

    record = backtest_run_repo.load(journal_db, bt.run_id)
    assert record is not None
    assert record.status == "failed"
    assert record.finished_at is not None
    assert record.error_summary is not None
    assert "BacktestRunError" in record.error_summary


def test_manifest_event_count_config_sha_and_code_revision_are_wired(
    journal_db: DatabaseManager,
) -> None:
    """FIX 2 (PR-25 slice-1 review): pin the WIRING between the pipeline and the
    manifest fields — a gutted ``_fold_event`` (body -> ``return``) or a hardcoded
    ``config_sha256``/``code_revision`` must fail these, not just SQLite
    round-trip tests of a literal value.

    The revision leg used to read ``== code_revision()``, re-calling the very
    function that produced the stored value: both sides moved together, so a
    hardcoded revision could NOT fail it — and it shelled out to real git on top.
    It now compares against the value ``tests/unit/conftest.py`` pinned into the
    environment, which the pipeline never sees except through ``code_revision()``.
    ``code_revision()``'s own resolution logic is tested directly, with the git
    seam stubbed, in ``test_backtest_run_manifest.py``.
    """
    candles = _v_shape_candles()
    cfg = _config()
    bt = PipelineBacktester(config=cfg, capital_usd=10_000.0)
    bt.run("hl_v_reversal", _StaticSource(candles), db=journal_db)

    record = backtest_run_repo.load_completed(journal_db, bt.run_id)

    assert record.event_count == len(candles)
    assert record.manifest.config_sha256 == config_hash(cfg)
    assert record.manifest.code_revision == os.environ["HL_CODE_REVISION"]


def _price_stream(base: float, n: int = 20) -> list[Candle]:
    """A monotonic price stream unrelated to ``_v_shape_candles`` — used only to
    prove the event digest is price-sensitive, not to exercise trade logic."""
    return [
        _candle(i, base + i, base + i + 0.2, base + i - 0.2, base + i) for i in range(n)
    ]


def test_price_differing_event_streams_produce_different_event_digest(
    journal_db: DatabaseManager,
) -> None:
    """FIX 2 (PR-25 slice-1 review): the fold is documented as price- and
    symbol-sensitive (``{"type", **event.model_dump()}``) but nothing pinned that
    behaviour — this locks it in so a future change to ``_fold_event`` that
    stops folding real event data is caught."""
    stream_a = _price_stream(100.0)
    stream_b = _price_stream(200.0)

    bt_a = PipelineBacktester(config=_config(), capital_usd=10_000.0)
    bt_a.run("hl_v_reversal", _StaticSource(stream_a), db=journal_db)
    bt_b = PipelineBacktester(config=_config(), capital_usd=10_000.0)
    bt_b.run("hl_v_reversal", _StaticSource(stream_b), db=journal_db)

    record_a = backtest_run_repo.load_completed(journal_db, bt_a.run_id)
    record_b = backtest_run_repo.load_completed(journal_db, bt_b.run_id)

    assert record_a.event_digest is not None
    assert record_b.event_digest is not None
    assert record_a.event_digest != record_b.event_digest


# ------------------------------------------------------------------
# P3 — equity-curve final point + net_pnl_usd (HL PR-25 slice 2)
# ------------------------------------------------------------------


def _v_shape_open_at_end_candles(tail_bars: int = 5) -> list[Candle]:
    """Same V-shape entry as ``_v_shape_candles`` but the impulse-out is followed
    by flat bars instead of a stop-piercing one — the position is still OPEN when
    the data ends (excursion +-0.4 stays far inside both the ~5.6-wide stop
    distance and any target), forcing the ``_flush_open_position`` /
    ``exit_reason="end_of_data"`` path (B1) rather than an intrabar stop/target
    fill."""
    closes = [100.0 + i * 0.5 for i in range(110)]
    closes += [152.5, 150.5, 148.5]
    closes += [150.5, 152.5, 154.5]
    candles = [_candle(i, c, c + 0.4, c - 0.4, c) for i, c in enumerate(closes)]
    tail_index = len(candles)
    for j in range(tail_bars):
        candles.append(_candle(tail_index + j, 154.5, 154.9, 154.1, 154.5))
    return candles


def _fee_bearing_config() -> dict:
    """``_config()`` plus nonzero slippage (default preset back-compats to 0)."""
    return {**_config(), "slippage_bps": 5.0}


def test_backtest_equity_curve_final_point_is_post_flush(
    journal_db: DatabaseManager,
) -> None:
    """B1: a run ending mid-position must close it via ``_flush_open_position``
    AND overwrite the final equity-curve point with the post-close net equity
    (capital + realized_net, no phantom unrealized leg) — not leave the stale
    point ``_on_candle`` appended one line earlier, before the flush ran, which
    still carries the gross unrealized excursion instead of the fee/slippage-
    adjusted close.

    Kills: reverting the ``_flush_open_position`` overwrite (equity leg diverges
    from the ledger by exactly the uncharged exit fee+slippage); appending
    instead of overwriting (``len(equity_curve) == n_candles + 1``).
    """
    candles = _v_shape_open_at_end_candles()
    bt = PipelineBacktester(config=_fee_bearing_config(), capital_usd=10_000.0)
    result = bt.run("hl_v_reversal", _StaticSource(candles), db=journal_db)

    assert bt.closed_trades == 1
    rows = journal_repo.get_journal_entries(journal_db)
    assert len(rows) == 1
    assert rows[0]["exit_reason"] == "end_of_data"

    ledger_delta = float(result.trade_ledger["realized_pnl_usd"].sum())
    equity_delta = float(result.equity_curve.iloc[-1]) - 10_000.0
    # A degenerate zero-cost close would make this assertion pass vacuously —
    # the fee+slippage-bearing config guarantees a genuinely nonzero close.
    assert ledger_delta != 0.0
    assert equity_delta == pytest.approx(ledger_delta, abs=1e-9, rel=0)
    assert len(result.equity_curve) == len(candles)


def test_journal_net_pnl_usd_is_the_close_net(journal_db: DatabaseManager) -> None:
    """P0 four-site template: ``net_pnl_usd`` is the journal's per-trade dollar net
    written directly from ``_close()``'s ``net`` (the ``_realized_net``
    contribution) — NOT re-derived from ``net_realized_R`` (which would blow up
    whenever ``r_distance <= 0``, B8) and NOT the gross excursion.

    Kills: writing gross dollars into the column; writing the R-ratio into the
    dollar column.

    Does NOT kill re-derivation. Every assertion here holds under
    ``net_pnl_usd = net_realized_R * r_distance * initial_size``, because with
    ``r_distance > 0`` that expression reconstructs ``net`` EXACTLY — the ratio
    was itself derived from ``net`` moments earlier, so the round-trip is
    lossless and the mutated value is numerically identical to the true one. No
    assertion over a correct value can detect it. The re-derivation bug is only
    observable where the round-trip breaks, i.e. ``r_distance <= 0``:
    ``test_net_pnl_usd_survives_zero_r_distance`` below is what pins it.
    """
    config = _fee_bearing_config()
    bt = PipelineBacktester(config=config, capital_usd=10_000.0)
    result = bt.run("hl_v_reversal", _StaticSource(_v_shape_candles()), db=journal_db)

    rows = journal_repo.get_journal_entries(journal_db)
    assert len(rows) == 1
    row = rows[0]
    entry = result.trade_ledger.iloc[0]
    close = result.trade_ledger.iloc[-1]
    size = float(entry["filled_qty"])

    assert row["net_pnl_usd"] == pytest.approx(float(close["realized_pnl_usd"]))
    assert row["net_pnl_usd"] == pytest.approx(
        row["net_realized_R"] * row["r_unit"] * size
    )

    if row["side"] == "LONG":
        gross = (row["exit_px"] - row["entry_px"]) * size
    else:
        gross = (row["entry_px"] - row["exit_px"]) * size
    fee_frac = float(config["taker_fee_bps"]) / 10_000.0
    slip_frac = float(config["slippage_bps"]) / 10_000.0
    total_cost = (row["entry_px"] + row["exit_px"]) * size * (fee_frac + slip_frac)
    assert gross - row["net_pnl_usd"] == pytest.approx(total_cost, abs=1e-6, rel=0)


def test_net_pnl_usd_survives_zero_r_distance(journal_db: DatabaseManager) -> None:
    """B8: ``r_distance <= 0`` forces ``net_realized_R = 0.0`` while the dollar net
    stays genuinely nonzero — the one place the two net columns legitimately
    disagree, and the only place a re-derivation bug is observable.

    Kills: ``net_pnl_usd = net_realized_R * r_distance * initial_size``. Under
    that mutation the dollar column silently zeroes here while the trade really
    did lose money, which is precisely the corruption B8 says must stay
    DETECTABLE (``net_pnl_usd != 0 AND net_realized_R = 0.0``).

    Injects the position directly: ``r_distance`` comes from the stop plan's
    ``stop_distance``, which no registered strategy can be coaxed into emitting
    as zero, so there is no end-to-end route to this branch.
    """
    config = _fee_bearing_config()
    fee_frac = float(config["taker_fee_bps"]) / 10_000.0
    slip_frac = float(config["slippage_bps"]) / 10_000.0
    entry_px, exit_px, size = 100.0, 110.0, 1.0

    bt = PipelineBacktester(config=config, capital_usd=10_000.0)
    bt._reset("hl_v_reversal", journal_db)
    bt._pos = _OpenPosition(
        trade_id=f"BTC-degenerate-{bt._variant}-0",
        symbol="BTC",
        side=Side.LONG,
        setup_id="hl_v_reversal",
        entry_px=entry_px,
        entry_ts_ms=BASE_TS,
        size=size,
        initial_stop_px=entry_px,
        r_distance=0.0,
        stop_px=entry_px,
        stop_reason="degenerate",
        target_px=None,
        regime="ranging",
        risk_pct=0.3,
        entry_fee=entry_px * size * fee_frac,
        entry_slippage=entry_px * size * slip_frac,
        breakeven_enabled=False,
        breakeven_at_r=0.0,
        trail=None,
        initial_size=size,
    )
    bt._close(exit_px, "end_of_data", BASE_TS + 60_000)

    rows = journal_repo.get_journal_entries(journal_db)
    assert len(rows) == 1
    row = rows[0]

    expected_net = (
        (exit_px - entry_px) * size
        - (entry_px + exit_px) * size * (fee_frac + slip_frac)
    )
    assert expected_net != 0.0
    assert row["net_realized_R"] == 0.0
    assert row["net_pnl_usd"] == pytest.approx(expected_net, abs=1e-9, rel=0)
