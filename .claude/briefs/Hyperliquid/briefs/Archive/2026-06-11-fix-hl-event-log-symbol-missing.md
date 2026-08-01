# Diagnosis: `HLEventLogEntry` missing `symbol` field — entire snapshot rejected
**Track:** Hyperliquid  **Date:** 2026-06-11
**Reported symptom:** Dashboard shows no data — MARK/ORACLE/24H/VOL/FUNDING all "–", LOADING and ERROR badges, SPREAD/VWAP/EMA20/IMBALANCE all "–", Entry Readiness UNKNOWN.

## Reproduction

Open `http://localhost:8000/hyperliquid` and check browser console:

```
HL snapshot schema mismatch — skipping tick ZodError:
  expected: "string", path: ["eventLog", 0, "symbol"]  (×15)
```

Or hit the bootstrap directly and confirm `symbol` is absent from `eventLog` entries:

```bash
curl -s "http://localhost:8000/api/hl/bootstrap?symbol=BTC" | \
  python3 -c "import json,sys; el=json.load(sys.stdin)['eventLog']; print(list(el[0].keys()))"
# ['id', 'timestamp', 'kind', 'level', 'title', 'detail', 'status', 'reasonCode']
# 'symbol' is missing
```

## Root cause

A schema contract split introduced in two separate commits:

- **`f080a9f`** (`feat(hl): add symbol to event log entries for multi-symbol clarity`) added `symbol: z.string()` to `hlEventLogEntrySchema` in `frontend/schemas/hyperliquid.ts:165`.
- **`src/dashboard_api/models/hl_terminal_models.py`** was not updated — `HLEventLogEntry` has no `symbol` field.

The builder functions (`event_log()`, `_entry_event()`, `_exit_event()`, `_partial_exit_event()`) all include `"symbol": symbol` in the raw dict. FastAPI serializes the response through the `HLSnapshotResponse` Pydantic model → `eventLog: list[HLEventLogEntry]` → Pydantic strips unknown fields → `symbol` is dropped on the wire.

The frontend Zod parse of the bootstrap and every SSE stream tick then fails on the missing field. The error handler in `applyHyperliquidSnapshot` logs "skipping tick" and aborts — the store is never populated, leaving every rendered field at its default "–".

## Data flow trace

```
snapshot_views.event_log() → builds dicts WITH "symbol"
  → HLEventLogEntry (Pydantic) → strips "symbol" (not in model) → wire has no symbol
  → hlEventLogEntrySchema (Zod) → FAILS: "expected string" at eventLog[N].symbol
  → applyHyperliquidSnapshot() → skips entire tick
  → Zustand store never updated
  → SystemRibbon, EntryReadinessCard, MarketStatsRow → render defaults ("–")
```

## Affected files

- `src/dashboard_api/models/hl_terminal_models.py:73` — `HLEventLogEntry` missing `symbol: str`

## Suggested fix

Add `symbol: str` to `HLEventLogEntry`:

```python
class HLEventLogEntry(BaseModel):
    id: str
    timestamp: int
    symbol: str          # ← add this line
    kind: Literal[
        "signal", "entry", "exit", "protect", "reject", "suppress", "order", "system"
    ]
    level: Literal["info", "success", "warn", "error"]
    title: str
    detail: str | None
    status: str | None
    reasonCode: str | None = None
```

No frontend change needed — the schema already expects `symbol`.

## Regression test

`tests/unit/test_hl_terminal_models.py` — add a test asserting that a serialized `HLEventLogEntry` round-trips with `symbol` present:

```python
def test_event_log_entry_includes_symbol():
    entry = HLEventLogEntry(
        id="signal-BTC-test",
        timestamp=1000,
        symbol="BTC",
        kind="signal",
        level="info",
        title="LONG signal",
        detail="test_setup",
        status="ready",
    )
    assert entry.model_dump()["symbol"] == "BTC"
```

## Related concerns

- The frontend `applyHyperliquidSnapshot` error path silently swallows the entire snapshot when any single field fails. This means a future single-field mismatch will again blank the whole dashboard with no user-visible error. Consider a partial-apply fallback or at minimum a visible toast when Zod validation fails.
