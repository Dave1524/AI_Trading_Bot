"""JSONL writer for the net-of-fee labeled dataset (RESEARCH-001 §3 S2 artifact).

Research-only (§9). Persists one compact JSON object per ``LabeledRow`` under
``data/research/`` (dependency-free — stdlib ``json``, no parquet toolchain). Censored
rows (``complete=False``) have no realized barrier outcome, so they are dropped by
default. Returns the number of rows actually written.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path

from research.label_row import LabeledRow


def write_jsonl(rows: Iterable[LabeledRow], path: str | Path, *, drop_censored: bool = True) -> int:
    """Write ``rows`` as JSONL to ``path``; drop censored rows. Returns rows written."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    with target.open("w", encoding="utf-8") as handle:
        for row in rows:
            if drop_censored and not row.complete:
                continue
            handle.write(json.dumps(row.to_dict()) + "\n")
            written += 1
    return written
