# Hyperliquid Pipeline Diagnostic Brief

**Date:** 2026-03-19
**Scope:** Full HL trading pipeline — WS feed → features → strategies → OMS → trade log
**Test status at time of diagnosis:** 366/366 HL unit tests pass (4.46s)

---

## 1. Pipeline Overview

```
run_hl.py (entry point)
  │
  ▼
HLWebSocketClient          [src/venues/hyperliquid/ws_client.py]
  │  Async WS, exponential backoff (1–30s), ping/pong keepalive (15s)
  │  Re-subscribes on reconnect. Cap: 10 subscriptions.
  │
  ▼  normalize_message()
normalize.py               [src/venues/hyperliquid/normalize.py]
  │  Channels: trades → list[Trade], l2Book → L2Book, candle → Candle,
  │            activeAssetCtx → OI; bbo/pong → None
  │  All field parsing wrapped in broad except → None (never raises)
  │
  ▼  HLTradingAgent._on_message()
StreamWriter               [src/venues/hyperliquid/stream_writer.py]
  │  XADD to hl:stream:{symbol}:{trade|l2book|candle|oi}
  │  Skips snapshot messages (isSnapshot=True)
  │  Trim: maxlen=10 000 (approximate)
  │
  ▼
OnlineFeatureEngine        [src/features/online.py]
  │  Candle(M1/M5/M15) → CandleAggregator → bar-close TA
  │  L2Book → OrderBook → spread_bps, l2_imbalance, ofi, depth_at_bps
  │  OI → macro state (open_interest, funding_rate, mark_px, oracle_px)
  │  Writes to Redis: hl:features:{symbol}:latest (JSON)
  │
  ▼  on M1 bar close only
Strategies (3 per symbol)  [src/strategy/]
  │  TrendContinuationStrategy, MeanReversionStrategy, BreakoutStrategy
  │  Emit Signal | None
  │
  ▼
compute_size()             [src/risk/hl_sizing.py]
  │  ATR-based stop-distance sizing; risk_pct=1%, k_atr=2.0
  │
  ▼
PreTradeContextValidator   [src/pre_trade/]
  │  Phase 2 gate; min_completeness_fields=5; blocking=False (LOG-ONLY)
  │
  ▼
OrderManagementSystem      [src/execution/oms.py]
  │  6-gate chain (fail-safe — never raises):
  │    1. kill_switch.is_active()
  │    2. daily_loss_cap (3% of capital)
  │    3. max_position_pct (5% of capital)
  │    4. max_total_exposure_pct (20% of capital)
  │    5. circuit_breaker.is_tripped()
  │    6. l2_snapshot is not None  ← BLOCKS ALL FILLS (see Bug #1)
  │
  ▼
PaperSim                   [src/execution/paper_sim.py]
  │  Simulates fills against L2Book; computes slippage_bps
  │
  ▼
Redis Hash + SQLite        [hl:trade_log:{id}, data/hl_trading.db]
```

---

## 2. Active Bugs

### BUG-1 (HIGH) — All paper fills rejected as `no_market_data`
**Snag #28 / HL-PR-16**

`_on_bar_close()` (hl_agent.py:242) calls `self._feature_engine.get_l2_snapshot(symbol)`,
but `OnlineFeatureEngine.get_l2_snapshot()` returns the last cached `L2Book` from
`OrderBook` state. If bar-close fires *between* L2Book messages (which is the norm
since L2 snapshots arrive separately from candle closes), `l2_snapshot` may be `None`
on first bars or after reconnect gaps.

OMS Gate 6 (oms.py:122):
```python
if l2_snapshot is None:
    self._cb.record_reject()
    return FillResult(..., reject_reason="no_market_data")
```
**Effect:** All fills rejected. No paper trades are being recorded. The circuit breaker's
consecutive-reject counter increments on every signal → system may trip circuit breaker
and activate kill switch under sustained signal flow.

**Fix required:** Cache last L2Book per symbol in `OnlineFeatureEngine` and always
return it (even if slightly stale). OR: persist L2Book at bar-close time.

---

### BUG-2 (MEDIUM) — SystemClock is never called; `system:data_stale` never set
**Snag #30 / HL-Fix/2026-03-15**

`SystemClock` exists in `src/domain/clock.py` and is imported nowhere in the live
pipeline. `normalize.py` does NOT call `SystemClock.align()` on incoming timestamps
(unlike the spec in `HL-Architecture.md` which describes `FeedParser` applying align).
`HealthChecker.check()` reads `system:data_stale` to determine `data_fresh`, but
since nothing ever writes that key, it defaults to `"" != "1"` → always reports fresh.

**Effect:** Clock skew between local and exchange is undetected. The staleness gate
is silently non-functional. Health dashboard may show false-healthy status.

**Fix required:** Add `SystemClock.update_from_exchange(event.exchange_ts)` and
`skew_ok()` call in `_on_message()` or in `StreamWriter.write()`.

---

### BUG-3 (LOW) — Config mismatch: `run_hl.py` always runs testnet
**Snag #32 / HL-Fix/2026-03-15**

`config/hyperliquid.yaml` has `testnet: false` (mainnet config used for live market
data). `run_hl.py` has `--testnet` arg that **defaults to `True`** (line 61). The CLI
arg always overrides the YAML when no explicit flag is passed:

```python
if args.testnet:   # always True unless --no-testnet equivalent used
    cfg = cfg.__class__(..., testnet=True, ...)
```

`argparse` has no `--no-testnet` flag, so there is no way to run mainnet from the CLI
without modifying source. The YAML `testnet: false` is ignored in practice.

**Effect:** `run_hl.py` always connects to testnet endpoints even though the config
expresses mainnet intent.

**Fix:** Change `run_hl.py` default to `default=False` and add `store_false` flag, or
drop the override and trust the YAML.

---

### BUG-4 (LOW) — `normalize.py` uses `Side.LONG`/`Side.SHORT` for trades
**Observation during review**

`normalize.py:18`:
```python
_HL_SIDE_MAP = {"B": Side.LONG, "A": Side.SHORT}
```

`CLAUDE.md` specifies: *"Use `Side.BUY`/`Side.SELL` (not `Side.LONG`/`Side.SHORT`) for
the Hyperliquid exchange client."* However, `domain/types.py` may define `LONG`/`SHORT`
as the canonical enum values for domain events (perps direction), which is distinct from
order placement side. Verify `domain/types.py Side` enum values to confirm whether
`LONG`/`SHORT` is correct here or should be `BUY`/`SELL`.

---

## 3. Architectural Debt

### DEBT-1 (HIGH) — HL is a separate system, not unified agents
**Snag #39**

`run_hl.py` starts a standalone `HLTradingAgent` with its own strategies, OMS, and
risk components. The target architecture (see `Docs/Unified-Agents-Roadmap.md`) is
a single TA/Risk/Executor agent set configurable via `trading.venues: [polymarket|hyperliquid]`.

Building the HL track as a parallel codebase creates long-term maintenance risk and
diverges from the unified vision. The next major sprint should be the config + venue
adapter PR described in `Docs/PR-Unified-Agents-01-Config-and-Abstractions.md`.

---

### DEBT-2 (LOW) — `HealthChecker.ws_connected` uses subscription count, not feed activity
`ws_connected` is `stats["subscription_count"] > 0`. This is True any time subscriptions
are registered — even if the WS loop has not yet connected. Does not guarantee data is
flowing. Cross-reference with `last_event_age_sec` to get a real connectivity signal.

---

### DEBT-3 (LOW) — No deduplication in `StreamWriter`
**Snag #31**
Duplicate WS trade messages (occasionally emitted by Hyperliquid) are written twice to
`hl:stream:{symbol}:trade`. No `trade_id` deduplication set implemented.

---

## 4. Test Coverage Observations

| Test file | Coverage area |
|-----------|--------------|
| test_hl_ws_client.py | Connect/reconnect, backoff, ping/pong, subscription cap |
| test_hl_normalize.py | Channel routing, field parsing, snapshot flag |
| test_hl_stream_writer.py | XADD, maxlen, event type mapping |
| test_hl_agent.py | on_message, on_bar_close, health loop |
| test_hl_risk.py | HLRiskLimits, HLCircuitBreaker, HLKillSwitch |
| test_hl_features.py | OnlineFeatureEngine feature computation |
| test_hl_paper_sim.py | PaperSim fill logic |
| test_hl_exchange_client.py | Order signing, place_order, cancel |
| test_hl_latency.py | LatencyTracker |
| test_hl_monitoring_health.py | HealthChecker |

No test explicitly verifies that fills succeed end-to-end with a cached L2 snapshot.
**BUG-1 would pass tests** because tests that call `oms.submit()` likely provide an
`l2_snapshot` directly. Integration tests covering the full `_on_message → _on_bar_close`
path with no pre-populated L2 would expose this bug.

---

## 5. Priority Action List

| Priority | Item | Action |
|----------|------|--------|
| P0 | BUG-1: fills always rejected `no_market_data` | Cache last L2Book per symbol in `OnlineFeatureEngine`; pass cached snapshot in `_on_bar_close` |
| P1 | BUG-2: SystemClock not wired; staleness gate silent | Call `SystemClock.update_from_exchange()` + `skew_ok()` in `_on_message` or `StreamWriter.write` |
| P2 | BUG-3: `run_hl.py` always forces testnet | Change default to `False`; add `--no-testnet` or trust YAML |
| P3 | BUG-4: Side.LONG/SHORT vs BUY/SELL in normalize | Verify `domain/types.py` Side enum; update if needed |
| P4 | DEBT-1: Unified agents | Plan next sprint: `trading.venues` config + venue adapters |
| P5 | DEBT-3: StreamWriter dedup | Track seen `trade_id` set with TTL per symbol |

---

## 6. Key File Reference

| File | Role |
|------|------|
| `scripts/run_hl.py` | Entry point; risk/strategy defaults hardcoded |
| `src/agents/hl_agent.py` | Main trading loop; WS → OMS wiring |
| `src/venues/hyperliquid/ws_client.py` | WS connection + backoff |
| `src/venues/hyperliquid/normalize.py` | Raw WS → domain events |
| `src/venues/hyperliquid/stream_writer.py` | Domain events → Redis streams |
| `src/features/online.py` | Candle/L2/OI → TA features → Redis |
| `src/execution/oms.py` | 6-gate risk chain + paper fill |
| `src/execution/paper_sim.py` | L2-based fill simulation |
| `src/risk/hl_limits.py` | Daily loss, position size, exposure gates |
| `src/risk/hl_circuit_breakers.py` | Consecutive rejects, slippage, WS disconnect |
| `src/risk/hl_kill_switch.py` | Persistent Redis kill switch |
| `src/domain/clock.py` | SystemClock EMA offset + staleness gate |
| `src/monitoring/health.py` | WS, data freshness, kill switch check |
| `config/hyperliquid.yaml` | Endpoints + symbols (testnet: false) |
| `Docs/DOC-010-Snag_List.md` | Full open item backlog |
| `Docs/Unified-Agents-Roadmap.md` | Target unified architecture |
