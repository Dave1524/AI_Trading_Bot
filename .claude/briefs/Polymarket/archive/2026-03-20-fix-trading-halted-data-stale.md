# Current diagnosis (for `/fix`)

**Slug:** `fix-trading-halted-data-stale`  
**Full write-up:** `.claude/briefs/fix-trading-halted-data-stale.md`

**One-line root cause:** `system:data_stale` was `"1"` with **no TTL**; `SystemClock.skew_ok()` and/or `MarketDataCollector` can set that flag to `"1"` without ever clearing it when data/skew recover, while Polymarket TA/executor treat any `"1"` as halt — so trading stays off even when `hl:stream:*` still has fresh entries.

**Affected files:** `src/domain/clock.py`, `src/market_data/collector.py`, (coordination) `src/data_pipeline/pipeline_agent.py`, `src/agents/hl_agent.py`, consumers `src/agents/ta_agent.py`, `src/agents/executor_agent.py`

**Reproduction:** `redis-cli GET system:data_stale` → `1`; `redis-cli TTL system:data_stale` → `-1`; compare with `redis-cli XRANGE hl:stream:BTC:trade - + COUNT 1`.
