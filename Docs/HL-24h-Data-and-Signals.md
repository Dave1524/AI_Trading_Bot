# Hyperliquid: What Data Is Stored Over 24h & Why You See Zero Signals

## What gets stored when the HL system runs (~24h)

| Storage | Key / location | Written by | Persistence |
|--------|----------------|------------|-------------|
| **Redis streams** | `hl:stream:{symbol}:trade` | StreamWriter (WS trades) | Trimmed to 10k entries |
| | `hl:stream:{symbol}:l2book` | StreamWriter (WS L2) | Trimmed to 10k |
| | `hl:stream:{symbol}:candle` | StreamWriter (WS candles) | Trimmed to 10k |
| **Redis stream** | `hl:signals:{symbol}` | Strategy layer (`publish_signal`) | Max 1000 entries; **only when a strategy fires** |
| **Redis string** | `hl:features:{symbol}:latest` | OnlineFeatureEngine | Single JSON snapshot (overwritten each update) |
| **Redis hashes** | `hl:trade_log:{trade_id}` | OMS (on paper fill) | One per fill; **only when a fill happens** |
| **Redis hash** | `hl:monitoring:metrics` | MetricsEmitter | Counters: `signals_total`, `fills_total`, `rejects_total` |
| **Redis** | `hl:kill_switch`, `hl:circuit_breaker:state`, `system:data_stale` | Risk / clock | State flags |
| **Redis sorted sets** | `hl:latency:{stage}` | LatencyTracker | Latency samples (cap 1000) |
| **SQLite** | `data/hl_trading.db` | OMS via `hl_fills_repo` | Fills table; **only when a fill happens** |

So over 24h you will always see:

- **Streams** (trades, l2book, candle) and **feature snapshot** — as long as the WebSocket is connected and the agent is running.
- **Signals** — only if at least one strategy (Trend / Mean Reversion / Breakout) has ever emitted a signal.
- **Trade logs and fills** — only if the OMS actually filled an order (paper or live).

---

## Why you see “zero signals” (no setup, no confidence) in the frontend

The frontend “signal” panel reads the **latest entry** from the Redis stream `hl:signals:{symbol}` (see `_latest_signal()` in `src/dashboard_api/routes/hyperliquid.py`). That stream is written **only when** a strategy’s `on_bar()` returns a `Signal` and the agent calls `publish_signal()`.

So “zero signals” means: **no strategy has emitted a signal yet**. The system is connected: the same process (HL agent) runs WebSocket → features → strategies → `publish_signal` + OMS. The strategies are just very selective:

1. **Regime / ADX**
   - **Trend** (TrendContinuation): needs `adx_1m > 25` and `ema20_15m` slope > 0.
   - **Range** (MeanReversion): needs `adx_1m < 20`.
   - If ADX sits between 20–25, neither trend nor range regime is true → no signal from those two.
2. **Volatility lockout**
   - Every strategy must pass `RegimeFilter.volatility_lockout()` first (spread and ATR/oracle checks). If it fails, no strategy runs.
3. **TA warmup**
   - Until enough candles are seen, `adx_1m` / `ema20_15m` can be `None` → regime checks return False → no signal.
4. **Entry conditions**
   - Even in the right regime, each strategy has its own entry logic (e.g. EMA cross, BB touch, breakout). If those don’t fire, no signal.

So it’s normal to see no setup/confidence for hours if the market doesn’t match regime + entry rules. To confirm the pipeline is alive:

- Check **system status** in the UI (e.g. automation status, data freshness).
- Check Redis: `XLEN hl:signals:BTC` (and same for other symbols). If 0, no signal has ever been published for that symbol.
- Check **metrics**: `HGETALL hl:monitoring:metrics` — `signals_total` will only increment when a strategy actually emits.

---

## Critical bug: paper fills never happen (even when a signal is emitted)

In `src/agents/hl_agent.py`, on each M1 bar close the agent calls the OMS like this:

```python
result = self._oms.submit(
    signal,
    l2_snapshot=None,   # ← always None
    oracle_px=oracle_px,
    mid_px=mid_px,
)
```

The OMS **requires** an L2 snapshot for the paper simulator (Gate 6). If `l2_snapshot is None`, it always rejects with `reject_reason="no_market_data"`. So:

- **Signals** can be written to `hl:signals:{symbol}` when a strategy fires.
- **Fills** never happen in the current code: every submit is rejected, so no `hl:trade_log:*` and no SQLite fills.

So “trades are not actually being executed” is correct for paper: the design intends paper execution, but the agent never passes L2 at bar-close, so the OMS never fills. Fix: at bar-close, build an L2 snapshot (e.g. from the feature engine’s order book or from the last L2 in Redis) and pass it into `submit(..., l2_snapshot=snapshot, ...)`.

---

## Summary

| Question | Answer |
|----------|--------|
| What data is stored over 24h? | Streams (trade/l2/candle), feature snapshot, metrics, risk state, and — only when conditions are met — signals stream and (when the L2 bug is fixed) trade logs + SQLite fills. |
| Why do I see zero signals? | No strategy has emitted yet: regime (ADX/EMA), volatility lockout, or entry conditions haven’t been satisfied. The strategy agent is connected; it’s just selective. |
| Are trades actually executed? | Not in current code: OMS is always called with `l2_snapshot=None`, so every submit is rejected and no paper fills (or trade logs) are written. Fix by passing a real L2 snapshot at bar-close. |
