# Diagnosis: Trading halted while HL streams look live (`system:data_stale` stuck)

**Track:** Shared (Polymarket agents + Hyperliquid both use `system:data_stale`)  
**Date:** 2026-03-20  
**Reported symptom:** Trading is halted and the data feed appears stale.

## Reproduction

1. Inspect Redis:
   ```bash
   redis-cli GET system:data_stale
   redis-cli TTL system:data_stale
   ```
2. Observed in this environment:
   - `GET` → `1` (trading halted path active)
   - `TTL` → `-1` (key exists **without** expiry)
3. HL market data was still present (e.g. `XRANGE hl:stream:BTC:trade - + COUNT 1` showed a recent entry; multiple `hl:stream:*` keys exist).
4. Polymarket-side agents were still heartbeating (`system:health:data_pipeline`, `ta`, `executor` reported `RUNNING`).

## Root cause

`system:data_stale` is the **single halt flag** for the Polymarket critical path (TA skips cycle when `"1"`; executor also gates on it). Several subsystems can set it to `"1"`, but **only the Polymarket `PipelineAgent` routinely writes `"0"`** when it considers Gamma/price data fresh.

Two HL-related writers set `"1"` **without TTL** and **never clear the flag** when conditions recover:

1. **`SystemClock.skew_ok()`** (`src/domain/clock.py`): when `|EMA offset| > threshold_ms` (default 500ms), it logs and calls `redis_ops.string_set("system:data_stale", "1")`. When skew is OK again, it **does not** set the key back to `"0"`.
2. **`MarketDataCollector._check_staleness()`** (`src/market_data/collector.py`): if no WS event for &gt;30s, it sets `"1"`. When events resume, it **does not** set `"0"`.

`RedisOperations.string_set` uses plain Redis `SET` with `ex=ttl` only when `ttl` is passed (`src/redis_layer/operations.py`). Clock and collector omit TTL → **persistent** `"1"`.

By contrast, `PipelineAgent` sets the value then calls `set_ttl(..., stale_data_threshold_sec * 3)` (`src/data_pipeline/pipeline_agent.py`), so keys it last touched should normally show a **positive TTL**. Observed **TTL -1** strongly suggests the key was last written by **clock or collector** (or manual `SET`), not by the pipeline’s last full update cycle—or the pipeline’s TTL was **removed** when a later plain `SET` from HL code overwrote the key (Redis `SET` clears existing TTL unless `KEEPTTL`).

**Net effect:** A transient clock-skew trip or a short HL feed gap can flip the **global** halt flag to `"1"` and leave it there indefinitely even after HL (and Poly) data are healthy again. The UI/API surface “stale” off this key while streams still receive events.

## Data flow trace

```
Hyperliquid WS / Polymarket pipeline
  → HL: HLTradingAgent._on_message → SystemClock.update_from_exchange + skew_ok()
       → if skew bad: Redis SET system:data_stale=1 (no TTL)  [BREAK: no clear on recovery]
  → Poly: PipelineAgent.run_cycle → string_set(stale) + expire(3×threshold)
       → only writer that sets "0" when fresh
  → TA Agent: string_get(system:data_stale) == "1" → skip cycle ("Data stale")
  → Executor: stale → skip / reject path with reason data_stale
  → Dashboard HL routes: treat stale flag as trading_halted
```

**Break point:** After any `skew_ok()` failure or collector staleness, **`system:data_stale` is not cleared by HL code**; Polymarket pipeline may not run or may not overwrite the key before the next HL `SET` removes TTL.

## Affected files

- `src/domain/clock.py` — `skew_ok()` writes `"1"` on failure; no symmetric `"0"` on success.
- `src/market_data/collector.py` — `_check_staleness()` writes `"1"`; no `"0"` when `_last_event_ts` is fresh again.
- `src/data_pipeline/pipeline_agent.py` — sole production path that sets `"0"` when `is_stale` is false; TTL can be stripped if another component does a plain `SET` on the same key afterward.
- `src/agents/hl_agent.py` — calls `skew_ok()` on every message with `exchange_ts` (wires clock to shared key).
- `src/agents/ta_agent.py` — returns early when `stale_val == "1"` (symptom: “no TA / stale feed”).
- `src/agents/executor_agent.py` — reads `system_data_stale()` for halt behaviour.

## Suggested fix

Pick one coherent strategy (product decision):

1. **Clear on recovery (minimal):** In `SystemClock.skew_ok()`, when `abs(offset) <= threshold`, call `string_set("system:data_stale", "0")` if `redis_ops` is set (or only if this clock instance was the one that set stale — avoid fighting pipeline). Similarly, in `MarketDataCollector`, when `_check_staleness` would *not* trip, set `"0"` (or delete key).
2. **TTL-aligned with pipeline:** Pass a TTL when clock/collector set `"1"` so a dead process does not leave a permanent halt; still need explicit `"0"` or pipeline refresh for correctness.
3. **Separate keys (larger change):** e.g. `hl:data_stale` vs Poly staleness so HL skew does not halt Polymarket agents (per `Docs/Unified-Agents-Roadmap.md` direction).

Immediate **operational** unblock (no code): `redis-cli SET system:data_stale 0` (or run pipeline cycle that sets fresh) — understanding that skew/collector may flip it back until code changes land.

## Regression test

- `tests/unit/test_hl_clock.py`: extend with a test that after `skew_ok()` returns `False` then subsequent `True` with mocked redis, `system:data_stale` becomes `"0"` (once fix implements clear-on-recovery).
- `tests/unit/test_hl_raw_writer.py` / new test for collector: after staleness fires then new `_on_message`, assert `system:data_stale` returns to `"0"` (if collector owns clearing).

## Related concerns

- DOC-010 items 30–31 (deferred): health freshness using `exchange_ts` vs Redis stream ID — separate from this flag but same “false stale” theme.
- Running **HL-only** (`scripts/run_hl.py`) without Polymarket pipeline: nothing sets `system:data_stale` to `"0"` on a schedule except manual/pipeline; skew/collector can permanently halt Poly agents sharing the same Redis.
