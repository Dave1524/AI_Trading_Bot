# PR Title
HL-PR-04: Raw Writer + Manifest + Dedupe Rules

## Description
Implement `src/storage/raw_writer.py` for durable raw event storage: per-stream, per-symbol, per-day JSONL.gz files with automatic UTC-midnight rotation, an integrity manifest (schema version, record count, SHA-256), and trade-ID deduplication via a Redis set with a 1-hour TTL. Snapshot events are annotated with `_snapshot: true` but are never deduped. The `MarketDataCollector` wires the WS client output through normalisation, deduplication, raw writing, and Redis Stream publishing in a single consumer loop.

## Acceptance Criteria
1. Files written to `data/raw/hyperliquid/{stream}/{symbol}/{YYYY-MM-DD}.jsonl.gz` (UTC date).
2. Manifest written to `data/raw/hyperliquid/{stream}/{symbol}/{YYYY-MM-DD}.manifest.json` containing `{schema_version, records, sha256, captured_at}`.
3. Duplicate trade IDs detected via Redis set `hl:dedupe:{stream}:{symbol}` with TTL=3600s → silently dropped; `dup_count` counter incremented.
4. Events where `isSnapshot=True` are written with `"_snapshot": true` annotation and are NOT checked against dedupe set.
5. File rotation happens at UTC midnight; previous file is gzipped and its manifest is flushed.
6. If collector loop stalls >30s without a new event, set `system:data_stale = "1"` in Redis.
7. `tests/unit/test_hl_raw_writer.py` asserts all six criteria above.

## Files to Change / Create
**Create:**
- `src/storage/raw_writer.py` — `RawWriter(base_dir: str, redis_ops: RedisOperations)`: `write(stream, symbol, event_dict)`, `rotate_if_needed()`, `flush_manifest()`, `get_stats() → dict`
- `src/market_data/__init__.py` — package stub
- `src/market_data/collector.py` — `MarketDataCollector(ws_client, raw_writer, redis_ops)`: `start()`, `stop()`, `_on_message(event)`, `_check_staleness()`
- `tests/unit/test_hl_raw_writer.py` — tmp dir fixture; assert JSONL.gz written, manifest correct, dedupe works

## Test Plan
- **Unit:** `tests/unit/test_hl_raw_writer.py`
  - Write 3 events for `trades/BTC`; assert file exists and line count = 3
  - Write duplicate `trade_id`; assert line count stays 3; `get_stats()["dup_count"] == 1`
  - Write event with `_snapshot=True`; assert line count = 4 (snapshot not deduped)
  - Call `flush_manifest()`; read manifest JSON; assert `records == 4`
  - Assert `sha256` in manifest is correct SHA-256 of the uncompressed JSONL content
  - Mock `datetime.utcnow()` to cross midnight; assert rotation creates new file

## Risk Notes (§6)
- Staleness flag (`system:data_stale = "1"`) is a critical safety gate shared with the existing Polymarket system. Must use the same Redis key schema.
- SHA-256 in manifest is required by HL-PR-12 (Decision Ledger) to prevent cross-run data leakage in backtests.

## Links to Relevant PLAN Sections
- §4 Week 1 Day 4: "Raw writer JSONL.gz rotation + manifest; dedupe rules; handle isSnapshot on reconnect"
- §9 Storage plan (Raw: authoritative per-stream per-symbol per-day)
- §11 First Implementation Tasks item 4
