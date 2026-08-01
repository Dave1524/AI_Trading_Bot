# Plan: Hyperliquid MVP Sprint — 14 Atomic PR Briefs

## Context
The PLAN document at `Docs/Hyperliquid/PLAN-hyperliquid-system.md` defines a 2-week BTC/ETH perp scalping system for Hyperliquid. The user wants it decomposed into 14 atomic PR briefs (12–15 range) and two administrative files (`pull_request_template.md`, `backlog.md`), all written to `/Users/davehamelink/dev/AI_Trading_Bot/.claude/briefs/Hyperliquid/PR's/`.

**Grouping:** 10 PRs from PLAN §11 "First Implementation Tasks" + 4 PRs from the user's named "immediate next steps" (timestamps, decision ledger, paper_sim, latency metric). A `current.md` index brief also gets written to `.claude/briefs/current.md`.

---

## Files to create (16 total)

### Target directory: `.claude/briefs/Hyperliquid/PR's/`

| File | PR # |
|------|------|
| `HL-PR-01-canonical-event-schemas.md` | Week 1 / Day 1 |
| `HL-PR-02-meta-bootstrap.md` | Week 1 / Day 2 |
| `HL-PR-03-ws-multiplexer.md` | Week 1 / Day 3 |
| `HL-PR-04-raw-writer-manifest.md` | Week 1 / Day 4 |
| `HL-PR-05-replay-runner.md` | Week 1 / Day 5 |
| `HL-PR-06-online-feature-engine.md` | Week 2 / Day 6 |
| `HL-PR-07-backtest-simulator.md` | Week 2 / Day 7 |
| `HL-PR-08-baseline-strategies.md` | Week 2 / Day 8 |
| `HL-PR-09-risk-engine.md` | Week 2 / Day 9 |
| `HL-PR-10-paper-trading-runner.md` | Week 2 / Day 10 |
| `HL-PR-11-timestamps-clock.md` | Immediate: timestamps |
| `HL-PR-12-decision-ledger.md` | Immediate: decision ledger |
| `HL-PR-13-paper-sim.md` | Immediate: paper_sim |
| `HL-PR-14-latency-metric.md` | Immediate: latency metric |
| `pull_request_template.md` | GitHub PR template |
| `backlog.md` | Priority + effort ordering |

Also writes: `.claude/briefs/current.md` (index/overview brief)

---

## PR Content Outline

### HL-PR-01 — Canonical Event Schemas + Time Semantics + Config
**Description:** Define all canonical domain event models (`Trade`, `L2Book`, `Candle`, `Funding`, `OI`, `Fill`, `OrderAck`), typed primitives (`Symbol`, `Side`, `Timeframe`, `Money`, `Bps`), and extend `config/defaults.yaml` + `config/hyperliquid.yaml` with Hyperliquid-specific params.

**Files to create:**
- `src/domain/events.py` — Trade, L2Book, Candle, Funding, OI, Fill, OrderAck dataclasses
- `src/domain/types.py` — Symbol, Side, Timeframe, Money, Bps typed aliases/enums
- `src/venues/hyperliquid/__init__.py` — package stub
- `config/hyperliquid.yaml` — testnet/mainnet endpoints, symbol mapping, WS topics
- `tests/unit/test_hl_domain_events.py` — serialization round-trips, field presence

**Acceptance Criteria:**
1. `Trade`, `L2Book`, `Candle`, `Funding`, `OI`, `Fill`, `OrderAck` each have `to_dict()` / `from_dict()` and a `exchange_ts` field (int ms epoch).
2. `Side` enum has LONG/SHORT; `Timeframe` has 1m/5m/15m.
3. `config/hyperliquid.yaml` has `mainnet_ws`, `testnet_ws`, `mainnet_api`, `testnet_api`, and `symbols: [BTC, ETH]`.
4. All unit tests pass.

**Risk notes (§6):** None (schema only; no execution risk).

**PLAN links:** §2 folder structure, §4 Week 1 Day 1, §11 task 1.

---

### HL-PR-02 — Hyperliquid Meta Bootstrap
**Description:** Implement `src/venues/hyperliquid/meta.py` that bootstraps asset IDs, tick/lot constraints, and decimal precision from Hyperliquid `/info` REST endpoint. Results cached in-memory; `HLMeta` singleton reloaded on reconnect. Also wraps in `info_client.py` REST read-only layer.

**Files to create:**
- `src/venues/hyperliquid/meta.py` — `HLMeta`, `AssetConfig(symbol, asset_id, tick_size, lot_size, decimals, min_notional)`; `load_meta(api_base) → HLMeta`
- `src/venues/hyperliquid/info_client.py` — `HLInfoClient(config)`: `get_meta()`, `get_l2_book(symbol)`, `get_mid_prices()` via REST
- `src/venues/hyperliquid/config.py` — `HLConfig` dataclass (endpoints, testnet flag, topic list)
- `tests/unit/test_hl_meta.py` — mock HTTP response; assert correct AssetConfig fields for BTC/ETH

**Acceptance Criteria:**
1. `load_meta()` parses `meta.universe[].name/szDecimals/maxLeverage` + prices correctly.
2. `HLMeta.get(symbol)` returns `AssetConfig` for BTC and ETH; raises `KeyError` for unknown.
3. `min_notional` default $10 hardcoded unless API provides it.
4. `HLInfoClient` falls back to REST when WS unavailable.

**Risk notes (§6):** Rate-limit REST `/info` — only called at startup and on reconnect, not in tight loops (§8.2).

**PLAN links:** §1.2, §8.1–8.4, §11 task 2.

---

### HL-PR-03 — WS Multiplexer (Subscriptions + Ping + Reconnect + Snapshot)
**Description:** Implement `src/venues/hyperliquid/ws_client.py` — a single WebSocket connection that manages subscriptions (`trades`, `l2Book`, `bbo`, `candle(1m)`, `activeAssetCtx`) for BTC and ETH, with ping/keepalive every 15s, exponential reconnect backoff, and stateful handling of `isSnapshot` messages on reconnect.

**Files to create:**
- `src/venues/hyperliquid/ws_client.py` — `HLWebSocketClient(config, on_message_cb)`: `connect()`, `subscribe(topic, coin)`, `send_ping()`, `_reconnect_loop()`
- `src/venues/hyperliquid/normalize.py` — `normalize_message(raw_msg) → domain event | None`
- `tests/unit/test_hl_ws_client.py` — mock WS server; assert ping sent, reconnect triggers, snapshot flag passed through

**Acceptance Criteria:**
1. Client sends `{"method":"ping"}` every 15s; receives `pong` heartbeat.
2. Reconnect uses exponential backoff: 1s, 2s, 4s, max 30s.
3. On reconnect, `isSnapshot=True` events are forwarded with `snapshot=True` flag to callback.
4. Supports ≤10 concurrent subscriptions (5 topics × 2 symbols).
5. WS disconnection logged + metrics counter incremented.

**Risk notes (§6):** WS disconnect storms trigger circuit breaker (§6). Implement disconnect-count tracking.

**PLAN links:** §1.1, §1.2, §8.1, §11 task 3.

---

### HL-PR-04 — Raw Writer + Manifest + Dedupe Rules
**Description:** Implement `src/storage/raw_writer.py` for per-stream JSONL.gz file rotation (daily, per symbol), integrity manifest (schema version, record count, SHA-256), and trade-ID deduplication using a Redis set with 1h TTL. Handle `isSnapshot` by annotating but not deduplicating snapshot records.

**Files to create:**
- `src/storage/raw_writer.py` — `RawWriter(base_dir, redis_ops)`: `write(stream, symbol, event_dict)`, `rotate_if_needed()`, `flush_manifest()`
- `src/market_data/collector.py` — `MarketDataCollector(ws_client, raw_writer, redis_ops)`: wires WS → normalize → dedupe → write + publish to Redis Streams
- `tests/unit/test_hl_raw_writer.py` — assert JSONL.gz written, manifest created, duplicate events skipped

**Acceptance Criteria:**
1. Files written to `data/raw/hyperliquid/{stream}/{symbol}/{YYYY-MM-DD}.jsonl.gz`.
2. Manifest at same path with `.manifest.json` extension: `{schema_version, records, sha256, captured_at}`.
3. Duplicate trade IDs (Redis set `hl:dedupe:{stream}:{symbol}`, TTL=3600s) → silently dropped; counter incremented.
4. `isSnapshot=True` events written with `_snapshot: true` annotation; NOT deduped.
5. File rotation happens at UTC midnight.

**Risk notes (§6):** Stale data flag: if collector loop stalls >30s, set `system:data_stale = "1"` (reuse existing key schema).

**PLAN links:** §4 Week 1 Day 4, §9, §11 task 4.

---

### HL-PR-05 — Replay Runner (Virtual Clock + Deterministic Ordering)
**Description:** Implement `src/backtest/replay.py` — reads JSONL.gz archives, replays events in `exchange_ts` order using a virtual clock, emitting canonical domain events to a callback. Validates stable outputs via a golden run stored in `tests/fixtures/`.

**Files to create:**
- `src/backtest/replay.py` — `ReplayRunner(data_dir)`: `replay(symbols, date_range, on_event_cb)`, `_load_stream(stream, symbol, date)`, virtual clock advancing on `exchange_ts`
- `tests/unit/test_hl_replay.py` — fixture JSONL.gz; assert events emitted in order, count matches
- `tests/fixtures/golden_replay_btc_2026-01-01.jsonl.gz` — small golden dataset (hand-crafted or captured)

**Acceptance Criteria:**
1. Events emitted in strict `exchange_ts` ascending order across all streams.
2. If two events share `exchange_ts`, order is deterministic (stream priority: trades < l2Book < bbo < candle < activeAssetCtx).
3. Missing files for a day are skipped with a warning (not an error).
4. Golden run produces byte-identical feature outputs across 3 consecutive runs.
5. Replay speed ≥ 10k events/s on a single core (benchmark in test).

**Risk notes (§6):** No execution risk — replay is read-only.

**PLAN links:** §4 Week 1 Day 5, §7, §11 task 5.

---

### HL-PR-06 — Online Feature Engine (Bar + Microstructure + ActiveAssetCtx)
**Description:** Implement streaming feature computation in `src/features/online.py` covering bar aggregation (1m→5m→15m), microstructure (spread, OFI, L2 imbalance), and macro context (funding rate, OI, mark price, oracle price) from `activeAssetCtx` events. Features published to Redis hash per symbol.

**Files to create:**
- `src/features/online.py` — `OnlineFeatureEngine(redis_ops)`: `on_event(event)`, emits feature snapshot per closed bar
- `src/features/microstructure.py` — `spread_bps()`, `l2_imbalance()`, `ofi()`, `depth_at_bps()`
- `src/features/ta.py` — streaming ATR(14), EMA(9/20/21), VWAP, ADX(14), BBands
- `src/market_data/candles.py` — `CandleAggregator`: 1m source → 5m/15m by wall-clock boundary
- `src/market_data/orderbook.py` — `L2Book`: incremental update, `best_bid/ask`, `depth_at_pct()`
- `src/features/registry.py` — feature definitions with names + dependencies
- `tests/unit/test_hl_features.py` — replay a known sequence; assert ATR/EMA/imbalance values

**Acceptance Criteria:**
1. 1m bar closes trigger 5m and 15m aggregation deterministically.
2. ATR(14) computed only after 14 complete 1m bars; returns `None` before.
3. `funding_rate`, `open_interest_usd`, `mark_px`, `oracle_px` populated from `activeAssetCtx` on each update.
4. Features written to Redis hash `hl:features:{symbol}:latest`.
5. Feature engine latency <5ms per event on synthetic benchmark.

**Risk notes (§6):** Volatility lockout logic reads ATR here — incorrect ATR = trades during high-vol.

**PLAN links:** §4 Week 2 Day 6, §5 (common primitives), §11 task 6.

---

### HL-PR-07 — Backtest Simulator (IOC Taker Model + Fees/Slippage/Funding)
**Description:** Implement `src/backtest/simulator.py` — simulates IOC fills against historical L2 snapshots, applying maker/taker fees (0.02%/0.05%), spread-based slippage, and funding charges. Reports equity curve, trade ledger, and execution KPIs.

**Files to create:**
- `src/backtest/simulator.py` — `BacktestSimulator(config)`: `run(strategy, replay_events)` → `SimResult`
- `src/backtest/reports.py` — `compute_metrics(sim_result)` → Sharpe, Sortino, max DD, win rate, expectancy, turnover; `render_report(metrics)`
- `src/backtest/walkforward.py` — `WalkForwardRunner(config, strategy_class)`: rolling windows + OOS embargo
- `tests/unit/test_hl_simulator.py` — single synthetic trade; assert fee/slippage/funding applied correctly

**Acceptance Criteria:**
1. IOC fill model: fill at ask + slippage_bps; partial fills if L2 depth insufficient.
2. Maker fee 0.02%, taker fee 0.05% applied per fill.
3. Funding charged every 8h (or at position close) using `funding_rate` from `activeAssetCtx`.
4. OOS split: no parameters from test period used in train windows.
5. `SimResult` contains: equity curve (pd.Series), trade ledger (pd.DataFrame), and `ExecutionKPIs`.

**Risk notes (§6):** Slippage model must be realistic — over-optimistic model → invalid live signals (§7).

**PLAN links:** §4 Week 2 Day 7, §7, §12, §11 task 7.

---

### HL-PR-08 — 3 Baseline Strategies + Regime Filters + Signal Logging
**Description:** Implement all three baseline strategies from §5: trend continuation, mean reversion, and breakout/volatility expansion. Each is a class implementing `BaseStrategy.on_bar(features) → Signal | None`. Regime filters (15m EMA slope, ADX) gate strategy activation. All signals logged to Redis Streams.

**Files to create:**
- `src/strategy/base.py` — `BaseStrategy`, `Signal(symbol, side, size, confidence, setup_id, metadata)`
- `src/strategy/regimes.py` — `RegimeFilter`: `is_trend()`, `is_range()`, `volatility_lockout()`
- `src/strategy/trend.py` — `TrendContinuationStrategy(config)`
- `src/strategy/mean_reversion.py` — `MeanReversionStrategy(config)`
- `src/strategy/breakout.py` — `BreakoutStrategy(config)`
- `tests/unit/test_hl_strategies.py` — inject feature snapshots; assert correct Signal or None

**Acceptance Criteria:**
1. Each strategy checks regime filter first; returns `None` if regime invalid.
2. Trend: requires 5m EMA(9) > EMA(21) + 15m EMA(20) slope + 15m ADX > threshold + L2 imbalance.
3. MeanRev: requires 15m ADX < threshold + realized vol < cap + 1m close below VWAP by z*ATR.
4. Breakout: requires 5m/15m ATR compression ratio < threshold + narrow range.
5. Signals published to Redis Stream `hl:signals:{symbol}` with `exchange_ts`, `setup_id`, `side`, `confidence`.
6. All three strategies pass unit tests with synthetic feature injection.

**Risk notes (§6):** Volatility lockout (§6 "do not trade" filter) must be enforced in regime filter — not optional.

**PLAN links:** §4 Week 2 Day 8, §5.1–5.3, §11 task 8.

---

### HL-PR-09 — Risk Engine Hard Gates + Kill Switch + Circuit Breakers
**Description:** Implement `src/risk/limits.py`, `circuit_breakers.py`, and `kill_switch.py`. All are hard blocking gates: daily loss cap, max position/exposure, max slippage threshold, volatility lockout, data-stale halt, and kill switch (cancels open orders + blocks new ones). Unit tested against edge cases.

**Files to create:**
- `src/risk/limits.py` — `RiskLimits(config)`: `check_daily_loss()`, `check_exposure()`, `check_position_size()`; returns `RiskDecision(approved, reason)`
- `src/risk/circuit_breakers.py` — `CircuitBreaker`: tracks stale-data, reject-count, slippage-breach-count, WS-disconnect-count; `is_tripped() → bool`; auto-reset after cooldown
- `src/risk/kill_switch.py` — `KillSwitch(redis_ops)`: `activate(reason)`, `is_active() → bool`, `deactivate()`; persists to Redis `hl:kill_switch`
- `src/risk/sizing.py` — `compute_size(signal, capital, atr, config) → float`; stop-distance sizing
- `tests/unit/test_hl_risk.py` — test each gate: daily loss at threshold, exposure exceeded, slippage breach, kill switch persistence

**Acceptance Criteria:**
1. Daily loss limit: `realized_pnl_usd <= -(daily_loss_cap_pct * capital_usd)` → halt + optional flatten.
2. Kill switch: persists to `hl:kill_switch` (string "1"/"0"); survives process restart.
3. Circuit breaker trips after: 5 consecutive rejects, OR 3 slippage breaches in 10 trades, OR WS disconnect >3 in 60s.
4. All gates return `RiskDecision(approved=False, reason=<str>)` — never raise exceptions.
5. 100% unit test coverage on each gate trigger condition.

**Risk notes (§6):** These ARE §6 — non-negotiable hard gates. No bypass permitted.

**PLAN links:** §4 Week 2 Day 9, §6, §8.5, §11 task 9.

---

### HL-PR-10 — Paper Trading Runner + Monitoring Metrics + Report Generator
**Description:** Wire all components into a paper trading loop: WS ingestion → features → strategy signals → risk gates → paper OMS fills (via `paper_sim.py`) → storage → metrics emission. Add Prometheus-style counters exported via `/monitoring/metrics.py`. Report generator produces final Sharpe/Sortino/DD summary.

**Files to create:**
- `src/execution/oms.py` — `OrderManagementSystem(paper_sim, risk, redis_ops)`: `submit(signal) → FillResult`; manages open positions
- `src/execution/router.py` — `ExecutionRouter`: selects paper vs live adapter
- `src/monitoring/metrics.py` — `MetricsEmitter`: counters for fills, rejects, latency buckets, reconnects; Redis hash `hl:monitoring:metrics`
- `src/monitoring/health.py` — `HealthChecker`: WS connected, data freshness, kill switch state
- `tests/integration/test_hl_paper_runner.py` — replay 100 synthetic events; assert trades logged, metrics incremented

**Acceptance Criteria:**
1. Paper loop processes ≥100 events/s without queue buildup (benchmark in test).
2. `oms.submit()` calls risk gates; only fills if all pass.
3. Paper fills written to `hl:trade_log:{trade_id}` Redis hash (mirrors existing schema).
4. Monitoring metrics updated every cycle; accessible via `hl:monitoring:metrics` hash.
5. Report generator outputs Sharpe/Sortino/maxDD/win-rate/expectancy after replay ends.

**Risk notes (§6):** Paper runner must use identical risk gates as live to validate them (§6).

**PLAN links:** §4 Week 2 Day 10, §10, §11 task 10.

---

### HL-PR-11 — Timestamps + Clock Module (Exchange Time Alignment)
**Description:** Implement `src/domain/clock.py` — monotonic clock + exchange time alignment. Tracks local-to-exchange time offset (computed from `activeAssetCtx` server timestamps), ensures all event timestamps are in consistent ms-epoch format, and detects clock skew > 500ms.

**Files to create:**
- `src/domain/clock.py` — `SystemClock`: `now_ms() → int`, `exchange_offset_ms() → int`, `align(exchange_ts) → int`, `skew_ok(threshold_ms=500) → bool`
- `tests/unit/test_hl_clock.py` — assert skew detection, alignment correctness

**Acceptance Criteria:**
1. `now_ms()` uses `time.monotonic_ns()` converted to wall-clock ms.
2. Exchange offset updated on each `activeAssetCtx` event; stored as rolling EMA (α=0.1).
3. Skew > 500ms logs `WARNING` and sets `system:data_stale = "1"`.
4. All domain events use `SystemClock.align(exchange_ts)` before storing.

**Risk notes (§6):** Stale-data detection depends on accurate clock; incorrect offset = false halts or missed stale events.

**PLAN links:** §4 Week 1 Day 1, §2 `domain/clock.py`, §1.2 time alignment.

---

### HL-PR-12 — Decision Ledger (Backtest Run Storage + Trade Ledger)
**Description:** Implement `src/storage/run_store.py` — SQLite storage for backtest run artifacts (config snapshot, code version, data hashes, metric summaries, equity curve pointer, trade ledger). Enables reproducible comparison across runs.

**Files to create:**
- `src/storage/run_store.py` — `RunStore(db_path)`: `start_run(config_dict, code_version, data_hash) → run_id`, `end_run(run_id, metrics_dict, equity_csv_path)`, `get_run(run_id)`, `list_runs(limit=20)`
- `tests/unit/test_hl_run_store.py` — create run, end it, query it; assert all fields round-trip

**Acceptance Criteria:**
1. `runs` table: `id, started_at, config_json, code_version, data_hash, metrics_json, equity_csv_path, status`.
2. `start_run()` sets `status='running'`; `end_run()` sets `status='complete'`.
3. `get_run()` returns deserialized config dict and metrics dict (not raw JSON strings).
4. SQLite WAL mode enabled for concurrent reads during live paper run.

**Risk notes (§6):** Data hash must include file manifest SHA-256 to prevent parameter snooping across data versions.

**PLAN links:** §9 storage plan, §7 validation, §2 `storage/run_store.py`.

---

### HL-PR-13 — Paper Sim (Enhanced Paper Execution Simulator)
**Description:** Implement `src/execution/paper_sim.py` — realistic paper simulation: IOC fill model against L2 snapshots (not just mid-price), partial fills, reject on min-notional, reject on oracle distance, slippage recording, and latency injection (configurable artificial delay).

**Files to create:**
- `src/execution/paper_sim.py` — `PaperSim(config)`: `fill(order, l2_snapshot, oracle_px) → PaperFillResult`; `PaperFillResult(filled, filled_size, avg_px, slippage_bps, reject_reason)`
- `src/execution/validate.py` — `PreTradeValidator`: `check_min_notional()`, `check_oracle_distance()`, `check_tick_lot()`
- `src/execution/errors.py` — `HLError` hierarchy: `RetryableError`, `RejectError`, `RiskStopError`
- `tests/unit/test_hl_paper_sim.py` — deep L2 book → full fill; shallow → partial; min-notional reject; oracle-distance reject

**Acceptance Criteria:**
1. IOC fills sweep L2 asks (longs) / bids (shorts) in price order up to `size`; remaining unfilled.
2. Reject if order notional < `min_notional_usd` (default $10).
3. Reject if entry price deviates from oracle price by > `oracle_distance_bps` (default 200 bps).
4. `slippage_bps = (avg_px - mid_px) / mid_px * 10000 * side_sign`.
5. Configurable `latency_ms` delay injects artificial latency for realistic paper metrics.

**Risk notes (§6):** Slippage circuit breaker reads from paper_sim fills — must be accurate.

**PLAN links:** §1.2 execution, §2 `execution/paper_sim.py`, §8.4, §11 task 10.

---

### HL-PR-14 — Latency Metric Module (End-to-End Latency Tracking)
**Description:** Instrument the full pipeline (ingest → feature → signal → risk → OMS → fill) with latency tracking. Histogram buckets stored in Redis Sorted Sets; P50/P95/P99 accessible via `hl:monitoring:latency:{stage}`. Emit warning if any stage exceeds budget.

**Files to create:**
- `src/monitoring/latency.py` — `LatencyTracker(redis_ops)`: `record(stage, latency_ms)`, `get_percentiles(stage) → dict`, `check_budgets(budgets: dict[str,float]) → list[str]` (returns breached stages)
- `tests/unit/test_hl_latency.py` — record 100 samples; assert P95 within bounds; assert budget breach detected

**Acceptance Criteria:**
1. Stages: `ingest`, `feature`, `signal`, `risk`, `oms`, `fill`, `e2e`.
2. Redis Sorted Set `hl:latency:{stage}` capped at 1000 samples (trim oldest).
3. `get_percentiles()` returns `{p50, p95, p99, max, count}`.
4. Budgets (ms): `ingest=50`, `feature=10`, `signal=20`, `risk=20`, `oms=50`, `e2e=200`.
5. Budget breach logs `WARNING` with stage name and actual P95 value.

**Risk notes (§6):** Latency tracking itself must not add >1ms overhead per event.

**PLAN links:** §10 monitoring, §4 Week 2 Day 10, §7 execution KPIs.

---

## pull_request_template.md content

```markdown
---
## PR Title


## Description
<!-- 1 paragraph: what this PR does and why -->

## Acceptance Criteria
- [ ] 1.
- [ ] 2.
- [ ] 3.

## Files Changed
<!-- List all modified and created files -->
**Modified:**
-

**Created:**
-

## Test Plan
- [ ] Unit:
- [ ] Integration:
- [ ] Manual:

## Risk Notes
<!-- From PLAN §6: which risk gates are affected? -->

## PLAN References
<!-- Link to sections in Docs/Hyperliquid/PLAN-hyperliquid-system.md -->
- §

## Checklist
- [ ] Tests pass (`make test`)
- [ ] No hardcoded credentials/keys
- [ ] Risk gates not bypassed
- [ ] Config-driven (no magic numbers)
- [ ] PLAN section linked
---
```

---

## backlog.md content (priority + effort)

Priority order (dependencies drive order):

| # | PR | Priority | Effort | Depends on |
|---|-----|----------|--------|------------|
| 1 | HL-PR-01 Canonical schemas | P0 | Low | — |
| 2 | HL-PR-11 Timestamps/clock | P0 | Low | HL-PR-01 |
| 3 | HL-PR-02 Meta bootstrap | P0 | Low | HL-PR-01 |
| 4 | HL-PR-03 WS multiplexer | P0 | Medium | HL-PR-02 |
| 5 | HL-PR-04 Raw writer+manifest | P0 | Medium | HL-PR-03 |
| 6 | HL-PR-05 Replay runner | P0 | Medium | HL-PR-04 |
| 7 | HL-PR-06 Online feature engine | P1 | High | HL-PR-05 |
| 8 | HL-PR-07 Backtest simulator | P1 | High | HL-PR-06 |
| 9 | HL-PR-13 Paper sim | P1 | Medium | HL-PR-02 |
| 10 | HL-PR-09 Risk engine | P0 | Medium | HL-PR-06, HL-PR-13 |
| 11 | HL-PR-08 Baseline strategies | P1 | High | HL-PR-06, HL-PR-09 |
| 12 | HL-PR-12 Decision ledger | P1 | Low | HL-PR-07 |
| 13 | HL-PR-14 Latency metric | P1 | Low | HL-PR-04 |
| 14 | HL-PR-10 Paper runner+reports | P1 | High | HL-PR-08, HL-PR-09, HL-PR-13, HL-PR-14 |

---

## current.md index brief content

A top-level brief at `.claude/briefs/current.md` that indexes all 14 PRs and serves as the /implement entry point for any specific PR (user specifies which PR to implement).

---

## Verification

After creation, verify:
1. `ls ".claude/briefs/Hyperliquid/PR's/"` shows 16 files (14 PRs + template + backlog)
2. Each PR file has all 7 required sections
3. `.claude/briefs/current.md` written as index

---

## Implementation notes

- The directory `".claude/briefs/Hyperliquid/PR's/"` already exists (confirmed)
- No `current.md` to archive (confirmed empty)
- All 16 files written in a single implementation pass
- Slug for current.md: `hyperliquid-mvp-sprint` → `hyperliquid-mvp-sprint.md` also written as permanent copy
