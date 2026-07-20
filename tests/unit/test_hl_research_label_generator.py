"""Label generator tests — RESEARCH-001 §3 S2, §4, §10 (Meta-Label Veto spike harness).

Proves the harness replays ``hl_trend_continuation`` over a Track-A-shaped event stream
and emits one NET-OF-FEE labeled row per primary signal (entry-time serve snapshot + y +
[t0,t1] + metadata), scanning every bar (overlapping windows kept for CPCV), with censored
rows detectable and the writer dropping them.

A sustained uptrend (each candle preceded by a bid-heavy L2 book + an OI carrying funding)
drives the strategy: ADX clears the trend gate, the 5m EMA(9) rides above EMA(21), and the
bid-heavy book confirms LONG — so entries fire once the 5m EMAs warm up (~105 1m bars).
The orthogonal volatility/percentile lockouts are neutralised so the only thing that varies
is whether an entry fired. Named ``test_hl_*`` for the ``make test-hl`` ``-k`` gate.
"""

from __future__ import annotations

import gzip
import io
import json
from datetime import date
from types import SimpleNamespace

import pytest

from backtest.archive_source import ArchiveDataSource
from backtest.pipeline_backtester import default_archive_config
from domain.events import OI, Candle, L2Book
from domain.types import Side, Timeframe
from research import generate_labels
from research.clean_candle_source import CleanCandleSource
from research.label_generator import LabelGenerator, max_hold_bars_from_plan

_BASE_TS = 1_700_000_000_000
_STRATEGY = "hl_trend_continuation"


# ---------------------------------------------------------------------------
# Synthetic Track-A-shaped sources
# ---------------------------------------------------------------------------

def _candle(i: int, close: float) -> Candle:
    return Candle(
        exchange_ts=_BASE_TS + i * 60_000, market="BTC", timeframe=Timeframe.M1,
        open=close, high=close + 0.02, low=close - 0.02, close=close, volume=10.0, trades=5,
    )


def _book(ts: int, close: float) -> L2Book:
    """Bid-heavy book near price → l2_imbalance > 0 (confirms LONG), tight spread."""
    return L2Book(exchange_ts=ts, market="BTC",
                  bids=[[close - 0.01, 10.0]], asks=[[close + 0.01, 1.0]])


def _oi(ts: int, close: float) -> OI:
    return OI(exchange_ts=ts, market="BTC", open_interest=1000.0,
              funding_rate=0.0001, mark_px=close, oracle_px=close)


def _uptrend_events(n: int = 160, *, step: float = 0.05) -> list[object]:
    """Each candle preceded by its book + OI (microstructure gate has real input)."""
    events: list[object] = []
    for i in range(n):
        close = 100.0 + i * step
        ts = _BASE_TS + i * 60_000
        events.append(_book(ts - 2, close))
        events.append(_oi(ts - 1, close))
        events.append(_candle(i, close))
    return events


def _flat_events(n: int = 120) -> list[object]:
    """Constant price → ADX never clears the trend gate → no entries."""
    events: list[object] = []
    for i in range(n):
        ts = _BASE_TS + i * 60_000
        events.append(_book(ts - 2, 100.0))
        events.append(_oi(ts - 1, 100.0))
        events.append(_candle(i, 100.0))
    return events


class _ListSource:
    def __init__(self, events: list[object]) -> None:
        self._events = events

    def events(self):
        return iter(self._events)


def _cfg() -> dict:
    """Track-A preset with the orthogonal lockouts neutralised so firing is
    governed purely by the trend gate + the l2_imbalance confirmation.

    Structural stop/target anchoring is OFF so the barriers are the tight ATR stop +
    arithmetic target — reachable on a gentle synthetic uptrend within the horizon,
    making ``complete`` outcomes deterministic. The structural geometry is the stop
    engine's own concern (tested there); here we exercise the harness wiring."""
    return {
        **default_archive_config(bar_interval="1m"),
        "vol_atr_percentile": 101.0,   # never the relative-spike VOLATILE regime
        "vol_lockout_atr_bps": 1e9,    # neutralise the absolute-vol lockout
        "spread_bps_lockout": 1e9,     # neutralise the spread lockout
        "structure_anchor": False,     # tight ATR stop (no range-derived widening)
        "structure_target": False,     # arithmetic target (reachable on the test ramp)
        # FIXTURE LENGTH, not a design claim. Track A correctly inherits live's 15m
        # regime clock (HL PR-25 slice 3 — its recorded candles carry real timestamps),
        # but adx_15m needs ~30 15m bars to warm and this fixture is 160 1m candles
        # (~10). Left on adx_15m the classifier returns 'unknown' for every snapshot
        # and nothing fires, so the wiring under test is never reached. A real archive
        # run replays ~26k candles and warms the 15m clock long before its first entry.
        "regime_adx_key": "adx_1m",
        "regime_atr_key": "atr_1m",
    }


def _generate(events: list[object] | None = None) -> list:
    source = _ListSource(events if events is not None else _uptrend_events())
    return LabelGenerator(strategy_id=_STRATEGY, config=_cfg()).generate(source)


# ---------------------------------------------------------------------------
# 1. The harness emits net-of-fee labeled rows
# ---------------------------------------------------------------------------

def test_hl_uptrend_emits_labeled_rows() -> None:
    rows = _generate()
    assert rows, "trend uptrend must fire hl_trend_continuation and emit labeled rows"
    assert all(r.setup_id == _STRATEGY for r in rows)
    assert all(r.side == "LONG" for r in rows)
    assert all(r.y in (0, 1) for r in rows)
    assert all(r.t1_ms >= r.t0_ms for r in rows)
    assert any(r.complete for r in rows), "early entries must reach a barrier (complete)"


def test_hl_label_is_net_of_fee() -> None:
    """AC1: the row's net R is gross minus a positive 12 bps round-trip cost."""
    rows = _generate()
    assert rows
    for r in rows:
        assert r.net_r == pytest.approx(r.gross_r - r.cost_r)
        assert r.cost_r > 0.0
        assert r.y == (1 if r.net_r > 0 else 0)


def test_hl_row_carries_entry_features_and_window() -> None:
    """AC2: each row carries the entry-time serve snapshot + metadata + [t0,t1]."""
    complete = [r for r in _generate() if r.complete][0]
    assert complete.regime == "TRENDING"
    assert complete.features["symbol"] == "BTC"
    assert complete.features["adx_1m"] is not None
    assert complete.features["ema9_5m"] is not None and complete.features["ema21_5m"] is not None
    assert complete.stop_px < complete.entry_px  # LONG protective stop below entry
    assert complete.variant == "bt_trackA"


# ---------------------------------------------------------------------------
# 2. Censoring (insufficient forward data)
# ---------------------------------------------------------------------------

def test_hl_final_bar_entry_is_censored() -> None:
    """The entry on the LAST bar has no forward data → complete=False, t1==t0."""
    rows = _generate()
    censored = [r for r in rows if not r.complete]
    assert censored, "the trailing entries with too few forward bars must be censored"
    last = max(rows, key=lambda r: r.t0_ms)
    assert last.complete is False
    assert last.t1_ms == last.t0_ms


def test_hl_writer_drops_generator_censored_rows(tmp_path) -> None:
    """End-to-end: generate → write_jsonl drops exactly the censored rows (AC4)."""
    from research.label_writer import write_jsonl

    rows = _generate()
    written = write_jsonl(rows, tmp_path / "labels.jsonl")
    assert written == sum(1 for r in rows if r.complete)
    assert written < len(rows)  # at least one censored row was dropped


# ---------------------------------------------------------------------------
# 3. No-signal + determinism + S0-wrapped source
# ---------------------------------------------------------------------------

def test_hl_flat_source_emits_no_rows() -> None:
    assert _generate(_flat_events()) == []


def test_hl_generate_is_deterministic() -> None:
    first = _generate()
    second = _generate()
    key = lambda rows: [(r.t0_ms, r.t1_ms, r.y, round(r.net_r, 9)) for r in rows]
    assert key(first) == key(second)


def test_hl_generate_via_clean_candle_source() -> None:
    """AC3: the harness runs through CleanCandleSource (S0 dedup) unchanged."""
    source = CleanCandleSource(_ListSource(_uptrend_events()))
    rows = LabelGenerator(strategy_id=_STRATEGY, config=_cfg()).generate(source)
    assert rows


# ---------------------------------------------------------------------------
# 4. Vertical barrier derivation
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("time_stop_sec", "bar_seconds", "default", "want"),
    [
        (3600, 60.0, 60, 60),    # TRENDING 1h time stop at 1m bars
        (1800, 60.0, 60, 30),    # RANGE 30m time stop at 1m bars
        (3600, 300.0, 60, 12),   # 1h time stop at 5m bars
        (0, 60.0, 45, 45),       # disabled time stop → default
        (3600, 0.0, 45, 45),     # unknown interval → default
    ],
)
def test_hl_max_hold_bars_from_time_stop(time_stop_sec, bar_seconds, default, want) -> None:
    plan = SimpleNamespace(time_stop_sec=time_stop_sec)
    assert max_hold_bars_from_plan(plan, bar_seconds, default) == want


# ---------------------------------------------------------------------------
# 5. CLI end-to-end over a tmp archive (real Track-A preset)
# ---------------------------------------------------------------------------

def _write_gz(path, records: list[dict]) -> None:
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", mtime=0, fileobj=buf) as gz:
        for rec in records:
            gz.write((json.dumps(rec) + "\n").encode())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(buf.getvalue())


def _candle_dict(i: int, close: float, *, high: float | None = None, low: float | None = None) -> dict:
    return {
        "exchange_ts": _BASE_TS + i * 60_000, "market": "BTC", "timeframe": "M1",
        "open": close, "high": close + 0.02 if high is None else high,
        "low": close - 0.02 if low is None else low, "close": close, "volume": 10.0, "trades": 5,
    }


def _book_dict(ts: int, close: float) -> dict:
    return {"exchange_ts": ts, "market": "BTC",
            "bids": [[close - 0.01, 10.0]], "asks": [[close + 0.01, 1.0]]}


def _oi_dict(ts: int, close: float) -> dict:
    return {"exchange_ts": ts, "market": "BTC", "open_interest": 1000.0,
            "funding_rate": 0.0001, "mark_px": close, "oracle_px": close}


# The archive preset applies NO regime-clock overlay — Track A's recorded candles
# carry real timestamps, so it inherits live's adx_15m (HL PR-25 slice 3). That needs
# ~30 closed 15m bars to warm, i.e. ~450 1m candles. This fixture runs 600 so the CLI
# path reaches a classified regime with no test-local override, which is also what
# proves the claim that a REAL archive run (~26k candles/day) warms it well before its
# first entry. Shortening this below ~450 silently returns the run to 'unknown' regime
# and zero rows — the failure looks like a labeling bug, not a warmup one.
_ARCHIVE_WARMUP_CANDLES = 600


def _write_uptrend_archive(root, day: date) -> None:
    """Uptrend (fires entries) + a final deep-drop bar that pierces the protective
    stop, so the open trend entries resolve as stop_hit (complete) under the REAL
    archive preset (structural stop ON) — deterministic complete rows for the CLI."""
    candles, books, ois = [], [], []
    for i in range(_ARCHIVE_WARMUP_CANDLES):
        close = 100.0 + i * 0.05
        ts = _BASE_TS + i * 60_000
        candles.append(_candle_dict(i, close))
        books.append(_book_dict(ts - 2, close))
        ois.append(_oi_dict(ts - 1, close))
    crash_close = 100.0 + _ARCHIVE_WARMUP_CANDLES * 0.05
    candles.append(  # crash pierces every open stop
        _candle_dict(
            _ARCHIVE_WARMUP_CANDLES,
            crash_close - 35.0,
            high=crash_close,
            low=crash_close - 40.0,
        )
    )
    stamp = f"{day:%Y-%m-%d}"
    _write_gz(root / "candle" / "BTC" / f"{stamp}.jsonl.gz", candles)
    _write_gz(root / "l2book" / "BTC" / f"{stamp}.jsonl.gz", books)
    _write_gz(root / "oi" / "BTC" / f"{stamp}.jsonl.gz", ois)


def test_hl_cli_writes_jsonl_from_tmp_archive(tmp_path) -> None:
    """generate_labels.main wires ArchiveDataSource → CleanCandleSource → writer and
    produces a JSONL artifact under --out (the real archive preset, gates ON)."""
    day = date(2026, 1, 1)
    root = tmp_path / "raw"
    _write_uptrend_archive(root, day)
    out = tmp_path / "data" / "research" / "labels.jsonl"

    rc = generate_labels.main([
        "--symbols", "BTC", "--start", "2026-01-01", "--end", "2026-01-01",
        "--data-dir", str(root), "--out", str(out),
    ])

    assert rc == 0
    assert out.exists()
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines, "CLI must write at least one complete labeled row"
    record = json.loads(lines[0])
    assert record["setup_id"] == _STRATEGY
    assert record["variant"] == "bt_trackA"
    assert record["complete"] is True


def test_hl_cli_args_default_to_trend_continuation() -> None:
    args = generate_labels._parse_args(["--symbols", "BTC", "--start", "2026-01-01", "--end", "2026-01-02"])
    assert args.strategy == _STRATEGY
    assert args.data_dir == "data/raw"
    assert args.variant == "bt_trackA"
