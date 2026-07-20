"""``backtest.run_metrics`` — the one run-scoped metrics reader (HL PR-25 slice 2 / P3).

T3 (KEYSTONE): three INDEPENDENT producers — the service's own ``net_pnl_usd``
(Σ journal), the in-process simulator's own equity delta
(``equity_curve.iloc[-1] - capital``), and the trade ledger's own sum
(``trade_ledger.realized_pnl_usd.sum()``) — must be pairwise equal on their
DELTAS, not raw equities (a later tolerance-loosening on equities alone could
hide a real divergence; comparing deltas keeps the assertion honest). T4
extends the same identity across a >=2-tranche ladder ending mid-runner. The
remaining tests pin every refusal condition in the brief's table,
``resolve_completed_run_id``'s 0/1/>1 branches, and the ``(exit_ts_ms, id)``
tie-break order (B2).
"""

from __future__ import annotations

import sqlite3

import pytest

from backtest import run_metrics
from backtest.journal_bridge import DEFAULT_BACKTEST_VARIANT, record_backtest_trade
from backtest.pipeline_backtester import PipelineBacktester, _OpenPosition, default_backtest_config
from backtest.run_manifest import (
    BacktestRunManifest,
    BacktestSourceProvenance,
    RunNotCompletedError,
    config_hash,
)
from domain.events import Candle
from domain.types import Side, Timeframe
from exits.trade_journal import ClosedTrade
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
    """Ends with an intrabar stop_hit — position CLOSED before data ends."""
    closes = [100.0 + i * 0.5 for i in range(110)]
    closes += [152.5, 150.5, 148.5]
    closes += [150.5, 152.5, 154.5]
    candles = [_candle(i, c, c + 0.4, c - 0.4, c) for i, c in enumerate(closes)]
    down_index = len(candles)
    candles.append(_candle(down_index, 154.5, 154.5, 140.0, 142.0))
    return candles


def _v_shape_open_at_end_candles(tail_bars: int = 5) -> list[Candle]:
    """Same entry, but flat tail bars — position still OPEN when data ends."""
    closes = [100.0 + i * 0.5 for i in range(110)]
    closes += [152.5, 150.5, 148.5]
    closes += [150.5, 152.5, 154.5]
    candles = [_candle(i, c, c + 0.4, c - 0.4, c) for i, c in enumerate(closes)]
    tail_index = len(candles)
    for j in range(tail_bars):
        candles.append(_candle(tail_index + j, 154.5, 154.9, 154.1, 154.5))
    return candles


class _StaticSource:
    def __init__(self, candles: list[Candle]) -> None:
        self._candles = candles

    def events(self):
        return iter(self._candles)


def _config() -> dict:
    # Fee AND slippage bearing (brief T3 mandate); vol_atr_percentile high keeps
    # the run deterministically TRENDING/RANGE (no VOLATILE veto).
    return {**default_backtest_config(), "vol_atr_percentile": 101.0, "slippage_bps": 5.0}


@pytest.fixture
def journal_db(tmp_path) -> DatabaseManager:
    db = DatabaseManager(str(tmp_path / "run_metrics.db"))
    hl_fills_repo.initialize_journal(db)
    return db


# ------------------------------------------------------------------
# T3 — KEYSTONE three-way reconciliation
# ------------------------------------------------------------------


@pytest.mark.parametrize(
    "candles_fn",
    [_v_shape_candles, _v_shape_open_at_end_candles],
    ids=["flat_close", "mid_position"],
)
def test_run_metrics_three_way_reconciliation(candles_fn, journal_db: DatabaseManager) -> None:
    bt = PipelineBacktester(config=_config(), capital_usd=10_000.0)
    result = bt.run("hl_v_reversal", _StaticSource(candles_fn()), db=journal_db)

    # require_clean_revision=False: this test pins the RECONCILIATION identity,
    # not promotion eligibility (B-DIRTY is covered separately) — a real run
    # executed from this uncommitted worktree always hashes to a "-dirty"
    # revision, which is orthogonal to whether the three legs agree.
    metrics = run_metrics.load_completed_run_metrics(
        journal_db, bt.run_id, variant=DEFAULT_BACKTEST_VARIANT, require_clean_revision=False
    )

    equity_delta = float(result.equity_curve.iloc[-1]) - 10_000.0
    ledger_delta = float(result.trade_ledger["realized_pnl_usd"].sum())

    # A degenerate zero-cost/zero-move close would make every equality below
    # pass vacuously (0.0 == 0.0 == 0.0) — the fee+slippage-bearing config and
    # a genuine V-shape entry guarantee a real nonzero close.
    assert metrics.net_pnl_usd != 0.0
    assert metrics.net_pnl_usd == pytest.approx(equity_delta, abs=1e-9, rel=0)
    assert metrics.net_pnl_usd == pytest.approx(ledger_delta, abs=1e-9, rel=0)
    assert equity_delta == pytest.approx(ledger_delta, abs=1e-9, rel=0)

    # reconcile() must not raise against the SAME two independent numbers.
    run_metrics.reconcile(
        metrics, final_equity_usd=float(result.equity_curve.iloc[-1]), capital_usd=10_000.0
    )


def test_run_metrics_reconciles_ladder_run_ending_mid_position(
    journal_db: DatabaseManager,
) -> None:
    """T4: >=2 tranche fills, then the runner survives to data end (no 3rd/exit
    bar fed). One journal row per TRADE (not tranche); n_exits ==
    tranches_filled + 1; the T3 identity still holds across the ladder's
    per-tranche ``_realized_net`` legs plus the runner's own final leg.
    """
    entry_px = 50_000.0
    stop_px = 49_850.0
    r_distance = 150.0
    tp1 = 50_300.0
    tp2 = 50_600.0
    size = 0.01

    config = {**default_backtest_config(), "taker_fee_bps": 2.5, "slippage_bps": 5.0}
    bt = PipelineBacktester(config=config, capital_usd=10_000.0, variant="bt_ladder_test")
    bt._reset("hl_v_reversal", journal_db)
    bt._start_manifest("hl_v_reversal", _StaticSource([]))

    entry_fee = entry_px * size * bt._fee_frac
    entry_slippage = entry_px * size * bt._slippage_frac
    bt._realized_net -= entry_fee + entry_slippage
    bt._trade_seq += 1
    bt._pos = _OpenPosition(
        trade_id="BTC-ladder-1",
        symbol="BTC",
        side=Side.LONG,
        setup_id="hl_v_reversal",
        entry_px=entry_px,
        entry_ts_ms=0,
        size=size,
        initial_stop_px=stop_px,
        r_distance=r_distance,
        stop_px=stop_px,
        stop_reason="stop_hit",
        target_px=tp1,
        regime="RANGE",
        risk_pct=0.01,
        entry_fee=entry_fee,
        entry_slippage=entry_slippage,
        breakeven_enabled=False,
        breakeven_at_r=1.0,
        trail=None,
        initial_size=size,
        tp_targets_px=(tp1, tp2),
        tp_fractions=(0.4, 0.4),
        exit_style="ratchet",
    )
    bt._record_row(0, Side.LONG, size, entry_px, entry_fee, 0.0)
    bt._last_close = entry_px
    bt._last_ts = 0

    # Bar 1 fills TP1 (tranche 1); bar 2 fills TP2 (tranche 2). No 3rd bar —
    # the runner (20% remainder) is still open when we flush "at data end".
    # Each bar's LOW clears the stop its own rung installs (entry after TP1,
    # TP1 after TP2). Under ohlc-threshold-v2 a low beneath that level closes
    # the remainder inside the same bar (R5), which would end the run one
    # tranche early and make this a different test than the one it claims to be.
    bars = [
        _candle(1, entry_px + 100.0, tp1, entry_px + 50.0, tp1),
        _candle(2, tp1 + 50.0, tp2, tp1 + 20.0, tp2),
    ]
    for c in bars:
        bt._fold_event(c)
        bt._manage_open(c, {"atr_1m": 100.0})
        bt._last_close = float(c.close)
        bt._last_ts = c.exchange_ts
        bt._equity_points.append((c.exchange_ts, bt._equity(bt._last_close)))

    assert bt._pos is not None
    assert bt._pos.tranches_filled == 2

    bt._flush_open_position()
    result = bt._build_result()
    bt._complete_manifest()

    rows = journal_repo.get_journal_entries(journal_db)
    assert len(rows) == 1  # one row per TRADE, not per tranche
    assert rows[0]["n_exits"] == 3  # tranches_filled(2) + 1

    metrics = run_metrics.load_completed_run_metrics(
        journal_db, bt.run_id, variant="bt_ladder_test", require_clean_revision=False
    )
    equity_delta = float(result.equity_curve.iloc[-1]) - 10_000.0
    ledger_delta = float(result.trade_ledger["realized_pnl_usd"].sum())

    assert metrics.net_pnl_usd != 0.0
    assert metrics.net_pnl_usd == pytest.approx(equity_delta, abs=1e-9, rel=0)
    assert metrics.net_pnl_usd == pytest.approx(ledger_delta, abs=1e-9, rel=0)


# ------------------------------------------------------------------
# Refusal-condition fixtures + tests
# ------------------------------------------------------------------


def _closed_trade(
    trade_id: str,
    *,
    run_id: str,
    exit_ts_ms: int,
    variant: str = "bt_test",
    realized_r: float = 1.0,
    net_realized_r: float | None = 0.5,
    net_pnl_usd: float | None = 50.0,
    capital_usd: float = 10_000.0,
) -> ClosedTrade:
    return ClosedTrade(
        trade_id=trade_id,
        symbol="BTC",
        side="LONG",
        entry_px=100.0,
        exit_px=101.0,
        entry_ts_ms=exit_ts_ms - 60_000,
        exit_ts_ms=exit_ts_ms,
        time_in_trade_sec=60.0,
        capital_usd=capital_usd,
        risk_pct=0.005,
        r_unit=1.0,
        realized_R=realized_r,
        mae_R=-0.2,
        mfe_R=1.0,
        exit_reason="target_hit",
        regime="RANGE",
        setup_id="hl_test",
        variant=variant,
        run_id=run_id,
        net_realized_R=net_realized_r,
        net_pnl_usd=net_pnl_usd,
    )


def _seed_run(
    db: DatabaseManager,
    run_id: str,
    *,
    variant: str = "bt_test",
    strategy_id: str = "hl_test",
    code_revision: str = "abc1234",
    n_trades: int = 2,
    status: str = "completed",
    persisted_override: int | None = None,
    expected_override: int | None = None,
) -> BacktestRunManifest:
    backtest_run_repo.initialize_backtest_runs(db)
    # A manifest must declare the cadence it ran at — run_metrics refuses one
    # that does not, rather than guessing (HL PR-28).
    cfg = {"x": 1, "bar_interval": "1d"}
    manifest = BacktestRunManifest(
        run_id=run_id,
        strategy_id=strategy_id,
        variant=variant,
        provenance=BacktestSourceProvenance(source="Static", parameters={}),
        config=cfg,
        config_sha256=config_hash(cfg),
        code_revision=code_revision,
        execution_model_version="ohlc-threshold-v0",
        started_at=1_000.0,
    )
    backtest_run_repo.start(db, manifest)
    for i in range(n_trades):
        record_backtest_trade(
            db, _closed_trade(f"{run_id}-t{i}", run_id=run_id, variant=variant, exit_ts_ms=1_000 + i * 10)
        )
    if status == "completed":
        backtest_run_repo.complete(
            db,
            run_id,
            expected_trade_count=expected_override if expected_override is not None else n_trades,
            persisted_trade_count=persisted_override if persisted_override is not None else n_trades,
            event_digest="digest",
            event_count=n_trades,
            assumption_flags={},
            observed_bar_ms=60_000,
        )
    elif status == "failed":
        backtest_run_repo.fail(db, run_id, "boom")
    # status == "running" -> leave the 'running' row from start() as-is.
    return manifest


def _db(tmp_path, name: str = "refusal.db") -> DatabaseManager:
    db = DatabaseManager(str(tmp_path / name))
    hl_fills_repo.initialize_journal(db)
    return db


def test_unknown_run_id_raises_run_not_completed(tmp_path) -> None:
    db = _db(tmp_path)
    backtest_run_repo.initialize_backtest_runs(db)
    with pytest.raises(RunNotCompletedError):
        run_metrics.load_completed_run_metrics(db, "does-not-exist")


def test_running_run_raises_run_not_completed(tmp_path) -> None:
    db = _db(tmp_path)
    _seed_run(db, "run-running", status="running")
    with pytest.raises(RunNotCompletedError):
        run_metrics.load_completed_run_metrics(db, "run-running")


def test_failed_run_raises_run_not_completed(tmp_path) -> None:
    db = _db(tmp_path)
    _seed_run(db, "run-failed", status="failed")
    with pytest.raises(RunNotCompletedError):
        run_metrics.load_completed_run_metrics(db, "run-failed")


def test_pre_p0_db_raises_run_not_completed(tmp_path) -> None:
    """B7: a legacy db with hl_trade_journal but NO backtest_runs table at all."""
    db_path = str(tmp_path / "pre_p0.db")
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE hl_trade_journal (id INTEGER PRIMARY KEY)")
    conn.commit()
    conn.close()
    db = DatabaseManager(db_path)

    with pytest.raises(RunNotCompletedError, match="pre-P0"):
        run_metrics.load_completed_run_metrics(db, "any-run-id")


def test_zero_trade_completed_run_is_legit(tmp_path) -> None:
    """B5: a genuinely completed run with zero trades is NOT a refusal — no
    division anywhere, capital_usd/final_equity_usd both None."""
    db = _db(tmp_path)
    _seed_run(db, "run-zero", n_trades=0)

    metrics = run_metrics.load_completed_run_metrics(db, "run-zero")

    assert metrics.n_trades == 0
    assert metrics.capital_usd is None
    assert metrics.net_pnl_usd == 0.0
    assert metrics.final_equity_usd is None
    assert metrics.net_r == ()
    assert metrics.gross_r == ()
    assert metrics.first_exit_ts_ms is None
    assert metrics.last_exit_ts_ms is None


def test_missing_event_digest_raises(tmp_path) -> None:
    db = _db(tmp_path)
    backtest_run_repo.initialize_backtest_runs(db)
    manifest = BacktestRunManifest(
        run_id="run-nodigest", strategy_id="hl_test", variant="bt_test",
        provenance=BacktestSourceProvenance(source="Static", parameters={}),
        config={"bar_interval": "1d"}, config_sha256=config_hash({"bar_interval": "1d"}), code_revision="abc1234",
        execution_model_version="ohlc-threshold-v0", started_at=1_000.0,
    )
    backtest_run_repo.start(db, manifest)
    # Force a 'completed' row with a NULL digest directly — complete() always
    # writes one, so this pins run_metrics' own defensive check.
    db.execute(
        "UPDATE backtest_runs SET status='completed', event_digest=NULL, "
        "event_count=NULL, expected_trade_count=0, persisted_trade_count=0 "
        "WHERE run_id = ?",
        ("run-nodigest",),
    )
    db.commit()

    with pytest.raises(run_metrics.RunMetricsError, match="digest"):
        run_metrics.load_completed_run_metrics(db, "run-nodigest")


def test_write_time_count_mismatch_raises(tmp_path) -> None:
    """complete() itself refuses to create this state — this pins run_metrics'
    OWN defensive re-check, independent of the state machine's guarantee."""
    db = _db(tmp_path)
    _seed_run(db, "run-wtcm", n_trades=2)
    db.execute(
        "UPDATE backtest_runs SET expected_trade_count = 99 WHERE run_id = ?",
        ("run-wtcm",),
    )
    db.commit()

    with pytest.raises(run_metrics.RunMetricsError, match="write-time count mismatch"):
        run_metrics.load_completed_run_metrics(db, "run-wtcm")


def test_read_time_count_drift_raises(tmp_path) -> None:
    """NEW check: UNIQUE(trade_id, variant) is not run-scoped, so a row can be
    added under the SAME (run_id, variant) after completion without the
    manifest ever finding out — nothing but this live re-count catches it."""
    db = _db(tmp_path)
    _seed_run(db, "run-rtcd", n_trades=2)

    record_backtest_trade(
        db, _closed_trade("run-rtcd-extra", run_id="run-rtcd", exit_ts_ms=99_999)
    )

    with pytest.raises(run_metrics.RunMetricsError, match="read-time count drift"):
        run_metrics.load_completed_run_metrics(db, "run-rtcd")


def test_dirty_revision_refused_by_default(tmp_path) -> None:
    db = _db(tmp_path)
    _seed_run(db, "run-dirty", code_revision="abc1234-dirty")

    with pytest.raises(run_metrics.RunMetricsError, match="dirty"):
        run_metrics.load_completed_run_metrics(db, "run-dirty")


def test_unknown_revision_refused_by_default(tmp_path) -> None:
    db = _db(tmp_path)
    _seed_run(db, "run-unknownrev", code_revision="unknown")

    with pytest.raises(run_metrics.RunMetricsError):
        run_metrics.load_completed_run_metrics(db, "run-unknownrev")


def test_dirty_revision_allowed_when_require_clean_revision_false(tmp_path) -> None:
    db = _db(tmp_path)
    _seed_run(db, "run-dirty2", code_revision="abc1234-dirty")

    metrics = run_metrics.load_completed_run_metrics(
        db, "run-dirty2", require_clean_revision=False
    )

    assert metrics.provenance_clean is False
    assert metrics.code_revision == "abc1234-dirty"


def test_clean_revision_is_provenance_clean_true(tmp_path) -> None:
    db = _db(tmp_path)
    _seed_run(db, "run-clean", code_revision="abc1234")

    metrics = run_metrics.load_completed_run_metrics(db, "run-clean")

    assert metrics.provenance_clean is True


def test_variant_mismatch_raises(tmp_path) -> None:
    db = _db(tmp_path)
    _seed_run(db, "run-vm", variant="bt_real")

    with pytest.raises(run_metrics.RunMetricsError, match="variant mismatch"):
        run_metrics.load_completed_run_metrics(db, "run-vm", variant="bt_wrong")


def test_null_net_realized_r_raises(tmp_path) -> None:
    db = _db(tmp_path)
    backtest_run_repo.initialize_backtest_runs(db)
    manifest = BacktestRunManifest(
        run_id="run-nullr", strategy_id="hl_test", variant="bt_test",
        provenance=BacktestSourceProvenance(source="Static", parameters={}),
        config={"bar_interval": "1d"}, config_sha256=config_hash({"bar_interval": "1d"}), code_revision="abc1234",
        execution_model_version="ohlc-threshold-v0", started_at=1_000.0,
    )
    backtest_run_repo.start(db, manifest)
    record_backtest_trade(
        db, _closed_trade("t0", run_id="run-nullr", exit_ts_ms=1_000, net_realized_r=None)
    )
    backtest_run_repo.complete(
        db, "run-nullr", expected_trade_count=1, persisted_trade_count=1,
        event_digest="d", event_count=1, assumption_flags={},
        observed_bar_ms=60_000,
    )

    with pytest.raises(run_metrics.RunMetricsError, match="NULL"):
        run_metrics.load_completed_run_metrics(db, "run-nullr")


def test_null_net_pnl_usd_raises(tmp_path) -> None:
    db = _db(tmp_path)
    backtest_run_repo.initialize_backtest_runs(db)
    manifest = BacktestRunManifest(
        run_id="run-nullp", strategy_id="hl_test", variant="bt_test",
        provenance=BacktestSourceProvenance(source="Static", parameters={}),
        config={"bar_interval": "1d"}, config_sha256=config_hash({"bar_interval": "1d"}), code_revision="abc1234",
        execution_model_version="ohlc-threshold-v0", started_at=1_000.0,
    )
    backtest_run_repo.start(db, manifest)
    record_backtest_trade(
        db, _closed_trade("t0", run_id="run-nullp", exit_ts_ms=1_000, net_pnl_usd=None)
    )
    backtest_run_repo.complete(
        db, "run-nullp", expected_trade_count=1, persisted_trade_count=1,
        event_digest="d", event_count=1, assumption_flags={},
        observed_bar_ms=60_000,
    )

    with pytest.raises(run_metrics.RunMetricsError, match="NULL"):
        run_metrics.load_completed_run_metrics(db, "run-nullp")


def test_ambiguous_capital_usd_raises(tmp_path) -> None:
    db = _db(tmp_path)
    backtest_run_repo.initialize_backtest_runs(db)
    manifest = BacktestRunManifest(
        run_id="run-cap", strategy_id="hl_test", variant="bt_test",
        provenance=BacktestSourceProvenance(source="Static", parameters={}),
        config={"bar_interval": "1d"}, config_sha256=config_hash({"bar_interval": "1d"}), code_revision="abc1234",
        execution_model_version="ohlc-threshold-v0", started_at=1_000.0,
    )
    backtest_run_repo.start(db, manifest)
    record_backtest_trade(
        db, _closed_trade("t0", run_id="run-cap", exit_ts_ms=1_000, capital_usd=10_000.0)
    )
    record_backtest_trade(
        db, _closed_trade("t1", run_id="run-cap", exit_ts_ms=2_000, capital_usd=20_000.0)
    )
    backtest_run_repo.complete(
        db, "run-cap", expected_trade_count=2, persisted_trade_count=2,
        event_digest="d", event_count=2, assumption_flags={},
        observed_bar_ms=60_000,
    )

    with pytest.raises(run_metrics.RunMetricsError, match="ambiguous capital"):
        run_metrics.load_completed_run_metrics(db, "run-cap")


def test_chronological_order_ties_break_on_id(tmp_path) -> None:
    """B2: two rows sharing the SAME exit_ts_ms must order by id (insertion/
    realization order) — the canonical key is (exit_ts_ms ASC, id ASC).

    Honest scope: this kills an ORDER BY reversal (id DESC), but NOT the removal
    of the ``, id ASC`` tie-break on its own — SQLite happens to return ties in
    rowid order for this query shape, so the assertion holds either way. Pinning
    that would mean asserting on SQLite's internal scan order, which is not our
    invariant to own. The tie-break stays explicit because the ordering feeds
    ``promotion_gate._shuffle_ruin_fraction``, which shuffles in place across
    fixed-seed paths — starting order moves the reported ruin fraction, so it
    must not depend on an engine implementation detail."""
    db = _db(tmp_path)
    backtest_run_repo.initialize_backtest_runs(db)
    manifest = BacktestRunManifest(
        run_id="run-tie", strategy_id="hl_test", variant="bt_test",
        provenance=BacktestSourceProvenance(source="Static", parameters={}),
        config={"bar_interval": "1d"}, config_sha256=config_hash({"bar_interval": "1d"}), code_revision="abc1234",
        execution_model_version="ohlc-threshold-v0", started_at=1_000.0,
    )
    backtest_run_repo.start(db, manifest)
    record_backtest_trade(
        db, _closed_trade(
            "t-first", run_id="run-tie", exit_ts_ms=5_000, net_realized_r=0.1, net_pnl_usd=1.0
        )
    )
    record_backtest_trade(
        db, _closed_trade(
            "t-second", run_id="run-tie", exit_ts_ms=5_000, net_realized_r=0.2, net_pnl_usd=2.0
        )
    )
    backtest_run_repo.complete(
        db, "run-tie", expected_trade_count=2, persisted_trade_count=2,
        event_digest="d", event_count=2, assumption_flags={},
        observed_bar_ms=60_000,
    )

    metrics = run_metrics.load_completed_run_metrics(db, "run-tie")

    assert metrics.net_r == (0.1, 0.2)


# ------------------------------------------------------------------
# resolve_completed_run_id — 0 / 1 / >1
# ------------------------------------------------------------------


def test_resolve_completed_run_id_returns_the_single_completed_run(tmp_path) -> None:
    db = _db(tmp_path)
    _seed_run(db, "run-a", variant="bt_resolve_one")

    assert run_metrics.resolve_completed_run_id(db, "bt_resolve_one") == "run-a"


def test_resolve_completed_run_id_raises_naming_the_running_run(tmp_path) -> None:
    db = _db(tmp_path)
    _seed_run(db, "run-b", variant="bt_resolve_running", status="running")

    with pytest.raises(RunNotCompletedError, match="run-b"):
        run_metrics.resolve_completed_run_id(db, "bt_resolve_running")


def test_resolve_completed_run_id_raises_when_nothing_at_all(tmp_path) -> None:
    db = _db(tmp_path)
    backtest_run_repo.initialize_backtest_runs(db)

    with pytest.raises(RunNotCompletedError):
        run_metrics.resolve_completed_run_id(db, "bt_never_run")


def test_resolve_completed_run_id_raises_when_ambiguous(tmp_path) -> None:
    db = _db(tmp_path)
    _seed_run(db, "run-c1", variant="bt_dup")
    _seed_run(db, "run-c2", variant="bt_dup")

    with pytest.raises(run_metrics.RunMetricsError, match="run-c1"):
        run_metrics.resolve_completed_run_id(db, "bt_dup")


def test_resolve_completed_run_id_pre_p0_db_raises_run_not_completed(tmp_path) -> None:
    db_path = str(tmp_path / "pre_p0_resolve.db")
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE hl_trade_journal (id INTEGER PRIMARY KEY)")
    conn.commit()
    conn.close()
    db = DatabaseManager(db_path)

    with pytest.raises(RunNotCompletedError, match="pre-P0"):
        run_metrics.resolve_completed_run_id(db, "bt_anything")


# ------------------------------------------------------------------
# reconcile() — pure function
# ------------------------------------------------------------------


def test_reconcile_raises_on_mismatch(tmp_path) -> None:
    db = _db(tmp_path)
    _seed_run(db, "run-reconcile", n_trades=1)
    metrics = run_metrics.load_completed_run_metrics(db, "run-reconcile")

    with pytest.raises(run_metrics.RunMetricsError):
        run_metrics.reconcile(metrics, final_equity_usd=999_999.0, capital_usd=10_000.0)
