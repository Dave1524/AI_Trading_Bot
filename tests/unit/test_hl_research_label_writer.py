"""JSONL writer tests for the S2 labeled dataset — RESEARCH-001 §3 (S2 artifact).

Proves ``write_jsonl`` drops censored rows by default, honours ``drop_censored=False``,
creates the ``data/research/`` parent, and round-trips the full row schema. Named
``test_hl_*`` so the ``make test-hl`` ``-k "test_hl"`` gate collects it.
"""

from __future__ import annotations

import json

from research.label_row import LabeledRow
from research.label_writer import write_jsonl

_REQUIRED_KEYS = {
    "features", "y", "t0_ms", "t1_ms", "symbol", "side", "setup_id", "regime",
    "entry_px", "stop_px", "target_px", "gross_r", "net_r", "cost_r",
    "exit_reason", "bars_held", "complete", "variant",
}


def _row(*, y: int = 1, complete: bool = True, t1_ms: int = 120_000) -> LabeledRow:
    return LabeledRow(
        features={"adx_1m": 30.0, "ema9_5m": 101.0, "symbol": "BTC"},
        y=y,
        t0_ms=60_000,
        t1_ms=t1_ms,
        symbol="BTC",
        side="LONG",
        setup_id="hl_trend_continuation",
        regime="TRENDING",
        entry_px=100.0,
        stop_px=99.0,
        target_px=102.0,
        gross_r=2.0,
        net_r=1.88,
        cost_r=0.12,
        exit_reason="target_hit",
        bars_held=2,
        complete=complete,
    )


def test_hl_writer_drops_censored(tmp_path) -> None:
    """Two complete + one censored → only the two complete rows persist."""
    path = tmp_path / "data" / "research" / "labels.jsonl"
    rows = [_row(), _row(y=0), _row(complete=False, t1_ms=60_000)]

    written = write_jsonl(rows, path)

    assert written == 2
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert all(json.loads(line)["complete"] is True for line in lines)


def test_hl_writer_keeps_all_when_drop_false(tmp_path) -> None:
    path = tmp_path / "labels.jsonl"
    rows = [_row(), _row(complete=False)]

    written = write_jsonl(rows, path, drop_censored=False)

    assert written == 2
    assert len(path.read_text(encoding="utf-8").splitlines()) == 2


def test_hl_writer_creates_parent_dir(tmp_path) -> None:
    """The data/research/ parent is created on demand (AC5)."""
    path = tmp_path / "fresh" / "nested" / "labels.jsonl"
    assert not path.parent.exists()

    write_jsonl([_row()], path)

    assert path.exists()


def test_hl_writer_roundtrip_schema(tmp_path) -> None:
    """Each line carries the full row schema incl. nested features + variant tag."""
    path = tmp_path / "labels.jsonl"
    write_jsonl([_row()], path)

    record = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    assert set(record) == _REQUIRED_KEYS
    assert record["variant"] == "bt_trackA"
    assert record["features"]["adx_1m"] == 30.0
    assert record["y"] == 1
