"""Track-B label generation — RESEARCH-001 (gates-OFF API/OHLC population).

Proves the shipped ``LabelGenerator`` runs over an OHLC-only source with the gates-OFF
preset (``default_backtest_config``, ``require_microstructure_gates=False``) and emits the
SAME row schema as Track-A, net of the LOCKED 12 bps, tagged ``variant=bt_trackB`` — with
NO L2 books and NO OI (``imbalance_confirms`` returns True when gates are off). Then drives
the ``generate_labels`` CLI ``--source binance`` end-to-end against an injected (offline)
Binance getter and asserts the JSONL + sidecar manifest. Named ``test_hl_*`` for the
``make test-hl`` ``-k`` gate.
"""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlsplit

import pytest

from backtest.pipeline_backtester import default_backtest_config
from domain.events import Candle
from domain.types import Timeframe
from research import binance_provider, generate_labels
from research.label_generator import LabelGenerator

_BASE_TS = 1_700_000_000_000
_STRATEGY = "hl_trend_continuation"


# ---------------------------------------------------------------------------
# OHLC-only synthetic source (no books, no OI — gates are OFF)
# ---------------------------------------------------------------------------

def _candle(i: int, close: float, *, high: float | None = None, low: float | None = None) -> Candle:
    return Candle(
        exchange_ts=_BASE_TS + i * 60_000, market="BTC", timeframe=Timeframe.M1,
        open=close, high=close + 0.02 if high is None else high,
        low=close - 0.02 if low is None else low, close=close, volume=10.0, trades=5,
    )


def _uptrend_candles(n: int = 160, *, step: float = 0.05) -> list[Candle]:
    """A clean ramp warms the 5m EMAs (~105 bars) and clears the ADX trend gate,
    then a final crash bar pierces every open protective stop so entries resolve
    ``stop_hit`` (complete) — deterministic, OHLC-only (no microstructure input)."""
    candles = [_candle(i, 100.0 + i * step) for i in range(n)]
    candles.append(_candle(n, 95.0, high=100.0 + n * step, low=90.0))  # crash → stops hit
    return candles


class _ListSource:
    def __init__(self, candles: list[Candle]) -> None:
        self._candles = candles

    def events(self):
        return iter(self._candles)


def _gates_off_cfg() -> dict:
    """Gates-OFF OHLC preset with the orthogonal lockouts neutralised so firing is
    governed purely by the trend gate (the l2_imbalance gate is OFF) and barriers are
    the tight ATR stop + arithmetic target — reachable on the synthetic ramp."""
    return {
        **default_backtest_config(bar_interval="1m"),
        "vol_atr_percentile": 101.0,
        "vol_lockout_atr_bps": 1e9,
        "spread_bps_lockout": 1e9,
        "structure_anchor": False,
        "structure_target": False,
    }


def _generate(variant: str = "bt_trackB") -> list:
    source = _ListSource(_uptrend_candles())
    return LabelGenerator(
        strategy_id=_STRATEGY, config=_gates_off_cfg(), variant=variant
    ).generate(source)


# ---------------------------------------------------------------------------
# 1. Gates-OFF OHLC fires entries and emits net-of-12bps rows (AC3)
# ---------------------------------------------------------------------------

def test_hl_track_b_gates_off_emits_labeled_rows() -> None:
    rows = _generate()
    assert rows, "gates-OFF OHLC must fire hl_trend_continuation with no L2/OI input"
    assert all(r.setup_id == _STRATEGY for r in rows)
    assert all(r.side == "LONG" for r in rows)
    assert any(r.complete for r in rows), "the crash bar must resolve open entries (complete)"


def test_hl_track_b_label_is_net_of_locked_12bps() -> None:
    rows = [r for r in _generate() if r.complete]
    assert rows
    for r in rows:
        assert r.net_r == pytest.approx(r.gross_r - r.cost_r)
        assert r.cost_r > 0.0  # the LOCKED 12 bps round trip is charged regardless of source
        assert r.y == (1 if r.net_r > 0 else 0)


def test_hl_track_b_row_schema_matches_track_a() -> None:
    """AC3/AC6: identical row schema to Track-A; the ``bt_trackB`` variant is the seam."""
    complete = [r for r in _generate() if r.complete][0]
    assert complete.variant == "bt_trackB"
    assert complete.features["symbol"] == "BTC"
    assert complete.features["adx_1m"] is not None
    assert complete.features["ema9_5m"] is not None and complete.features["ema21_5m"] is not None
    assert set(complete.to_dict()) == {
        "features", "y", "t0_ms", "t1_ms", "symbol", "side", "setup_id", "regime",
        "entry_px", "stop_px", "target_px", "gross_r", "net_r", "cost_r",
        "exit_reason", "bars_held", "complete", "variant",
    }


# ---------------------------------------------------------------------------
# 2. CLI --source binance end-to-end, offline (AC1/AC2/AC4/AC6)
# ---------------------------------------------------------------------------

def _fake_binance_get(url: str):
    """Return an uptrend (then a crash on the last bar) for the requested window —
    parsed from the kline query, so the real provider + pagination + cache run offline."""
    qs = parse_qs(urlsplit(url).query)
    start_ms = int(qs["startTime"][0])
    end_ms = int(qs["endTime"][0])
    rows = []
    for ts in range(start_ms, end_ms, 60_000):
        idx = (ts - _BASE_TS) // 60_000
        close = 100.0 + idx * 0.05
        is_last = ts + 60_000 >= end_ms
        low = 90.0 if is_last else close - 0.02
        close_px = 95.0 if is_last else close
        rows.append([ts, f"{close}", f"{close + 0.02}", f"{low}", f"{close_px}",
                     "10", ts + 59_999, "0", 5, "0", "0", "0"])
    return json.dumps(rows).encode()


def test_hl_cli_source_binance_writes_track_b_jsonl(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(binance_provider, "_http_get", _fake_binance_get)
    out = tmp_path / "data" / "research" / "labels_trackB.jsonl"
    cache = tmp_path / "cache"

    rc = generate_labels.main([
        "--source", "binance", "--symbols", "BTC", "--interval", "1m",
        "--start", "2023-11-14T22:13:20", "--end", "2023-11-15T01:13:20",
        "--cache-dir", str(cache), "--out", str(out),
    ])

    assert rc == 0 and out.exists()
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines, "CLI must write at least one complete labeled row"
    record = json.loads(lines[0])
    assert record["setup_id"] == _STRATEGY
    assert record["variant"] == "bt_trackB"
    assert record["complete"] is True

    manifest = json.loads((out.with_suffix(".manifest.json")).read_text())
    assert manifest["provider"] == "binance"
    assert manifest["symbol"] == "BTC"
    assert manifest["variant"] == "bt_trackB"
    assert "gates-OFF" in manifest["population"]


def test_hl_cli_source_default_is_archive_track_a() -> None:
    """AC2: the existing archive path is the untouched default (variant bt_trackA)."""
    args = generate_labels._parse_args(["--symbols", "BTC", "--start", "2026-01-01", "--end", "2026-01-02"])
    assert args.source == "archive"
    assert args.variant == "bt_trackA"
