"""Label JSONL reader tests — RESEARCH-001 §3 S2 (round-trip with the writer).

Proves ``read_jsonl`` is the faithful inverse of ``write_jsonl``: every serialized field
round-trips and the writer's drop-censored semantics are preserved. Named ``test_hl_*`` so the
``make test-hl`` ``-k "test_hl"`` gate collects it. Stdlib + ``tmp_path`` only — no dataset.
"""

from __future__ import annotations

from research.label_reader import read_jsonl
from research.label_row import LabeledRow
from research.label_writer import write_jsonl


def _row(*, y: int = 1, complete: bool = True, t0: int = 0) -> LabeledRow:
    return LabeledRow(
        features={"atr_1m": 50.0, "ema9_1m": 100.0, "adx_1m": 25.0},
        y=y,
        t0_ms=t0,
        t1_ms=t0 + 500,
        symbol="BTC",
        side="LONG",
        setup_id="hl_trend_continuation",
        regime="TRENDING",
        entry_px=100.0,
        stop_px=99.0,
        target_px=102.0,
        gross_r=1.5,
        net_r=1.2,
        cost_r=0.3,
        exit_reason="target_hit",
        bars_held=4,
        complete=complete,
    )


def test_hl_research_label_reader_round_trips_all_fields(tmp_path) -> None:
    rows = [_row(y=1, t0=0), _row(y=0, t0=1000)]
    path = tmp_path / "labels.jsonl"
    write_jsonl(rows, path)

    loaded = read_jsonl(path)

    assert [r.to_dict() for r in loaded] == [r.to_dict() for r in rows]


def test_hl_research_label_reader_skips_censored_dropped_by_writer(tmp_path) -> None:
    rows = [_row(complete=True, t0=0), _row(complete=False, t0=1000)]
    path = tmp_path / "labels.jsonl"
    written = write_jsonl(rows, path)  # drops the censored row

    loaded = read_jsonl(path)

    assert written == 1
    assert len(loaded) == 1
    assert loaded[0].complete is True


def test_hl_research_label_reader_ignores_blank_lines(tmp_path) -> None:
    path = tmp_path / "labels.jsonl"
    write_jsonl([_row()], path)
    with path.open("a", encoding="utf-8") as handle:
        handle.write("\n   \n")

    assert len(read_jsonl(path)) == 1
