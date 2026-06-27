"""Read-through disk cache for raw OHLC provider responses — RESEARCH-001 Track-B (§9).

Research-only: never imported by the live bot/engine. A fetched provider window is a
deterministic function of its ``[start, end)`` key, so caching the raw response lets a
re-run replay the dataset entirely offline (no second API hit). Stored as plain JSON
under ``data/research/cache/`` — stdlib only, no columnar toolchain.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path


def cached_fetch(cache_dir: str | Path, key: str, fetch_fn: Callable[[], list]) -> list:
    """Return ``{cache_dir}/{key}.json`` if present, else fetch, persist, and return.

    ``fetch_fn`` is called at most once per key — a hit never re-runs it, so repeated
    label runs over the same window never re-hit the provider.
    """
    path = Path(cache_dir) / f"{key}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    raw = fetch_fn()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(raw), encoding="utf-8")
    return raw
