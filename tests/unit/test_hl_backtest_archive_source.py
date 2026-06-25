"""Backtest harness Phase 2 / Track A — ArchiveDataSource + the microstructure preset.

Covers the brief's test plan:
  - event ordering + REAL archive dir names (regression vs the old trades/l2Book/
    activeAssetCtx naming — pointing at trade/l2book/candle/oi must resolve);
  - missing-file tolerance (absent stream skipped, rest replay);
  - the gate has real input (L2Book → l2_imbalance, OI → funding_rate, non-None
    at the entry gate when fed through PipelineBacktester with the Track-A preset);
  - the gate bites (same window gates-ON vs gates-OFF → a different firing set);
  - variant isolation (archive runs write variant=bt_trackA_*, never live);
  - determinism (fixed fixture + preset → identical net-$/N across two runs).

File is named ``test_hl_*`` so ``make test-hl`` (-k "test_hl") collects it.
"""

from __future__ import annotations

import gzip
import io
import json
import logging
from datetime import date

import pytest

from backtest.archive_source import ArchiveDataSource
from backtest.pipeline_backtester import (
    PipelineBacktester,
    default_archive_config,
    default_backtest_config,
)
from domain.events import Candle, L2Book, OI, Trade
from domain.types import Timeframe
from storage import hl_fills_repo, journal_repo
from storage.database import DatabaseManager

DAY = date(2026, 1, 1)


# ---------------------------------------------------------------------------
# Archive fixture helpers (real on-disk dir names)
# ---------------------------------------------------------------------------

def _write_gz(path, records: list[dict]) -> None:
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", mtime=0, fileobj=buf) as gz:
        for rec in records:
            gz.write((json.dumps(rec) + "\n").encode())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(buf.getvalue())


def _trade(ts: int) -> dict:
    return {"exchange_ts": ts, "market": "BTC", "side": "LONG",
            "price": 95000.0, "qty": 0.01, "trade_id": f"t{ts}"}


def _l2book(ts: int) -> dict:
    return {"exchange_ts": ts, "market": "BTC",
            "bids": [[94999.0, 1.0]], "asks": [[95001.0, 1.0]]}


def _oi(ts: int) -> dict:
    return {"exchange_ts": ts, "market": "BTC", "open_interest": 26748.6,
            "funding_rate": -6.6e-06, "mark_px": 95000.0, "oracle_px": 95002.0}


def _candle(ts: int) -> dict:
    return {"exchange_ts": ts, "market": "BTC", "timeframe": "M1",
            "open": 95000.0, "high": 95100.0, "low": 94900.0,
            "close": 95050.0, "volume": 1.0, "trades": 10}


def _full_day_archive(tmp_path) -> None:
    """Write one event per stream under the REAL dir names, at interleaved ts."""
    _write_gz(tmp_path / "trade" / "BTC" / "2026-01-01.jsonl.gz", [_trade(1000), _trade(5000)])
    _write_gz(tmp_path / "l2book" / "BTC" / "2026-01-01.jsonl.gz", [_l2book(2000)])
    _write_gz(tmp_path / "oi" / "BTC" / "2026-01-01.jsonl.gz", [_oi(3000)])
    _write_gz(tmp_path / "candle" / "BTC" / "2026-01-01.jsonl.gz", [_candle(4000)])


def _source(tmp_path) -> ArchiveDataSource:
    return ArchiveDataSource(str(tmp_path), ["BTC"], DAY, DAY)


# ---------------------------------------------------------------------------
# 1. Event ordering + real naming (regression)
# ---------------------------------------------------------------------------

class TestRealNamingAndOrdering:
    def test_hl_archive_events_strictly_ascending(self, tmp_path):
        _full_day_archive(tmp_path)
        events = list(_source(tmp_path).events())
        ts_list = [e.exchange_ts for e in events]
        assert ts_list == sorted(ts_list)

    def test_hl_archive_resolves_l2book_and_oi_dirs(self, tmp_path):
        """The fix: l2book + oi dirs resolve (the old l2Book/activeAssetCtx names
        would silently skip them and yield candles only)."""
        _full_day_archive(tmp_path)
        types = {type(e) for e in _source(tmp_path).events()}
        assert L2Book in types, "l2book dir must resolve to an L2Book event"
        assert OI in types, "oi dir must resolve to an OI event"
        assert Candle in types

    def test_hl_archive_filters_trade_events(self, tmp_path):
        """Engine ignores Trade; the source honors its Candle|L2Book|OI union."""
        _full_day_archive(tmp_path)
        events = list(_source(tmp_path).events())
        assert events, "expected non-empty stream"
        assert not any(isinstance(e, Trade) for e in events)
        assert all(isinstance(e, (Candle, L2Book, OI)) for e in events)


# ---------------------------------------------------------------------------
# 2. Missing-file tolerance
# ---------------------------------------------------------------------------

class TestMissingStreamTolerance:
    def test_hl_archive_skips_missing_stream_and_replays_rest(self, tmp_path, caplog):
        # Only the candle stream exists; l2book / oi / trade dirs are absent.
        _write_gz(tmp_path / "candle" / "BTC" / "2026-01-01.jsonl.gz",
                  [_candle(4000), _candle(5000)])
        with caplog.at_level(logging.WARNING, logger="backtest.replay"):
            events = list(_source(tmp_path).events())
        assert len(events) == 2
        assert all(isinstance(e, Candle) for e in events)
        warned = [r for r in caplog.records if "l2book" in r.getMessage()]
        assert warned, "expected a WARNING for the missing l2book stream"


# ---------------------------------------------------------------------------
# Pipeline fixtures: an engineered V that fires hl_v_reversal, with the order
# book interleaved so the microstructure gate has real input at entry.
# ---------------------------------------------------------------------------

_BASE_TS = 60_000


def _bar(i: int, o: float, h: float, low: float, c: float) -> Candle:
    return Candle(
        exchange_ts=_BASE_TS + i * 60_000, market="BTC", timeframe=Timeframe.M1,
        open=o, high=h, low=low, close=c, volume=10.0, trades=0,
    )


def _v_shape_candles() -> list[Candle]:
    """110 warmup bars + a clean V (entry on the impulse) + a stop-piercing bar."""
    closes = [100.0 + i * 0.5 for i in range(110)]
    closes += [152.5, 150.5, 148.5]
    closes += [150.5, 152.5, 154.5]
    candles = [_bar(i, c, c + 0.4, c - 0.4, c) for i, c in enumerate(closes)]
    candles.append(_bar(len(candles), 154.5, 154.5, 140.0, 142.0))
    return candles


def _book(ts: int, *, confirms_long: bool) -> L2Book:
    """Tight book near the V price; bid/ask sizes set the l2_imbalance sign.

    confirms_long=True  → bid-heavy (imbalance > +imbalance_min) → LONG confirms.
    confirms_long=False → ask-heavy (imbalance < -imbalance_min) → LONG rejected.
    """
    bid_sz, ask_sz = (10.0, 1.0) if confirms_long else (1.0, 10.0)
    return L2Book(exchange_ts=ts, market="BTC",
                  bids=[[153.99, bid_sz]], asks=[[154.01, ask_sz]])


def _oi_event(ts: int) -> OI:
    return OI(exchange_ts=ts, market="BTC", open_interest=1000.0,
              funding_rate=0.0001, mark_px=154.0, oracle_px=154.0)


class _InterleavedSource:
    """Each candle preceded by an L2Book (chosen imbalance) + an OI (funding)."""

    def __init__(self, candles: list[Candle], *, confirms_long: bool) -> None:
        self._events: list = []
        for c in candles:
            self._events.append(_book(c.exchange_ts - 2, confirms_long=confirms_long))
            self._events.append(_oi_event(c.exchange_ts - 1))
            self._events.append(c)

    def events(self):
        return iter(self._events)


def _base_cfg() -> dict:
    """Track-A preset with the orthogonal volatility lockout neutralised so the
    only ON/OFF behavioural difference is the l2_imbalance confirmation gate."""
    return {
        **default_archive_config(bar_interval="1m"),
        "vol_atr_percentile": 101.0,   # never the relative-spike VOLATILE regime
        "vol_lockout_atr_bps": 1e9,    # neutralise the absolute-vol lockout
        "spread_bps_lockout": 1e9,     # neutralise the spread lockout
    }


def _gates_off_cfg() -> dict:
    return {**_base_cfg(), "require_microstructure_gates": False}


def _run(config: dict, source, *, db: DatabaseManager | None = None,
         variant: str = "bt_trackA") -> PipelineBacktester:
    bt = PipelineBacktester(config=config, capital_usd=10_000.0, variant=variant)
    bt.run("hl_v_reversal", source, db=db)
    return bt


class _SnapshotRecorder(PipelineBacktester):
    """Captures the feature snapshot at every entry-eligible bar."""

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.entry_snapshots: list[dict] = []

    def _try_enter(self, candle, snapshot, regime):  # type: ignore[override]
        self.entry_snapshots.append(dict(snapshot))
        return super()._try_enter(candle, snapshot, regime)


# ---------------------------------------------------------------------------
# 3. The microstructure preset + gate has real input
# ---------------------------------------------------------------------------

class TestArchivePreset:
    def test_hl_default_archive_config_gates_on_and_honest_cost(self):
        cfg = default_archive_config()
        assert cfg["require_microstructure_gates"] is True
        # 2.5 fee + 3.5 slip per leg = 12 bps round trip (live cost floor).
        assert cfg["slippage_bps"] == pytest.approx(3.5)
        assert cfg["taker_fee_bps"] == pytest.approx(2.5)
        assert cfg["bar_interval"] == "1m"

    def test_hl_gate_has_real_l2_and_funding_input_at_entry(self):
        recorder = _SnapshotRecorder(
            config=_base_cfg(), capital_usd=10_000.0, variant="bt_trackA"
        )
        recorder.run("hl_v_reversal",
                     _InterleavedSource(_v_shape_candles(), confirms_long=True))
        with_input = [
            s for s in recorder.entry_snapshots
            if s["l2_imbalance"] is not None and s["funding_rate"] is not None
        ]
        assert with_input, "entry gate must see a non-None l2_imbalance + funding_rate"
        # The recorded book is bid-heavy → positive imbalance; OI carries funding.
        assert with_input[-1]["l2_imbalance"] > 0.0
        assert with_input[-1]["funding_rate"] == pytest.approx(0.0001)


# ---------------------------------------------------------------------------
# 4. The gate bites (ON vs OFF → different firing set)
# ---------------------------------------------------------------------------

class TestGateBites:
    def test_hl_gates_off_fires_when_imbalance_does_not_confirm(self):
        bt = _run(_gates_off_cfg(),
                  _InterleavedSource(_v_shape_candles(), confirms_long=False))
        assert bt.closed_trades == 1

    def test_hl_gates_on_blocks_when_imbalance_does_not_confirm(self):
        bt = _run(_base_cfg(),
                  _InterleavedSource(_v_shape_candles(), confirms_long=False))
        assert bt.closed_trades == 0

    def test_hl_gates_on_fires_when_imbalance_confirms(self):
        bt = _run(_base_cfg(),
                  _InterleavedSource(_v_shape_candles(), confirms_long=True))
        assert bt.closed_trades == 1

    def test_hl_gate_changes_firing_set_on_vs_off(self):
        """Same archive window, gates-ON vs gates-OFF → a deterministically
        different closed-trade count (the approximation error is real)."""
        candles = _v_shape_candles()
        off = _run(_gates_off_cfg(), _InterleavedSource(candles, confirms_long=False))
        on = _run(_base_cfg(), _InterleavedSource(candles, confirms_long=False))
        assert off.closed_trades != on.closed_trades


# ---------------------------------------------------------------------------
# 5. Variant isolation + 6. determinism
# ---------------------------------------------------------------------------

class TestIsolationAndDeterminism:
    @pytest.fixture
    def journal_db(self) -> DatabaseManager:
        db = DatabaseManager(":memory:")
        hl_fills_repo.initialize_journal(db)
        return db

    def test_hl_archive_run_writes_trackA_variant_not_live(self, journal_db):
        _run(_base_cfg(),
             _InterleavedSource(_v_shape_candles(), confirms_long=True),
             db=journal_db, variant="bt_trackA")
        track_a = journal_repo.get_scorecard_rows(journal_db, variant="bt_trackA")
        assert [r["setup_id"] for r in track_a] == ["hl_v_reversal"]
        assert journal_repo.get_scorecard_rows(journal_db, variant="live") == []

    def test_hl_archive_run_is_deterministic(self):
        candles = _v_shape_candles()
        first = _run(_base_cfg(), _InterleavedSource(candles, confirms_long=True))
        second = _run(_base_cfg(), _InterleavedSource(candles, confirms_long=True))
        assert first.closed_trades == second.closed_trades
        assert first.total_r == pytest.approx(second.total_r)
