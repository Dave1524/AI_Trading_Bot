"""JSONL reader for the net-of-fee labeled dataset (RESEARCH-001 §3 S2 artifact).

Research-only (§9). The faithful counterpart to ``label_writer.write_jsonl``: rehydrates one
``LabeledRow`` per JSON line so the meta-labeler and its CPCV harness can consume a dataset the
Track-A/B generator produced. Stdlib ``json`` only — no parquet/pandas toolchain. Blank lines are
skipped; the writer already dropped censored rows, so every line is a complete labeled trade.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

from research.label_row import LabeledRow


def read_jsonl(path: str | Path) -> list[LabeledRow]:
    """Read a labeled JSONL file into ``LabeledRow``s (one row per non-blank line)."""
    return list(_iter_rows(Path(path)))


def _iter_rows(path: Path) -> Iterator[LabeledRow]:
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield LabeledRow(**json.loads(line))
