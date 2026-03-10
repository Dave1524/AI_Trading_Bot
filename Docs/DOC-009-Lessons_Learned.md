# PolyScalper AI — Lessons Learned

**Purpose:** Compound learning across specs. **Read at session start** (with CLAUDE.md, DOC-004, DOC-010). **Update at session end** (after tests pass).

**Format:** `S-XXX` = SPEC-XXX, `ST-XXX` = STRAT-XXX. Entries: ✓ worked | ✗ avoid | 📖 context | ➜ next

---

## HL-PR-10 — Paper Trading Runner + Monitoring (2026-03-09)

✓ **`test_registry_count` requires a bump on every new KEY_REGISTRY entry**: adding `hl_trade_log` and `hl_monitoring_metrics` without updating the hardcoded count causes an immediate failure. The count now lives at 39; always grep for this assertion and update it in the same PR.
✓ **`hash_increment` (HINCRBY) belongs in `RedisOperations`, not in the caller**: adding a thin wrapper there keeps MetricsEmitter clean and makes the atomic increment reusable. Alternatives (read→mutate→write) are non-atomic and were intentionally rejected.
✓ **OMS gate chain short-circuits after each rejection and calls `circuit_breaker.record_reject()`** for all non-kill-switch, non-CB rejects (daily loss, position size, exposure, no market data). Kill switch and circuit breaker gates themselves do not record a reject to avoid double-counting and infinite trip escalation.
✓ **Duck-typed `ws_client` in `HealthChecker`** keeps the health module decoupled from the WS implementation. Integration tests pass a `StubWsClient` with only `get_stats()` — no WS connection needed.

---

## HL-PR-07 — Backtest Simulator (2026-03-09)

✓ **Backtest replay can reuse `OnlineFeatureEngine` directly**: a null Redis sink is enough to drive `on_event()` and `get_snapshot(symbol)` during simulation, which avoids duplicating feature computation in the backtest path and keeps simulator behavior aligned with live PR-06 features.
✓ **Baseline TA fallback must preserve playbook abstain guards**: once playbook rejects a mid-market entry, the TA baseline path must not quietly emit a replacement signal. Keep mid-market checks in both paths or integration tests that assert "no Redis key written" will regress.

---

## HL-PR-06 — Online Feature Engine (2026-03-09)

✓ **`test_registry_count` must be updated on every KEY_REGISTRY change**: count was 32, grew to 36 (hl:features + 3 HL risk keys added by parallel agent). Always grep for the count assertion and bump it in the same PR.
✓ **Wall-clock bucket logic for bar aggregation**: the incoming 1m bar's bucket determines whether the PREVIOUS accumulation is complete — not a bar count. A bucket change (bucket > last_bucket) triggers emit+reset. First bar: initialise bucket, don't emit. Handles gaps correctly (no bars in a bucket → empty accumulation, no emit).
✓ **ATR/ADX warmup must return `None` not `0.0`**: downstream risk gates (HL-PR-09) use `is None` checks to detect pre-warmup. Returning 0.0 would falsely signal "no volatility" and bypass lockouts. Enforced by returning `self._atr` which starts as None until period is reached.
✓ **ADX stores `prev_high`/`prev_low` internally**: the brief signature `update(high, low, prev_close)` looks incomplete for DM calculation (DM requires prev_high and prev_low), but the pattern is to store the previous bar's high/low inside the class on each call. The first call initialises state and returns None — this is a deliberate design: callers need not track history themselves.
✓ **OI domain event extension is backwards-compatible**: adding optional fields with `= None` default to a dataclass does not break existing `OI(ts, market, oi)` calls. `from_dict()` uses `.get()` for new fields. All existing HL tests still pass.
✓ **`CandleAggregator` is per-symbol**: `OnlineFeatureEngine` maintains one aggregator per symbol in `_agg[symbol]`. A single global aggregator would mix timestamps across symbols.

---

## HL-PR-14 — HL Latency Metric Module (2026-03-05)

✓ **`test_registry_count` must be updated with every new key**: adding `hl_latency` to KEY_REGISTRY without updating the hardcoded count in `test_redis_keys.py::test_registry_count` causes an immediate failure. This is the intended canary; update the count as part of the same PR (not a separate step).
✓ **Seed values must respect budget when testing `breached=False`**: seeding uniform 0–90ms into an `ingest` stage (50ms budget) gives P95=90ms → `breached=True`. Use values comfortably below the budget (e.g. 0, 5, 10, ..., 45ms) when the test needs `breached=False`.
✓ **`compute_percentiles` drops `min` from `_percentiles`**: existing `LatencyStageStats` TypeScript type has `min` but nothing renders it; `CriticalPathStats` has `min` but LatencyView only shows p50/p95/p99. Dropping `min` from the shared helper is safe — no runtime breakage, just absent JSON field.
✓ **HL endpoint registered via existing latency router**: `GET /hl/metrics/latency/summary` added to `latency_routes.router` (already mounted at `/api`) → full path is `/api/hl/metrics/latency/summary`. No changes to `main.py` needed.

---

## HL-PR-04 — Raw Writer + Manifest + Dedupe (2026-03-05)

✓ **gzip "ab" mode + readability**: `gzip.open(path, "ab")` kept open between writes creates an incomplete gzip member (no CRC footer) — Python 3.14 raises `EOFError` when reading. Fix: open, write, close within each `write()` call. Each call produces one complete gzip member; reading decompresses all members concatenated. This is slightly slower but ensures the file is always readable without an explicit close.
✓ **SHA-256 of uncompressed content**: the hasher must be updated with the raw (pre-gzip) bytes. Reading the gzip file with `gzip.open(path, "rb").read()` yields the decompressed bytes — these match the hasher input, so the manifest sha256 validates correctly.
✓ **Rotation mock strategy**: `patch("storage.raw_writer.datetime")` patches the `datetime` class imported in the module. Use `mock_dt.utcnow.side_effect = lambda: real_datetime(...)` to return real `datetime` objects whose `.strftime()` works normally. Setting `return_value.strftime` on a real datetime instance fails (immutable built-in attribute).
✓ **`test_registry_count` is a maintenance test**: it hardcodes `len(KEY_REGISTRY)`. Must be updated every time a new key function is added. This is the canary for accidental registry omissions.

---

## HL-PR-02 — Hyperliquid Meta Bootstrap (2026-03-04)

- ✓ `@dataclass` with `@property` works cleanly in Python 3.10+ — properties don't conflict with dataclass field machinery; used this for `HLConfig.api_url` / `ws_url`.
- ✓ `HLMeta` implemented as a plain class (not dataclass) because `_registry` with underscore prefix is awkward in dataclass constructors — regular `__init__` is cleaner for internal-only fields.
- ✓ `load_meta(api_base)` uses `requests.post` directly (not `HLInfoClient`) so tests can mock `venues.hyperliquid.meta.requests.post` cleanly without needing an `HLConfig` instance.
- ✓ `tick_size=0.01` and `min_notional=10.0` are hardcoded defaults; Hyperliquid `/info meta` response does not include price tick size — future PR will need a separate data source for this.

---

## HL-PR-11 — Timestamps + Clock Module (2026-03-04)

No new lessons — implementation matched brief.

---

## PR-N — Silent-fail elimination (2026-03-02)

No new lessons — implementation matched brief. WARNING-level event codes and per-cycle INFO summaries give deterministic observability without changing trading logic.

---

## PR-O — SMOKE_TEST=1 end-to-end (2026-03-02)

No new lessons — implementation matched brief. Smoke-test uses the same TradeLog write functions as real trades, with tests patching `_get_redis_ops` to use fakeredis for `/api/debug/trades`.

---

## PR-P — Pending trade log at paper entry (2026-03-02)

No new lessons — implementation matched brief. Settlement test required setting `pipeline:active_market_ids` in Redis so `_settle_open_positions` iterates over the pre-populated market; otherwise `active_ids` is empty and the pending key is never deleted.

---

## PR-Q — Docker SQLite volume fix + DB handle guard (2026-03-02)

No new lessons — implementation matched brief. Unit tests for path-guard mutate module-level `_db_instance` and `_db_configured_path` and patch `load_config` to assert re-creation on path change.

---

## PR-S — Mid-market filter + ta_baseline removal (2026-03-04)

✓ When removing a fallback path (ta_baseline), existing integration tests that asserted on its output must be updated — not just unit tests. Grep for the old `setup_id` / `tags` values across all test files before assuming unit tests are the only breakage.
✓ Existing playbook unit tests used `market_odds=0.50` to simplify setup but now fail the new guard. When adding an odds-distance filter, grep test files for hardcoded mid-market odds (0.48–0.52) that expect a signal.

---

## PR-R — Paper+dev min-ticket floor (2026-03-02)

✓ Use `caplog.set_level(logging.INFO)` in tests that assert on `logger.info` (e.g. `event=min_ticket_floor_applied`); default capture can be WARNING-only.

---

## S-000 — Architecture foundation

✓ Contracts first → single import source; fakeredis + conftest avoids real Redis  
✗ Don't name package `redis` → use `redis_layer` (pip collision)  
📖 Read DOC-004 §1 + `src/contracts/__init__.py` before coding; skip full PRD  
➜ Extend `BaseAgent`; absolute imports (`PYTHONPATH=src`); `make test` not pytest

## S-001 — Data acquisition pipeline

✓ Reuse `redis_layer` key helpers + contracts; PipelineAgent follows BaseAgent lifecycle  
✗ Don't guess Gamma API params → confirm `condition_ids`/`market_ids` format  
📖 DOC-004 §4 lists shared infra; check first to avoid re-implementing  
➜ `system:data_stale` = single source of truth for halt; agents that detect stale must set it

## S-007 — OpenRouter integration

✓ Layered design (client, routing, spend_tracker, wrapper); mock requests.post in tests  
✗ API key from env only (not config); fail fast on first call if missing  
📖 Extend existing LLMConfig with task_type_to_model, openrouter_base_url, backoff  
➜ Callers use `OpenRouterWrapper.complete(task_type, messages)`; `from_fallback=True` → set LLM weight 0

## ST-001 — Alpha hypotheses validation

✓ Pure evaluator (input→output, no Redis) → fast tests; separate modules per hypothesis; HypothesisConfig in schema  
✗ Don't put detection logic in evaluator.py → keep in modules for unit-test isolation  
📖 ST-001 §5 + §7 AC enough; ST-002 consumes HypothesisResult.active/.features  
➜ Build HypothesisEvaluatorInput from Redis (`market:*:odds`, `market:*:liquidity`, `price:btc:1m`); use `evaluate_hypotheses_from_config(input, global_config)`

## PR C–F — Dev Plans (2026-02-26)

✓ PR C: Baseline invalidations in ta_signal_builder — use market_odds for price_below/price_above; config default_baseline_time_in_trade_exit_sec  
✓ PR D: market_slug in TradeLog — pipeline writes slug to market odds; executor reads at settlement; frontend keys perfByMarket by slug  
✓ PR E: clear_stale_positions — scan paper:position:* by entry_time; delete executor:last_trade:* (no timestamp = clean slate)  
✓ PR F: CLOB client — Gamma clobTokenIds[0]=YES; overlay CLOB bid/ask in both initial write and 4a re-fetch; Gamma fallback on failure  
✗ PR F: Pipeline step 4a overwrote CLOB overlay — must apply CLOB to clob_data before _write_market_odds  
✓ Market timing: Gamma /events closed=false returns future markets first; current live 5-min window excluded. fetch_current_live_markets(slug) for current+next window; use ONLY current_live (don't merge from_events) so "next" is 9:40-9:45 not 22h away  
✓ CLOB odds: When book is thin, CLOB returns best bid 0.01 / ask 0.99. Reject CLOB if spread > 50¢ (e.g. 0.98); fall back to Gamma outcomePrices

## Phase 1 UAT — Foundation & Data

✓ `make test` covers all 6 UAT scenarios; runbook + log = clear pass/fail  
✗ Ensure venv exists before UAT (`python3 -m venv .venv`); system Python may block pip  
📖 Maps 1:1 to DOC-004 §3 gates; use Testing_Strategy §4 Phase 1 table  
➜ After UAT: (1) Record in DOC-012 log; (2) Add failures to DOC-010; (3) Add DOC-009 entry

## ST-003 — Edge model and economics

✓ Reuse CostModelInput/Output from contracts; CostModelConfig in schema; small modules (cost, break_even, monte_carlo_gate)  
✗ Don't implement full Monte Carlo → spec assigns to S-006; gate function only. Check DOC-005 order (ST-003 before ST-004)  
📖 ST-003 §5 + §7 AC + §8 Test Plan enough; break-even formula in code (may need calibration per spec §10 Q1)  
➜ Callers use `edge_model.compute_cost(...)` → None on invalid/impact over bound; `ev_ok(probability, expected_cost_bps, cost_config)`; S-006 calls `monte_carlo_gate_passed(ev_95th_percentile)`

## ST-004 — Liquidity awareness

✓ Reuse LiquiditySnapshot/Config from contracts; pure functions → fast tests; SlippageTracker with per-market deques  
✗ Default 1% cap → impact max 0.5% (cap/2*liq = 0.005); test with higher cap or lower max_impact_pct. Breach fires once per threshold → add breach_active flag  
📖 ST-004 §5 + §7 AC enough; edge_model/cost.py has impact logic; liquidity adds eligibility gating  
➜ Callers use `check_eligibility(...)` → LiquidityCheckResult; `SlippageTracker.record()` after fills; `effective_min_liquidity()` for raised thresholds

## S-002 — Technical Analyst agent

✓ Indicators → contrarian → signal builder → agent; TA-Lib optional (pure-python RSI/EMA fallback); Redis sorted_set_rev_range_by_rank for "last N"; reuse contracts  
✗ Pipeline doesn't write volume (only price); use fallback_indicators over latency budget; validate ta_agent config in _initialize  
📖 DEV-PLAN-001 + S-002 §7 AC enough; DOC-004 §1 StrategySignal/CostModelOutput shapes; liquidity checker → fill_prob 1/0  
➜ TA writes `signal:ta:{market_id}` Hash; Executor reads via `StrategySignal.from_redis_hash`; TA uses `data_pipeline.market_ids`; Phase 3 gate 1 passes with `tests/integration/test_ta_agent.py`

## S-003 — Risk Management agent

✓ Pure modules (position_sizing, loss_limits, exposure) → deterministic tests; evaluator orchestrates veto precedence; keys_scan + get_trade_logs_since in risk (not redis_layer) avoids redis_layer→contracts dep; RiskPortfolioState in contracts for Executor  
✗ Executor doesn't write trade:log yet → use fixtures; capital_usd MVP = 1.0; open_positions empty until S-004; exposure decay MVP linear (document in code)  
📖 DOC-004 §1 risk:portfolio schema + trade:log fields; liquidity checker cap; config.risk + config.liquidity; S-003 §6 edge cases for reason codes  
➜ Risk writes `risk:portfolio` Hash; Executor (S-004) reads status/reason before placing; Risk reads `trade:log:*` via keys_scan; Phase 3 gate 2, 5 pass with `tests/integration/test_risk_agent.py` and `tests/unit/test_risk_rules.py`

## S-005 — Narrative Detection agent

✓ Modular design (sentiment, social_search, signal_writer) → fast unit tests; NarrativeSignal contract with validation in __post_init__; StubSocialSearch satisfies AC-04 without external deps
✓ Override BaseAgent._run_loop for custom timer interval (30s vs 300s system cycle) — keeps narrative async and off critical path
✗ Don't tie narrative to cycle:data_ready events → use own timer loop; don't add latency guard from BaseAgent (narrative is async, 5s budget not 500ms)
📖 OpenRouterWrapper already enforces daily cap + fallback → no extra cost cap logic needed; from_fallback=True → write neutral signal
➜ Executor (S-004) reads `signal:narrative:{market_id}` when fusing signals; default weight 0.0 means no impact until validated; social search adapters (X/Reddit) are post-MVP

## ST-002 — Strategy Signal playbook

✓ PlaybookConfig + playbook section in config first; then playbook module (range, volume, candle, try_playbook_signal); TA calls evaluate_hypotheses_from_config + try_playbook_signal, falls back to build_ta_signal  
✓ BOS break_direction in hypothesis features (1.0=YES, 0.0=NO) keeps playbook direction logic simple  
✗ At-boundary test: use prices clearly inside tolerance (e.g. 100.1 not 100.2) to avoid float edge 0.002  
📖 AC-07: range gating = is_at_range_boundary(price_series last, support, resistance, tolerance); mid-range → no Spring/Upthrust  
➜ Executor (S-004) will consume StrategySignal from Redis; invalidations (price_below/above, time_expiry_sec, time_in_trade_exit_sec) enforced there

## S-006 — Meta-Learner & Backtester

✓ Pure modules (weight_updater, monte_carlo_runner, circuit_breaker, data_generator, baseline_backtester) → fast unit tests; MetaLearnerAgent overrides _run_loop for 60s interval (async like Narrative)
✓ Reuse get_trade_logs_since from risk; LearnerWeights contract; edge_model.monte_carlo_gate_passed for go-live gate
✗ Hold-out split sensitive to win/loss ordering — tests need shuffled outcomes so both train and holdout have valid win rates; avoid contiguous wins then losses
📖 AC-04 (bounded delta), AC-06 (circuit breaker), AC-08 (hold-out) are must-haves; CLOB recording/replay stubbed for MVP
➜ Executor (S-004) reads learner:weights:current for signal fusion; run_monte_carlo_cycle / run_baseline_backtest_cycle callable on demand

## S-004 — Trader/Executor

✓ Pure executor modules (fusion, consumption_rule, slippage_check, trade_log_writer) → fast unit tests; ClobAdapter interface + Paper + Mock keeps paper path and tests simple
✓ Integration tests seed Redis (signal:ta, risk:portfolio, learner:weights); assert trade log or abstain paths; consumption rule and low-confidence abstain covered
✗ Don't assume config has narrative_agent in loader — ensure _SECTION_CLASSES includes all sections that appear in defaults.yaml (narrative_agent, executor)
📖 AC-01–AC-08 map to unit (fusion, consumption, slippage, trade_log, clob) + integration (executor_agent) + e2e (full_pipeline, slippage reject); paper outcome simulated by probability in agent
➜ CLOB/signing testnet or test_clob_signing integration when moving to live; ExecutorConfig.paper_mode stays True until gate

## ST-005 — Success metrics

✓ Contract-first: ExitReasonCode + TradeLog extensions + success_metrics dataclasses in contracts; metrics package is pure readers (trade log + config + learner health) → easy unit tests
✓ Backward compat: TradeLog.from_redis_hash defaults for missing setup_id/exit_reason_code/gas_usd/llm_usd; existing tests and callers unchanged
✗ Don't add metrics config section for MVP — use existing cost_model, playbook.daily_trade_cap
📖 FR-01–FR-07 map to six metric types + pipeline; FR-09 (walk-forward/OOS) post-MVP; baseline from learner:health
➜ S-008 dashboard will call compute_all_metrics(redis_ops, config, period_end_ts); Phase 6 gates 2 and 4 pass with tests/unit/test_metrics.py

## S-008 — Infrastructure & Deployment

✓ Dockerfile multi-stage (Node for dashboard build) + docker-compose; REDIS_URL in config loader for Docker
✓ FastAPI routes use inline _get_redis_ops(); tests patch these to inject fakeredis → no DI refactor needed
✓ React dashboard minimal (health, metrics, trade log, light/dark); FastAPI serves dist when present
✓ Alerting: payload builder + LogAlertSender always; WebhookAlertSender optional via ALERT_WEBHOOK_URL
✗ Don't run `pytest` raw — use `make test` for PYTHONPATH
📖 Plan §3.1–3.5 task order; dashboard depends on compute_all_metrics, get_trade_logs_since, redis keys
➜ Integrate LogAlertSender into OpenRouter (S-007), Executor (place failure), Risk (drawdown) when wiring alerts; benchmark script documents expected latencies

## Snag List Finalization (DOC-010 cleanup)

✓ Error-injection tests: monkey-patch `redis_ops._r.<method>` to raise `RedisError` → covers all `except` branches cheaply
✓ `connect()`/`reconnect()` testable via monkeypatch of `redis.ConnectionPool` and `redis.Redis`; no real Redis needed
✓ BaseAgent `_run_loop` branches (redis health, cycle error, shutdown) testable by mocking `_check_redis_health` and `cycle_callback`
✓ LogAlertSender wiring: import + one-liner `.send()` in each caller; no constructor args needed (stateless)
✗ Don't leave snag items open indefinitely — batch-resolve with explicit disposition (fix / accepted deviation / post-MVP)
📖 Category B (accepted deviation) and C (post-MVP) items are valid closures; not every item needs a code fix
➜ Zero open items in DOC-010; new items from production use go into fresh entries

## System Integration Testing & Bot Lifecycle (2026-02-18)

✓ `scripts/system_test.py` — 6-phase integration test (preflight, Redis, API, lifecycle, browser, logs) catches issues unit tests miss; 38/38 pass after fixes
✓ Bot start/stop must only target agent services (`docker compose up -d <agents>`), NOT redis/dashboard_api — they are infrastructure that stays running; `docker compose up -d` (all) causes port conflict when called from inside dashboard_api container
✓ Docker image code staleness is a real bug source — `client.r` existed in container but `client.client` on disk; always rebuild after editing route files (`docker compose build <service>`)
✗ Don't access `RedisClient` internals (`.client`, `.r`) in route handlers — use `RedisOperations` methods (`sorted_set_rev_range_by_rank`, `string_get`) which handle errors consistently
✗ Don't assume Polymarket Gamma API `outcomes` field contains dicts with `price` — it's a list of strings; prices are in `outcomePrices` (JSON-encoded string list)
✗ Agent `AGENT_NAME` must match the name in health check `AGENT_NAMES` list — `PipelineAgent` used `"pipeline_agent"` but health.py expected `"data_pipeline"`; heartbeat appeared missing
✗ Don't leave Cursor/IDE debug instrumentation in code (`#region agent log`, hardcoded log file paths) — it pollutes production logs and writes to host-specific paths that don't exist in containers
📖 `docker compose stop <services>` (not `down`) preserves networks/volumes; `--no-recreate` flag on `up` prevents rebuilding running infrastructure
📖 Container DNS resolution fails during initial startup race if agent starts before Docker network is fully configured — `restart: on-failure` handles this, but `depends_on: condition: service_healthy` is better
📖 Log scanners that grep for "error" produce false positives on source code output (e.g. `regex="^(debug|info|warn|error)$"`) — filter by log format, not just keyword
➜ Install Playwright (`pip install playwright && playwright install chromium`) to enable Phase 5 browser tests in `system_test.py`; run full suite with `.venv/bin/python scripts/system_test.py`

## PR B — RSI → Probability Mapping (2026-02-26)

✓ Regime-conditional RSI: range = mean reversion (high RSI ⇒ less YES), trend = momentum (uptrend+high RSI ⇒ more YES); tanh((rsi-50)/12) for smooth saturation; EMA trend_dir from ema_rel/EMA_REL_SCALE  
✓ Caps as risk rails: RSI-only [0.42, 0.58], multi-signal [0.35, 0.65]; prevents phantom edge vs fees/spread  
✓ Unit tests with synthetic indicator dicts (no price series); range/uptrend/downtrend regimes; load_config + RedisClient for agent instantiation  
✗ Downtrend + low RSI: pseudocode yields slight bullish (rsi_effect = rsi_score * trend_dir); test relaxed to bounded-only; if bearish desired, formula would need adjustment  
📖 SPEC-002 ADR documents RSI-as-modulator; DOC-010 #22 resolved

---

## PR L — System Telemetry: Latency Tracking + Cycle Metrics (2026-03-02)

✓ `BaseAgent._running = False` by default — tests that call `_run_loop()` directly must set `agent._running = True` before the call, otherwise the while-loop exits immediately without executing
✓ Cycle latency sorted set: member=`str(latency_ms)`, score=`time.time()` float — lets you query both by value (percentiles via member sort) and by time (score range); consistent pattern for both cycle and settlement keys
✓ `_sorted_set_percentiles` helper avoids code duplication between cycle and settlement stats; pattern: `sorted(float(m) for m, _ in entries)` then index by percentile fraction
✗ Don't confuse `sorted_set_rev_range_by_rank` return type — in fakeredis it returns members-only by default, not (member, score) tuples; the `withscores` param controls this; test assertions must match
📖 Settlement latency tracks wall-clock from `_process_market` entry to each exit point — place `settlement_start_ms = int(time.monotonic() * 1000)` at the very top of the method, before any early returns
📖 `KEY_REGISTRY` count test (`test_registry_count`) must be updated whenever keys are added; easy to miss — currently 25 entries after PR L

## PR K — Agent Observability (2026-03-02)

✓ FastAPI runs sync route handlers in a thread pool — SQLite `:memory:` databases create a new connection per thread, so a seeded in-memory DB is invisible to the route handler. Always use file-based DBs (tmp_path fixture) when testing sync FastAPI endpoints that open their own DB connection.
✓ `unittest.mock.patch(target, side_effect=factory_fn)` is required (not `return_value`) when the patched callable must construct a new object each time it is called — e.g. `_open_weight_history_db` must return a fresh `DatabaseManager` per call, or the thread-pool issue resurfaces.
✓ Routes using `Depends(get_redis_ops)` must be tested via `app.dependency_overrides[get_redis_ops] = lambda: mock_ops`; routes calling `get_redis_ops()` directly must be tested via `patch("module.get_redis_ops", return_value=...)`.
✓ `sorted_set_trim(key, max_count)` already supports a single integer form — no additional overload needed for capping sorted sets to N entries.
✗ Don't mix `return_value` and `side_effect` on the same mock — `side_effect` takes precedence and silently ignores `return_value`.

## PR-T — HTF direction gate (2026-03-04)

✓ RSI direction in trend regime is momentum-aligned, not mean-reverting: `rsi_effect = rsi_score * trend_dir`. In a downtrend (trend_dir=-1), low RSI (oversold) gives `rsi_effect = negative * negative = positive delta` — a slight bullish (bounce) contribution. To produce a strongly bearish base signal for gate testing you need high RSI (overbought) in a downtrend, not low RSI.
✓ The PR-T gate fires on `p` computed from `BASE + delta` (unclamped). If the HTF delta is large enough to push p across 0.50, the gate condition `p <= 0.50` is never satisfied and the gate doesn't fire. Test assertions for the gate must ensure delta_base is large enough negative that delta_base + htf_delta_positive is still ≤ 0.

## PR-U — Hypothesis cleanup (2026-03-04)

✓ When a config field controls whether a code path runs, the inactive branch must still produce the same list length and same setup_id order as the active branch. Callers indexed by position (index 1 = spring, index 2 = upthrust) would break silently if the else-branch returned a shorter list.
✓ Pre-existing tests that hard-code threshold values (e.g. `odds_lag_min_move_bps == 10.0`) must be updated alongside the schema defaults — they're the fastest indicator that old defaults crept in somewhere.
✓ The BOS `_break_and_retest` helper takes `min_bars` from `config.bos_min_bars` (not `config.min_price_bars`). The outer `evaluate_hypotheses` passes `config.min_price_bars` as the `min_bars` guard for `len(price_series)`, but `_break_and_retest` internally uses its own `min_bars` param set from `config.bos_min_bars`. This distinction matters when constructing test price series: you need len ≥ min_price_bars (10) for the outer guard, but the BOS window size is `min(bos_min_bars*3, len)`.

## HL-PR-03 — WS Multiplexer (2026-03-04)

✓ `pytest-asyncio` was absent from `requirements-dev.txt` — added `pytest-asyncio>=0.21.0` and `asyncio_mode = "auto"` in `pyproject.toml`. Without `asyncio_mode = "auto"`, async tests need explicit `@pytest.mark.asyncio` on every function; with it the marker is optional but harmless.
✓ `asyncio.CancelledError` is a `BaseException` (not `Exception`) in Python 3.8+, so `except Exception:` does NOT catch it. Explicit `except asyncio.CancelledError: raise` before the general handler is belt-and-suspenders but safe.
✓ Patching `websockets.connect` with `side_effect=ConnectionError` replaces the callable itself — `websockets.connect(url)` raises before `__aenter__` is reached. Patch target must be the module-level reference: `"venues.hyperliquid.ws_client.websockets.connect"`.
✓ `asyncio.sleep` must be imported via `import asyncio` (not `from asyncio import sleep`) so `patch("…ws_client.asyncio.sleep", …)` correctly replaces the attribute on the module's `asyncio` reference.
✓ `AsyncMock` child attributes (e.g. `mock_ws.send`) are automatically `AsyncMock` in Python 3.8+ — `await mock_ws.send(...)` works without additional configuration.
✓ Pong stale check uses `PING_INTERVAL_SEC + PONG_TIMEOUT_SEC` (20s) not just `PONG_TIMEOUT_SEC`, preventing false-stale on fresh connections. `last_pong_ts` is initialised to `time.monotonic()` at `_message_loop` entry for the same reason.

## HL-PR-01 — Canonical event schemas (2026-03-04)

No new lessons — implementation matched brief. `Side(str, Enum)` and `Timeframe(str, Enum)` make enums JSON-serializable by value without extra `.value` calls in non-strict contexts, while still requiring explicit `.value` in `to_dict()` for guaranteed JSON safety.

## HL-PR-13 — Paper Sim (2026-03-05)

✓ Oracle distance check uses the **best price on the relevant book side** as `entry_px` (best ask for LONG, best bid for SHORT), not the order's limit price. If that side of the book is empty, skip the check and proceed to sweep — the sweep will naturally return `filled=False` with no reject_reason.
✓ For a SHORT, `avg_fill_px < mid_px` produces a negative `(avg_fill_px - mid_px)` term; multiplying by `side_sign=-1` yields positive `slippage_bps`. This keeps the invariant that adverse slippage is always positive regardless of direction — important for downstream slippage circuit breakers that only need to compare against a single positive threshold.
✓ `filled = (filled_size >= order.size)` not `filled_size == order.size` — floating-point accumulation across many levels can leave `filled_size` as e.g. `0.9999999999999999`. Using `>=` is safer for the "fully filled" flag; callers needing exact quantities use `filled_size` directly.
✓ `src/execution/` is deliberately a new package distinct from `src/executor/` (Polymarket). Keeping the HL execution layer in its own top-level package prevents accidental cross-track imports and makes the track boundary clear.

*(Add new entries above this line after each spec session.)*

## HL-PR-05 — Replay Runner (2026-03-05)

✓ `heapq` requires all elements in a tuple to be comparable if earlier fields tie. Adding a monotonic `seq_num` as the third element prevents `TypeError: '<' not supported between instances of 'dict' and 'dict'` when `exchange_ts` and `stream_priority` are equal — never rely on dict comparison as a tiebreaker.
✓ `gzip.open()` does not accept an `mtime` parameter. Use `gzip.GzipFile(filename="", mode="wb", mtime=0, fileobj=buf)` to suppress the timestamp in the gzip header; this is required for byte-identical fixture files committed to git.
✓ The `from_dict()` implementations on all domain event dataclasses read only their expected keys — extra keys (e.g. `_snapshot`) are silently ignored. No stripping needed in the replay runner before calling `cls.from_dict(ev)`.
✓ `bbo` is included in `STREAM_PRIORITY` for forward-compatibility but absent from `STREAM_EVENT_CLASS`. Missing-file WARNINGs for bbo directories are expected and acceptable in current operation (HL-PR-04 never writes bbo files since `normalize_message` returns `None` for bbo).

## HL-PR-08 — Baseline Strategies + Regime Filters + Signal Logging (2026-03-09)

✓ **Warmup count in tests must account for the evaluation bar itself**: `BreakoutStrategy` appends `atr_5m` to its rolling deque on every `on_bar()` call — including the one under test. To assert "insufficient history" with `atr_window=20`, the test must prime with only 18 bars (not 19), so the 19th entry (the eval call) still leaves `len < 20`.
✓ **Strategies that maintain state (prev EMA, ATR deque) must be instantiated once per symbol in production**: `RegimeFilter._prev_ema20_15m` tracks slope across consecutive calls; resetting per bar would always return False on the first call. Test suites must use a fresh instance per test to avoid state leakage between cases.
✓ **Volatility lockout must be checked before regime detection**: the lockout is a mandatory trading halt (§6 Risk Notes), not an entry filter. Checking it first means the regime methods are never called in extreme conditions — keeps them clean and avoids computing slope/ADX when trading is forbidden regardless.

---

## HL-PR-12 — Decision Ledger / Run Store (2026-03-09)

✓ SQLite `:memory:` databases silently ignore `PRAGMA journal_mode=WAL` and remain in `memory` mode. The PRAGMA executes without error, but `SELECT pragma_journal_mode()` returns `'memory'`. WAL tests must use a real file (`tmp_path` fixture) to assert the PRAGMA takes effect.
✓ When a standalone storage class manages its own connection (not using `DatabaseManager`), keep WAL setup in `initialize()` rather than on every connection open — backtest storage is single-threaded so there's no need for thread-local pooling.
✓ Key sanitization is best expressed as a dict comprehension over a copy: `{k: v for k, v in d.items() if not any(word in k.lower() for word in SENSITIVE_WORDS)}`. Simple, no mutation of caller's dict, and trivially testable.
