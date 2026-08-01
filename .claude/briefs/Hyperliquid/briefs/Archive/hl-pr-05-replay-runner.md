# Brief: HL-PR-05 Replay Runner (Virtual Clock + Deterministic Ordering)
**Spec:** N/A  **Date:** 2026-03-05

## Acceptance criteria
1. Events from all streams are emitted in strict `exchange_ts` ascending order.
2. Tie-breaking when two events share `exchange_ts`: stream priority order = trades(0) < l2Book(1) < bbo(2) < candle(3) < activeAssetCtx(4).
3. Missing JSONL.gz files for a symbol/date combination are skipped with a `WARNING` log; replay continues.
4. Golden run: processing `tests/fixtures/golden_replay_btc_2026-01-01.jsonl.gz` via replay produces the same ordered event list across 3 consecutive runs.
5. Replay throughput ≥ 10,000 events/s on a single core (measured in test).
6. `tests/unit/test_hl_replay.py` passes.

## Files to modify
_(none — all files are new)_

## Files to create
- `src/backtest/__init__.py` — empty package stub
- `src/backtest/replay.py` — `ReplayRunner` class; heap-based multi-stream merge
- `tests/backtest/__init__.py` — empty package stub
- `tests/unit/test_hl_replay.py` — inline JSONL.gz fixtures; all 6 acceptance criteria
- `tests/fixtures/golden_replay_btc_2026-01-01.jsonl.gz` — 200-event hand-crafted golden dataset (Trade events for BTC)

## New interfaces

```python
# src/backtest/replay.py

STREAM_PRIORITY: dict[str, int] = {
    "trades": 0,
    "l2Book": 1,
    "bbo": 2,
    "candle": 3,
    "activeAssetCtx": 4,
}

STREAM_EVENT_CLASS: dict[str, type] = {
    "trades": Trade,
    "l2Book": L2Book,
    "candle": Candle,
    "activeAssetCtx": OI,
    # "bbo" intentionally absent — no domain type; skip during emission
}

class ReplayRunner:
    def __init__(self, data_dir: str) -> None:
        """
        data_dir: path to the per-stream root, i.e. data/raw/hyperliquid/
        Files are expected at: {data_dir}/{stream}/{symbol}/{YYYY-MM-DD}.jsonl.gz
        """

    def replay(
        self,
        symbols: list[str],
        date_range: tuple[date, date],
        on_event_cb: Callable[[Trade | L2Book | Candle | OI], None],
    ) -> None:
        """
        Merge all streams for each symbol across the date range and emit
        canonical domain events to on_event_cb in strict exchange_ts order.
        Skips missing files (WARNING log). Skips streams with no domain class (bbo).
        """

    def _load_stream(self, stream: str, symbol: str, dt: date) -> list[dict]:
        """
        Read {data_dir}/{stream}/{symbol}/{dt:%Y-%m-%d}.jsonl.gz.
        Returns list of dicts (one per JSONL line).
        Returns [] and emits WARNING if file missing.
        Raises on corrupt gzip/JSON (let it propagate).
        """
```

**Heap tuple structure (internal):**
```python
# heapq entry: (exchange_ts, stream_priority, seq_num, event_dict, stream_name)
# seq_num: monotonically increasing int across all loaded events → stable sort within same ts+priority
```

**Event reconstruction (internal):**
```python
# For each heap entry, after popping:
cls = STREAM_EVENT_CLASS.get(stream_name)
if cls is None:
    continue   # skip bbo and any unknown streams
event = cls.from_dict(event_dict)   # _snapshot field in dict is silently ignored by from_dict
on_event_cb(event)
```

## Test plan

**`tests/unit/test_hl_replay.py`:**

### Test 1 — strict ordering
- Build in-memory JSONL.gz for `{tmpdir}/trades/BTC/2026-01-01.jsonl.gz`: 50 Trade dicts with ts in [1000, 2000, ..., 50000] step 1000 — but written in reverse order to the file.
- Build `{tmpdir}/l2Book/BTC/2026-01-01.jsonl.gz`: 50 L2Book dicts with ts interleaved [1500, 2500, ...].
- Run `ReplayRunner(tmpdir).replay(["BTC"], (date(2026,1,1), date(2026,1,1)), cb)`.
- Assert emitted `exchange_ts` list is strictly ascending.
- Assert total emitted count == 100.

### Test 2 — tie-breaking
- Write 3 events all with `exchange_ts=5000` across streams: one Trade, one L2Book, one Candle.
- Assert emitted order: Trade → L2Book → Candle.

### Test 3 — missing file skipped
- Create only `trades/BTC/2026-01-01.jsonl.gz`; `l2Book/BTC/2026-01-01.jsonl.gz` intentionally absent.
- Run replay with `caplog` (log level WARNING).
- Assert replay completes without exception.
- Assert exactly one `WARNING` log entry containing "l2Book" or the missing path.
- Assert all 50 Trade events are still emitted.

### Test 4 — golden run determinism
- Load `tests/fixtures/golden_replay_btc_2026-01-01.jsonl.gz` as bytes.
- Write those bytes to `{tmpdir}/trades/BTC/2026-01-01.jsonl.gz`.
- Run replay 3 times; collect list of `(type(e).__name__, e.exchange_ts)` tuples for each run.
- Assert all three lists are identical (`list1 == list2 == list3`).

### Test 5 — throughput ≥ 10k events/s
- Generate 10,000 Trade dicts with sequential `exchange_ts` into a single JSONL.gz file.
- Write to `{tmpdir}/trades/BTC/2026-01-01.jsonl.gz`.
- Record `time.perf_counter()` before and after `replay()`.
- Assert elapsed < 1.0 second (10k events/s SLA).

## JSONL.gz format (as written by HL-PR-04)

Each line is a JSON-encoded dict produced by `event.to_dict()`, possibly with an added `"_snapshot": True` key for snapshot events. The `from_dict()` implementations on each domain class read only their expected keys; `_snapshot` is silently ignored.

Example Trade line:
```json
{"exchange_ts": 1735689600000, "market": "BTC", "side": "LONG", "price": 95000.0, "qty": 0.01, "trade_id": "abc123"}
```

Example with snapshot annotation:
```json
{"exchange_ts": 1735689600000, "market": "BTC", "bids": [[94999.0, 1.5]], "asks": [[95001.0, 2.0]], "_snapshot": true}
```

## Golden fixture construction

`tests/fixtures/golden_replay_btc_2026-01-01.jsonl.gz` — 200 Trade events for market "BTC":
- `exchange_ts` values: `1735689600000 + i * 1000` for `i` in `range(200)` (1 event per second, span ~3.3 min).
- `side`: alternating "LONG" / "SHORT" (i % 2 == 0 → "LONG").
- `price`: 95000.0 + i * 0.5.
- `qty`: 0.01.
- `trade_id`: f"golden_{i:04d}".
- Write lines in **shuffled order** so the replay runner must actually sort them; final emitted order must be strictly ascending by `exchange_ts`.

Generate the fixture in a helper script or inline in a pytest fixture (use `io.BytesIO` + `gzip.GzipFile` + fixed `mtime=0` for byte-identical output across Python versions).

**Important — byte-identical gzip:**
Use `gzip.open(path, 'wb', mtime=0)` to suppress timestamp in gzip header. This ensures the file is byte-stable when committed to git.

## Implementation notes

### Imports required in `src/backtest/replay.py`
```python
import gzip, json, heapq, logging
from datetime import date
from pathlib import Path
from typing import Callable, Union
from domain import Trade, L2Book, Candle, OI
```

### Heap algorithm sketch
```python
heap: list[tuple] = []
seq = 0
for stream in STREAM_PRIORITY:
    priority = STREAM_PRIORITY[stream]
    for symbol in symbols:
        for dt in _date_iter(date_range):
            events = self._load_stream(stream, symbol, dt)
            for ev in events:
                ts = int(ev["exchange_ts"])
                heapq.heappush(heap, (ts, priority, seq, ev, stream))
                seq += 1

while heap:
    ts, priority, seq_num, ev, stream = heapq.heappop(heap)
    cls = STREAM_EVENT_CLASS.get(stream)
    if cls is None:
        continue
    on_event_cb(cls.from_dict(ev))
```

### _load_stream implementation
```python
def _load_stream(self, stream: str, symbol: str, dt: date) -> list[dict]:
    path = Path(self.data_dir) / stream / symbol / f"{dt:%Y-%m-%d}.jsonl.gz"
    if not path.exists():
        logging.warning("Replay: missing file %s — skipping", path)
        return []
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
```

## Do not touch
- `src/domain/` — no changes to event types or from_dict implementations
- `src/venues/` — replay is read-only; no WS client interaction
- `src/storage/` — raw_writer is HL-PR-04; do not modify
- `src/market_data/` — collector is HL-PR-04; do not modify
- `src/redis_layer/` — replay has no Redis dependency
- `tests/conftest.py` — no shared fixtures needed
- Any Polymarket source files

## Pre-conditions / notes
- **HL-PR-04 status:** HL-PR-04 (raw_writer) may still be in-flight. This PR has no import dependency on it — replay only reads files from disk. The JSONL format is locked by HL-PR-04's spec and confirmed above.
- **`from_dict()` safety:** All domain event `from_dict()` implementations read only named keys; extra keys like `_snapshot` are silently ignored. Confirmed by reading `src/domain/events.py`.
- **bbo stream:** `normalize_message` returns `None` for bbo; HL-PR-04's collector will not write bbo files. The priority entry for bbo (2) is forward-compatible only; `_load_stream` will hit "missing file" and log WARNING if bbo dirs don't exist — this is acceptable and expected.
- **No Redis, no network:** `ReplayRunner` is entirely file-based. Tests need no fakeredis or mocks beyond a tmpdir.
- **`tests/fixtures/` directory:** Does not exist yet — the test or a conftest fixture must create the golden gzip. Prefer creating it inline in the test with `io.BytesIO` rather than a committed binary, OR commit the gzip with `mtime=0` for stable hashing. Either approach is valid; committed fixture is preferred for determinism.
- PYTHONPATH=src required (use `make test-hl` or `make test-unit`).
