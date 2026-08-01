# Brief: HL-PR-04 Raw Writer + Manifest + Dedupe Rules
**Spec:** N/A (Hyperliquid sprint)  **Date:** 2026-03-05

## Acceptance criteria
1. Files written to `data/raw/hyperliquid/{stream}/{symbol}/{YYYY-MM-DD}.jsonl.gz` (UTC date).
2. Manifest written to `data/raw/hyperliquid/{stream}/{symbol}/{YYYY-MM-DD}.manifest.json` containing `{schema_version, records, sha256, captured_at}`.
3. Duplicate trade IDs detected via Redis set `hl:dedupe:{stream}:{symbol}` with TTL=3600s → silently dropped; `dup_count` counter incremented.
4. Events where `isSnapshot=True` are written with `"_snapshot": true` annotation and are NOT checked against dedupe set.
5. File rotation happens at UTC midnight; previous file is gzipped and its manifest is flushed.
6. If collector loop stalls >30s without a new event, set `system:data_stale = "1"` in Redis.
7. `tests/unit/test_hl_raw_writer.py` asserts all six criteria above.

## Files to modify
- `src/redis_layer/keys.py` — add `hl_dedupe(stream, symbol) → str` and `hl_stream(symbol, event_type) → str`; update `KEY_REGISTRY`
- `src/redis_layer/operations.py` — add `set_add(key, member) → bool` and `set_is_member(key, member) → bool` (generic Redis set ops)

## Files to create
- `src/storage/raw_writer.py` — `RawWriter` class (see interface below)
- `src/market_data/__init__.py` — empty package stub
- `src/market_data/collector.py` — `MarketDataCollector` class (see interface below)
- `tests/unit/test_hl_raw_writer.py` — all unit tests (tmp dir; fakeredis)

## New interfaces

```python
# src/redis_layer/keys.py — additions
def hl_dedupe(stream: str, symbol: str) -> str:
    return f"hl:dedupe:{stream}:{symbol}"  # Redis SET, TTL=3600s

def hl_stream(symbol: str, event_type: str) -> str:
    return f"hl:stream:{symbol}:{event_type}"  # Redis Stream

# KEY_REGISTRY additions:
#   "hl:dedupe:{stream}:{symbol}": "set"
#   "hl:stream:{symbol}:{event_type}": "stream"


# src/redis_layer/operations.py — additions
def set_add(self, key: str, member: str) -> bool:
    """Add member to a Redis set. Returns True if newly added, False if already present."""
    # self._r.sadd(key, member)  →  int (1=added, 0=already existed)

def set_is_member(self, key: str, member: str) -> bool:
    """Return True if member is in the Redis set at key."""
    # self._r.sismember(key, member)


# src/storage/raw_writer.py
@dataclass
class _StreamState:
    date_str: str              # "YYYY-MM-DD" UTC; changes on rotation
    gz_path: str               # active .jsonl.gz file path
    gz_file: gzip.GzipFile     # open for append-write
    hasher: hashlib._Hash      # sha256, updated with each raw line
    record_count: int          # number of records written to this date's file

class RawWriter:
    """Durable raw-event writer: per-stream/symbol/day JSONL.gz + manifest + dedupe."""

    def __init__(self, base_dir: str, redis_ops: RedisOperations) -> None:
        # base_dir: root path, e.g. "data/raw/hyperliquid"
        # _states: dict[(stream, symbol), _StreamState]
        # _stats: {"write_count": int, "dup_count": int}

    def write(self, stream: str, symbol: str, event_dict: dict) -> None:
        """
        1. rotate_if_needed()
        2. Open state for (stream, symbol) if not already open.
        3. If not snapshot (event_dict has no "_snapshot" key) AND event_dict has "trade_id":
             dedupe_key = hl_dedupe(stream, symbol)
             if redis_ops.set_is_member(dedupe_key, trade_id):
                 _stats["dup_count"] += 1; return
             redis_ops.set_add(dedupe_key, trade_id)
             redis_ops.set_ttl(dedupe_key, 3600)
        4. Serialize: line = json.dumps(event_dict, separators=(",", ":")) + "\n"  (UTF-8 bytes)
        5. gz_file.write(line.encode("utf-8"))
        6. hasher.update(line.encode("utf-8"))
        7. state.record_count += 1
        8. _stats["write_count"] += 1
        """

    def rotate_if_needed(self) -> None:
        """
        For each (stream, symbol) in _states:
          current_date = datetime.utcnow().strftime("%Y-%m-%d")
          if state.date_str != current_date:
              state.gz_file.close()
              flush_manifest() for this stream+symbol only (pass state)
              _states.pop((stream, symbol))   # caller re-opens fresh on next write
        """

    def flush_manifest(self) -> None:
        """
        For each open (stream, symbol) state:
          sha256_hex = state.hasher.hexdigest()
          manifest = {
              "schema_version": 1,
              "records": state.record_count,
              "sha256": sha256_hex,
              "captured_at": datetime.utcnow().isoformat() + "Z",
          }
          Write to {base_dir}/{stream}/{symbol}/{state.date_str}.manifest.json (overwrite).
        """

    def get_stats(self) -> dict:
        """Return {"write_count": int, "dup_count": int}"""

    # Internal helper
    def _open_state(self, stream: str, symbol: str) -> _StreamState:
        """
        Create parent dirs; open .jsonl.gz file in append-binary mode (gzip.open).
        Initialize fresh sha256 hasher and record_count=0.
        Return _StreamState.
        """


# src/market_data/collector.py
class MarketDataCollector:
    """Wires WS client → normalize → dedupe → raw write → Redis Stream publish."""

    def __init__(
        self,
        ws_client: HLWebSocketClient,
        raw_writer: RawWriter,
        redis_ops: RedisOperations,
    ) -> None:
        # _last_event_ts: float = time.time()  (initialize to now so staleness starts fresh)
        # _running: bool = False

    async def start(self) -> None:
        """
        Set _running=True.
        Start background asyncio task: _staleness_loop().
        Call await ws_client.connect() — blocks until disconnect() called.
        """

    async def stop(self) -> None:
        """Set _running=False; await ws_client.disconnect()."""

    def _on_message(self, event, snapshot: bool = False) -> None:
        """
        Called by WS client on each received message.
        1. If event is None: return (normalize_message returns None for pong/bbo/unknown).
        2. self._last_event_ts = time.time()
        3. event_dict = event.to_dict()
        4. If snapshot: event_dict["_snapshot"] = True
        5. stream = type(event).__name__.lower()   e.g. "trade", "l2book", "candle", "oi"
        6. symbol = event.market
        7. self._raw_writer.write(stream, symbol, event_dict)
        8. Publish to Redis Stream:
             fields = {k: str(v) for k, v in event_dict.items()}
             self._redis_ops.stream_add(hl_stream(symbol, stream), fields, maxlen=10_000)
        """

    def _check_staleness(self) -> None:
        """If time.time() - _last_event_ts > 30.0: redis_ops.string_set(system_data_stale(), "1")."""

    async def _staleness_loop(self) -> None:
        """While _running: _check_staleness(); await asyncio.sleep(5.0)."""
```

## Test plan

### `tests/unit/test_hl_raw_writer.py`

All tests use `tmp_path` (pytest fixture) for `base_dir` and `fakeredis.FakeRedis` via `RedisClient` + `RedisOperations`.

```python
# Fixture
@pytest.fixture
def redis_ops():
    import fakeredis
    from redis_layer.client import RedisClient
    from redis_layer.operations import RedisOperations
    fake = fakeredis.FakeRedis(decode_responses=True)
    client = MagicMock(spec=RedisClient)
    client.client = fake
    return RedisOperations(client)

@pytest.fixture
def writer(tmp_path, redis_ops):
    return RawWriter(str(tmp_path), redis_ops)


# Test 1: Write 3 events → file exists with 3 lines
def test_write_3_events_creates_file(writer, tmp_path):
    for i in range(3):
        writer.write("trade", "BTC", {"price": 100 + i, "trade_id": str(i)})
    date = datetime.utcnow().strftime("%Y-%m-%d")
    gz_path = tmp_path / "trade" / "BTC" / f"{date}.jsonl.gz"
    assert gz_path.exists()
    import gzip
    lines = gzip.open(gz_path, "rt").readlines()
    assert len(lines) == 3


# Test 2: Duplicate trade_id → line count stays 3; dup_count == 1
def test_duplicate_trade_id_dropped(writer):
    writer.write("trade", "BTC", {"trade_id": "abc", "price": 1})
    writer.write("trade", "BTC", {"trade_id": "abc", "price": 2})  # dup
    writer.write("trade", "BTC", {"trade_id": "xyz", "price": 3})
    # Only 2 unique trade_ids → 2 lines written
    date = datetime.utcnow().strftime("%Y-%m-%d")
    # verify stats
    assert writer.get_stats()["dup_count"] == 1
    assert writer.get_stats()["write_count"] == 2


# Test 3: Snapshot event → line count = 4 (snapshot bypasses dedupe)
def test_snapshot_not_deduped(writer):
    writer.write("trade", "BTC", {"trade_id": "abc", "price": 1})
    writer.write("trade", "BTC", {"trade_id": "abc", "price": 2, "_snapshot": True})  # same ID but snapshot
    writer.write("trade", "BTC", {"trade_id": "xyz", "price": 3})
    writer.write("trade", "BTC", {"trade_id": "xyz", "price": 4, "_snapshot": True})
    # 4 writes total: abc (new), abc (snapshot, not deduped), xyz (new), xyz (snapshot, not deduped)
    assert writer.get_stats()["write_count"] == 4
    assert writer.get_stats()["dup_count"] == 0


# Test 4: flush_manifest → manifest JSON contains records == N
def test_flush_manifest_records_count(writer):
    for i in range(4):
        writer.write("trade", "BTC", {"trade_id": str(i), "price": i})
    writer.flush_manifest()
    date = datetime.utcnow().strftime("%Y-%m-%d")
    import json, pathlib
    manifest_path = pathlib.Path(writer._base_dir) / "trade" / "BTC" / f"{date}.manifest.json"
    assert manifest_path.exists()
    data = json.loads(manifest_path.read_text())
    assert data["records"] == 4
    assert data["schema_version"] == 1
    assert "sha256" in data
    assert "captured_at" in data


# Test 5: SHA-256 in manifest matches hash of uncompressed JSONL bytes
def test_manifest_sha256_correct(writer, tmp_path):
    events = [{"trade_id": str(i), "val": i} for i in range(3)]
    for e in events:
        writer.write("trade", "BTC", e)
    writer.flush_manifest()
    date = datetime.utcnow().strftime("%Y-%m-%d")
    import gzip, hashlib, json, pathlib
    gz_path = tmp_path / "trade" / "BTC" / f"{date}.jsonl.gz"
    raw_bytes = gzip.open(gz_path, "rb").read()
    expected_sha = hashlib.sha256(raw_bytes).hexdigest()  # NOTE: sha256 of uncompressed content
    manifest = json.loads((tmp_path / "trade" / "BTC" / f"{date}.manifest.json").read_text())
    assert manifest["sha256"] == expected_sha


# Test 6: Rotation at midnight → new file created
def test_rotation_creates_new_file(writer, tmp_path):
    from unittest.mock import patch
    import datetime as dt

    # Write event on "day 1"
    day1 = "2026-03-05"
    day2 = "2026-03-06"

    with patch("storage.raw_writer.datetime") as mock_dt:
        mock_dt.utcnow.return_value = dt.datetime(2026, 3, 5, 23, 59, 59)
        mock_dt.utcnow.return_value.strftime = lambda fmt: day1
        writer.write("trade", "BTC", {"trade_id": "a", "price": 1})

    # Advance to day 2 and write again
    with patch("storage.raw_writer.datetime") as mock_dt:
        mock_dt.utcnow.return_value = dt.datetime(2026, 3, 6, 0, 0, 1)
        mock_dt.utcnow.return_value.strftime = lambda fmt: day2
        writer.rotate_if_needed()
        writer.write("trade", "BTC", {"trade_id": "b", "price": 2})

    day1_path = tmp_path / "trade" / "BTC" / f"{day1}.jsonl.gz"
    day2_path = tmp_path / "trade" / "BTC" / f"{day2}.jsonl.gz"
    assert day1_path.exists()
    assert day2_path.exists()


# Test 7: Staleness flag set when no events for >30s
def test_staleness_flag_set(redis_ops, tmp_path):
    from redis_layer.keys import system_data_stale
    from market_data.collector import MarketDataCollector
    from unittest.mock import MagicMock
    raw_writer = RawWriter(str(tmp_path), redis_ops)
    ws_client = MagicMock()
    collector = MarketDataCollector(ws_client, raw_writer, redis_ops)
    collector._last_event_ts = time.time() - 31  # pretend stale
    collector._check_staleness()
    assert redis_ops.string_get(system_data_stale()) == "1"
```

### Implementation note for SHA-256 test (Test 5)
The `sha256` in the manifest is the SHA-256 of the **uncompressed** JSONL content (the raw bytes fed to the hasher, before gzip). The gzip file contains compressed bytes. The test reads the gzip-decompressed bytes and hashes those — this must match the manifest sha256. Internally, `RawWriter` updates the hasher with the same bytes it writes to the gzip stream.

## Do not touch
- `src/contracts/` — Polymarket contracts; no changes
- `src/agents/`, `src/executor/`, `src/risk/` — Polymarket agents
- `src/config/schema.py`, `src/config/loader.py` — GlobalConfig untouched
- `src/domain/` — read-only; import types only
- `src/venues/hyperliquid/` — HL-PR-02/03 output; do not modify any existing files
- `src/storage/database.py`, `trade_repo.py`, `schema.py`, `strategist_repo.py`, `pattern_repo.py`, `migration.py` — Polymarket storage; untouched
- Any existing Polymarket test files
- `tests/unit/test_hl_*.py` (HL-PR-01/02/03 test files) — do not modify

## Pre-conditions / notes
- **HL-PR-03 already merged**: `src/venues/hyperliquid/ws_client.py` and `normalize.py` exist. `HLWebSocketClient.on_message_cb` is called as `on_message_cb(event, snapshot=bool)` where `event` may be `None` (for pong/bbo/unknown channels).
- **`domain.events.*` all have `.to_dict() → dict`** — used in collector to serialize events.
- **`RedisOperations` has `set_ttl(key, ttl_sec)`** already (no need to add).
- **gzip writing**: use `gzip.open(path, "ab")` (append-binary) so files survive process restart. For SHA-256, the hasher must be updated with the same uncompressed bytes written to gzip.
- **SHA-256 of uncompressed content**: `RawWriter` hashes the raw JSONL bytes (before compression). The test verifies this by decompressing the file and hashing the result — these must match.
- **Rotation implementation**: `rotate_if_needed()` checks `datetime.utcnow().strftime("%Y-%m-%d")` against each state's `date_str`. If different, close the gz file, write manifest, remove from `_states`. Next `write()` call re-opens a fresh state for the new date.
- **Manifest `captured_at`**: ISO-8601 UTC timestamp of when `flush_manifest()` runs, e.g. `"2026-03-05T12:00:00Z"`.
- **`schema_version`**: always `1` for this PR (future schema changes bump this).
- **`MarketDataCollector._on_message` stream name**: `type(event).__name__.lower()` → `"trade"`, `"l2book"`, `"candle"`, `"oi"`, etc.
- **Redis Stream publish**: `redis_ops.stream_add(hl_stream(symbol, stream), fields, maxlen=10_000)` — all field values must be strings (use `str(v)`).
- **Staleness key**: reuse existing `system_data_stale()` from `redis_layer.keys` — same key as Polymarket staleness gate.
- **`set_add` / `set_is_member` in RedisOperations**: wrap `self._r.sadd` and `self._r.sismember` in try/except RedisError, same pattern as all other operations in the class. Add error logging.
- **No `__init__` import changes needed for `src/storage/`** — `raw_writer.py` is a new module in the package; the existing `__init__.py` imports nothing so just creating the file is sufficient.
- **`src/market_data/__init__.py`**: empty file only (package stub). No exports needed for this PR.
- **Run tests**: `make test-hl` (runs `tests/unit/test_hl_*.py`). Full suite: `make test`.
- **`fakeredis`** supports `sadd` and `sismember` natively — no special setup needed.
- **Rotation test mock strategy**: patch `storage.raw_writer.datetime` (the `datetime` class imported in the module). The `strftime` call is on the return value of `utcnow()`. Use `side_effect` on `utcnow` rather than patching `return_value.strftime` to keep the test clean.
