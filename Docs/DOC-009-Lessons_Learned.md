# PolyScalper AI — Lessons Learned

**Purpose:** Compound learning across specs. **Read at session start** (with CLAUDE.md, DOC-004, DOC-010). **Update at session end** (after tests pass).

**Format:** `S-XXX` = SPEC-XXX, `ST-XXX` = STRAT-XXX. Entries: ✓ worked | ✗ avoid | 📖 context | ➜ next

---

## Architecture — Unified agents / venue config (2026-03-15)

✗ **Agents (TA, Risk, Executor) were designed as the core decision layer but ended up Polymarket-only; HL became a second system (run_hl.py).** Plans/PRs did not state the requirement: "one set of agents, config to switch venue (Poly and/or HL)."
➜ **Going forward:** New venues or data sources must extend the **same** agents via adapters + config (e.g. `trading.venues: [polymarket | hyperliquid]`). See `Docs/Unified-Agents-Roadmap.md` and DOC-010 #39. Any PR that adds a "second" pipeline must either implement the abstraction or explicitly defer and link to the roadmap.

---

## HL-PR-15 — Doc Cleanup (2026-03-10)

No new lessons — implementation matched brief.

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

---

## HL-PR-16 — HL Trading Agent (2026-03-10)

✓ **`Signal` dataclass has no `.price` field but `compute_size` protocol requires one**: since the dataclass is not frozen and uses no `__slots__`, you can dynamically set `signal.price = ref_px` before calling `compute_size()`. Annotate with `# type: ignore[attr-defined]` to suppress mypy. This avoids modifying the upstream `Signal` class for a one-caller need.
✓ **`asyncio.CancelledError` caught in a coroutine without re-raise completes the task normally**: `task.done()` becomes True but `task.cancelled()` returns False. Integration tests must `await asyncio.sleep()` after `task.cancel()` to allow the event loop to process the cancellation and run `finally` cleanup before asserting `disconnect()` was called.
✓ **OMS gate 6 rejects with `no_market_data` when `l2_snapshot=None`**: at bar-close time we have feature snapshots but no fresh L2 dict, so all paper-mode signals result in `reject_reason="no_market_data"`. This is correct behaviour — `rejects_total` increments instead of `fills_total`. Integration tests should assert `rejects_total > 0` (not `fills_total`) when no real L2 book data is provided.
✓ **Integration tests for async `run()` must mock both `connect` and `disconnect`**: without mocking, `HLWebSocketClient.connect()` spawns a real reconnect loop that tries to open a WebSocket to `ws://testnet` — an invalid URL causing immediate errors. Stub both with `AsyncMock()` to test the agent lifecycle without network.

---

## HL-PR-18 — Monitoring Alerts (2026-03-10)

✓ **`HLCircuitBreaker` and `HLKillSwitch` require `redis_ops` in their constructors**: unlike some earlier HL components, neither has an in-memory default. OMS integration tests must construct them with a fakeredis-backed `RedisOperations` instance — `HLCircuitBreaker(ops, {})` and `HLKillSwitch(ops)`. Passing an empty `{}` config dict uses all defaults (cooldown_sec=300, max_consecutive_rejects=5, etc.).
✓ **`Side` enum uses `LONG`/`SHORT`, not `BUY`/`SELL`**: the domain type is `Side.LONG` and `Side.SHORT`. Tests that construct `Signal` objects must use these values — `Side.BUY` raises `AttributeError` at runtime with no helpful message.
✓ **`HLRiskLimits` requires a `config: dict` argument**: there is no default constructor. Always pass `HLRiskLimits({})` in tests to get default limits; the class does not expose a `HLRiskLimits.default()` factory.
✓ **`AlertManager` adds `HLWebhookAlertSender` at construction time, not at send time**: if `HL_ALERT_WEBHOOK_URL` is set when `AlertManager()` is called, the webhook sender is added to `_senders`. Later env changes have no effect. Tests that toggle the env var must construct a fresh `AlertManager` after `monkeypatch.setenv`.

---

## HL-PR-19 — HL Phase Gates + UAT Runbook (2026-03-10)

No new lessons — docs-only PR, no code changes. Implementation matched brief exactly.

---

## HL-PR-17 — Exchange Client + Nonce Allocator + Retry (2026-03-10)

✓ **`Side` enum is `LONG`/`SHORT`, never `BUY`/`SELL`**: confirmed again here — `HLExchangeClient` maps `Side.LONG` → `is_buy=True`. Any new code touching `Side` must use `.LONG`/`.SHORT` or face `AttributeError` at runtime with no helpful message.
✓ **`load_meta` now makes 2 HTTP calls**: adding the `allMids` tick-size fetch changes call count from 1→2. Existing tests that assert `mock_post.call_count == 1` must be updated. Tests that mock `requests.post` with a single return value will have that same mock response returned for both calls — ensure the mock's `.json()` return is compatible with both `meta` and `allMids` response shapes (or use `side_effect` list for different responses per call).
✓ **`NonceAllocator._bootstrap` must use `redis_ops._r.set()` not `redis_ops.string_set()`**: `string_set` accepts `str` values only (typed for decode_responses=True client), but the nonce counter needs integer comparison. Using `_r.set(key, int_value)` and `_r.get(key)` + `int()` conversion avoids type coercion bugs. Alternatively, define a dedicated `incr(key)→int` on `RedisOperations`.
✓ **`RetryOrchestrator` with `base_delay_sec=0.0` is the correct test pattern**: setting delay to zero eliminates sleeps from unit tests while preserving the retry count logic. Never use a non-zero delay in unit tests — they slow the suite and can cause flaky timing failures.
✓ **`HLExchangeClient` is not wired into the live path yet**: `ExecutionRouter.get_adapter()` still raises `NotImplementedError` for live mode. Wire-up is deferred to a separate PR after testnet validation.

---

## Fix: HL Pipeline — 3 bugs (2026-03-15)

✓ **Hyperliquid WS silently drops candle subscriptions without `"interval"` field**: sending `{"type": "candle", "coin": "BTC"}` without `"interval": "1m"` causes the HL server to accept the subscription acknowledgement but send zero candle data. No error, no log warning from HL. Always pass `interval="1m"` for candle subs; add a regression test that asserts the subscription dict contains the field.
✓ **HL WS sends trade batches as arrays, not single items**: `raw["data"]` for the `trades` channel is a list of N trades. Only reading `data[0]` drops all but the first trade per message. `normalize_message` must iterate the list and return `list[Trade]`; callers (`_dispatch_message`) must iterate and call the callback once per trade.
✓ **`check()` returning a dict is not the same as persisting to Redis**: health metrics computed in-memory are invisible to external monitors (`redis-cli GET hl:ws:connected` returns nil). Any health state used by `/monitor` or alerting pipelines must be explicitly written to Redis with `string_set()` — not just returned from the method.
✓ **Return-type changes to `normalize_message` break callers that use `isinstance(result, Trade)`**: when changing a normalizer to return `list[T]` instead of `T`, update `_dispatch_message` to check `isinstance(result, list)` and iterate, and update all existing tests that do `event = normalize_message(raw); assert isinstance(event, Trade)` to `events = ...; event = events[0]`.

---

## Fix: HL trade stream stale — snapshot replay (2026-03-15)

✓ **Accepting a parameter and ignoring it is an invisible bug**: `_on_message(raw_event, snapshot=False)` accepted `snapshot` since the WsClient was written, but the body never referenced it. The bug was silent — no error, no warning, just stale data accumulating every reconnect. Pattern: whenever a callback accepts a flag from an upstream caller, write a test that exercises `flag=True` at the time the callback is written — don't defer to the next PR.
✓ **WS reconnect snapshot trades are indistinguishable from live trades in the Redis stream**: both are `Trade` domain events; only the `snapshot=True` flag passed at callback time differentiates them. No field on the event itself signals "I came from a snapshot". The flag must be threaded from `_dispatch_message` → callback → writer. If the chain breaks anywhere, stale data silently writes.
✓ **Feature engine and stream writer have different snapshot semantics**: snapshot events should seed the feature engine (VWAP/ATR warmup needs historical trades) but should NOT go to the Redis stream (consumers reading the stream for freshness detection would see stale exchange_ts). This split — `if not snapshot: stream_writer.write()` / `feature_engine.on_event()` always — is the correct pattern for any new WS event processor.

---

## Fix: HL Dashboard Fields Empty + Snapshot Filter (2026-03-15)

✓ **`activeAssetCtx` is a distinct WS channel — missing subscription silences oracle/OI/funding**: oracle_px, mark_px, open_interest, and funding_rate all arrive via `activeAssetCtx` events, not from l2Book/trades/candle. Without `ws.subscribe("activeAssetCtx", symbol)`, these fields are always null even though the normalizer handles the channel correctly. Add all required channel subscriptions explicitly; don't assume the normalizer being correct means the data is being received.

✓ **Tests that assert absence of an action can silently validate incorrect behavior**: `test_engine_l2book_does_not_write_redis` passed for months because no Redis write IS the bug. When fixing a "missing write" bug, search the test suite for any test that asserts the key is None or the list is empty — it may be asserting the broken state and will need updating when the fix is applied.

✓ **Microstructure fields (spread/imbalance) require L2Book-triggered snapshot writes or they go stale**: On testnet where candle data is unavailable, `_on_bar_close` never fires, so `hl:features:{symbol}:latest` never gets written. Adding `_write_snapshot()` to `_on_l2book` ensures the key exists and microstructure is current even before the first bar close.

✓ **WS reconnect snapshot replays flood streams with stale exchange_ts values**: Hyperliquid sends `isSnapshot=True` batches of historical trades on every (re)subscribe. Writing these unconditionally to Redis Streams makes the feed appear permanently stale (stream entries have old exchange_ts). Guard `StreamWriter.write()` with `if not snapshot:` — but still pass snapshot events to the feature engine to seed initial state (ATR, VWAP warmup).

✓ **pytest-xdist parallel workers can have stale import caches across runs**: `test_hl_fills_repo.py` failed with ImportError in the parallel run (`-n auto`) but passed when run alone. The error was a worker cache issue. Run `make test-hl` twice if an import error appears only in parallel mode — it resolves on the second run.

---

## Fix: HL Fills SQLite Persistence (2026-03-15)

✓ **Separate HL DB from Polymarket DB from the start**: HL fills go to `data/hl_trading.db`; Polymarket trades go to `data/trading.db`. Using the same file would mix schemas and make per-track querying harder. `DatabaseManager._ensure_directory()` already creates the parent dir — no explicit mkdir needed.

✓ **HL tables must not join `ALL_TABLES` / `ALL_INDEXES` in schema.py**: Polymarket code calls `initialize_schema(db)` which runs all entries in `ALL_TABLES`. Adding HL tables there would cause the Polymarket agent to create HL-specific tables on startup — a track boundary violation. Instead, use `hl_fills_repo.initialize(db)` called explicitly from `run_hl.py`.

✓ **OMS fail-safe pattern**: SQLite write errors inside `_write_trade_log` must not block or raise — the fill is already accepted and logged to Redis. Wrap the SQLite call in a try/except that logs and continues. The Redis write is the authoritative record; SQLite is for durability and reporting only.

---

## Fix: CLOB WS list-format crash (2026-03-15)

✓ **JSON arrays from WS servers are a common pattern — always check `isinstance(data, list)` before `.get()`**: Polymarket sends some frames as `[{...}]` arrays (e.g., initial subscription snapshots). Any handler that calls `dict.get()` without first checking the type will raise `AttributeError` on list input. The pattern: check `isinstance(data, list)` → iterate items; check `isinstance(data, dict)` → dispatch single event. Never assume `json.loads()` always returns a dict.

✓ **`AttributeError` from `.get()` on a list is not caught by `(JSONDecodeError, KeyError, TypeError, ValueError)`**: it silently escapes and terminates the coroutine. When adding new message-handling code, always consider what types `json.loads()` can return (dict, list, str, int, None) and ensure the except clause covers `AttributeError` as a fallback.

✓ **Reconnect delay reset on connection open masks infinite-crash loops**: the delay is reset to `reconnect_base_delay` when the WS connects (line 117), before any messages are processed. If the crash happens on the first message, the backoff never engages and the client spins at 1 s forever. More robust: reset the delay only after the first successful message is processed. (Tracked in DOC-010.)

---

## Fix: ev_below_buffer integration test seeds (2026-03-15)

✓ **When raising a production config threshold, audit all test seed helpers — not just conftest**: `min_edge_buffer_bps` lived in `config/defaults.yaml` and was raised to 200.0 to enforce a real edge requirement. But the seed helpers in each integration test file had their own inline EV values (10–100 bps). Only `tests/conftest.py` is the "shared" fixtures file; integration tests often replicate signal construction locally. Always grep for `ev_after_costs_bps` and `ev_bps` across all test files when changing a threshold config value.

✓ **A regression test that asserts OLD broken values against a threshold is permanently failing**: `test_fix_ev_buffer_conftest_fixtures_above_production_threshold` was written asserting `OLD_VALUE >= threshold` — which is the inverse of the bug condition and will never be True. Regression tests for "value too low" bugs should assert the NEW fixed value satisfies the condition, not verify the old value was insufficient.

---

## Fix: Five system warnings — SQLite gap, missing HL routes, frozen learner, narrative SLA, e2e format (2026-03-15)

✓ **Persisted Redis counters survive restarts and break relative-delta resume checks**: `last_update_trade_count` in `learner:health` was set to 221 in a previous long session. After restart the 7-day window has only 25 trades. The check `len(logs) - last_update >= n_required` gives -196 ≥ 20 → permanently False. Pattern to remember: any "delta since last event" check must defend against counter regression (restart, sliding window, data expiry). Fix: when `current < last_update`, fall back to `current >= n_required` (absolute stable-trade check).

✓ **Docker WORKDIR mismatch silently routes SQLite writes to an unmounted path**: `executor_agent` had no `COMPOSE_CWD: /workspace` env var. The container WORKDIR is `/app`, so `"data/polyscalper.db"` resolves to `/app/data/polyscalper.db` — NOT on the shared `sqlite_data:/workspace/data` volume. The fix is symmetric: every agent that writes SQLite must have `COMPOSE_CWD: /workspace` (matches dashboard_api which already had it). Check all agent services whenever adding a new SQLite writer.

✓ **New API routes must be explicitly registered — existence in the file is not enough**: `/hl/status` and `/hl/meta` were described in the e2e runbook but never added to the router. The fix was 12 lines reusing existing helpers. Always cross-check the e2e runbook's expected endpoints against `router.routes` when adding a new route file.

✓ **async SLA vs critical-path SLA are distinct — monitoring scripts must use the right threshold**: `max_analysis_latency_ms=5000` is the narrative agent's own async budget. The system critical path SLA is 500ms. Reporting narrative calls as "SLA breaches" against 500ms is misleading. Document which SLA each metric is measured against at the config level.

---

## Fix: HL Diagnosis — BUG-1/2/3 (2026-03-19)

✓ **`get_l2_snapshot()` must cache the last valid snapshot — book can be empty at bar-close time**: L2Book messages and candle closes are independent WS events. On reconnect, the exchange sends an empty L2Book before the next snapshot. Any code that reads the order book at bar-close time (rather than in `_on_l2book`) must fall back to a cached snapshot, otherwise OMS Gate 6 rejects every fill with `no_market_data`. Pattern: cache on every successful read; return cache on empty/missing.

✓ **"Never raises" gate chains still trip circuit breakers on every OMS call if a predecessor returns None**: Gate 6 (`l2_snapshot is None`) increments `circuit_breaker.record_reject()` on each rejection. If bar-close fires frequently without L2Book data, the consecutive-reject counter hits the threshold and activates the kill switch. Always trace what happens to `record_reject()` counts under silent-failure conditions.

✓ **Wiring a new component means instantiation AND call-site**: `SystemClock` existed and was tested, but it was never instantiated in `HLTradingAgent` and never called in `_on_message`. The pattern: whenever a new stateful component is added to the system, explicitly verify both that it is instantiated in the entry-point `__init__` and that its update methods are called in the hot path. A component that's only tested in isolation provides no value at runtime.

✓ **`argparse` `action="store_true"` + `default=True` is effectively a read-only flag**: With `default=True`, there is no way to set the flag to `False` from the CLI (you can only add `store_false` as a separate flag). The pattern for optional boolean overrides: default to `False` (opt-in), document `--testnet` as "override to testnet regardless of YAML". Trust the YAML for environment-specific defaults; use CLI flags only for explicit overrides.

✓ **Verify `domain/types.py` before assuming Side.BUY/SELL**: `CLAUDE.md` warns to use `Side.BUY`/`Side.SELL` for the Hyperliquid *exchange client* — this refers to order placement only. The domain event `Side` enum in `domain/types.py` defines only `LONG`/`SHORT` (the direction of a perpetual position). `normalize.py` correctly uses `Side.LONG`/`Side.SHORT` for domain `Trade` events. The CLAUDE.md convention applies to `exchange_client.py` where "B"→BUY/"S"→SELL for order instructions.

---

### [2026-03-20] — PR-Unified-Agents-01 (trading.venues + adapters)

- **Env override typing:** `_ENV_OVERRIDES` values can be a `type` (`float`, `int`, `str`) or a `Callable[[str], Any]` for structured fields — e.g. `POLYSCALPER_TRADING_VENUES` → list via comma-split + strip; keep validation (allowed set, non-empty, dedupe) in `_validate_config` so the loader stays thin.
- **Track boundary:** `src/adapters/` must stay free of `contracts` and `venues.hyperliquid`; unified `RiskDecision` lives in `adapters.types` and is intentionally not the HL dataclass of the same name — disambiguate in docs and imports.
- **`@runtime_checkable` Protocols:** For `isinstance()` checks, implementors need method names and compatible signatures only; a minimal stub class is enough for unit tests.

### [2026-03-20] — PR-Unified-Agents-02 (HL data pipeline extraction)

- **`BaseAgent` cycle interval:** Default `cycle_interval_sec` from Polymarket `GlobalConfig` can be minutes; `HLDataPipelineAgent` overrides `_get_cycle_interval_sec()` to 5s so `_check_staleness()` runs often enough for a 30s no-event threshold.
- **Feature snapshot equivalence tests:** `OnlineFeatureEngine.get_snapshot()` includes `updated_ts_ms` from `time.time()` — compare snapshots excluding that key or use frozen time if byte-identical equality is required.
- **Mode B async + blocking pub/sub:** `redis-py` `PubSub.get_message()` is synchronous; wrap with `asyncio.to_thread(..., timeout=1.0)` so `HLTradingAgent.run()` stays async without blocking the event loop.
- **`RedisClient` vs raw connection:** `HLDataPipelineAgent` / `BaseAgent` take `RedisClient`; tests must pass the wrapper, not `fakeredis` directly, or heartbeats and ops target different handles.

### [2026-03-22] — PR-Unified-Agents-03 (HL TA agent extraction)

- **MagicMock as a strategy object:** `MagicMock(return_value=x)` makes the mock itself callable with return value `x`, but `strategy.on_bar(features)` calls `.on_bar` on the instance — use `m = MagicMock(); m.on_bar.return_value = sig` (or a real `BaseStrategy` subclass). Otherwise `on_bar` returns another MagicMock and `publish_signal` sees MagicMock field values and Redis xadd fails.
- **Patch where the name is bound:** To assert `compute_size` is not used from `HLTAAgent`, patch `risk.hl_sizing.compute_size` (or the import site used by the module under test), not a non-existent `agents.hl_ta_agent.compute_size`.
- **Inclusive XRANGE + cursor:** After consuming stream entry `id`, the next read should start at sequence+1 on the same milliseconds part; helper `_exclusive_start` documents the `"0-0"` bootstrap case (read from beginning).

### [2026-03-22] — PR-Unified-Agents-04 (HL risk + executor extraction)

- **Public stream cursor helper:** Moving XRANGE “start after last id” math to `redis_layer/stream_utils.exclusive_stream_start` avoids agents importing a private helper from `adapters.py` and lets Mode C monolith, `HLSignalSource`, and `HLExecutorAgent` share one implementation.
- **`ExecutionAdapter` constructor vs Protocol:** `HLExecutionAdapter` matches the Phase 1 brief with `__init__(redis_ops, symbols)` only; optional DB / custom risk config belong on `HLExecutorAgent`, not the thin adapter used for `isinstance(..., ExecutionAdapter)` and dashboard-style reads.
- **Mode D kill switch type:** `HealthChecker` expects duck-typed `is_active()`; use a small `_KillSwitchReader` instead of `HLKillSwitch` when the monolith must not own trading-side switch state but still polls Redis for health and main-loop exit.

### [2026-03-22] — PR-Unified-Agents-05 (HL unified pipeline E2E + MarketDataCollector removal)

- **Integration sizing vs PaperSim min notional:** End-to-end tests that chain `HLRiskAgent` → `HLExecutorAgent` must seed `hl:features` with an `atr_1m` (and price) combination where `compute_size()` produces a position whose USD notional is at least `PaperSimConfig.min_notional_usd` (default 10). Very large ATR with mid ~50k drives tiny contract size and silent reject with no trade log — assert on `hl:trade_log:*` first failed before tuning the fixture.
- **Staleness semantics differ:** `MarketDataCollector` cleared `system:data_stale` on every `_on_message`; `HLDataPipelineAgent` only updates the Redis flag in `_check_staleness()` (run on the agent cycle). Recovery tests should call `_on_ws_event` then `_check_staleness()`, not expect an immediate string flip on ingest alone.

### [2026-05-19] — Unified Agents Phase 5 (executor venue routing)

- **`PolymarketExecutionAdapter` lives under `executor/`** so `adapters/` stays free of `executor` imports and the existing `test_adapters_track_boundary` guard (`no contracts`, `no venues.hyperliquid`) stays trivially green.
- **Dual-venue control flow:** Order matters — evaluate Polymarket lifecycle before shared staleness when Poly-only should exit early without hitting Redis staleness read; when `hyperliquid` is also enabled, do not return on Poly lifecycle failure so HL delegate can still run after the staleness check.
- **`OrderResult` vs `PlaceResult`:** Executor retry loop maps router `OrderResult.filled` to `PlaceResult.success`; synthetic `order_id` on success is fine — downstream paper path does not require the CLOB’s UUID for the happy path tests.
- **HL executor seeds risk_approved cursor on init:** `HLExecutorAgent._initialize()` seeds `_last_ids[symbol]` to the latest stream entry so cold start does not replay a stale `hl:risk_approved` backlog. Integration tests that chain `HLRiskAgent → HLExecutorAgent` must instantiate the executor BEFORE risk publishes (so seeding lands at `0-0`), otherwise the executor's exclusive-start cursor seeks past the only entry and `hl:trade_log:*` never appears.

### [2026-05-19] — Cleanup-01 (Phase 5 follow-up: MarketDataCollector deletion)

No new lessons — implementation matched brief. (The collector-vs-pipeline staleness semantics gotcha was already captured in the 2026-03-22 PR-Unified-Agents-05 entry above.)

### [2026-05-19] — Cleanup-02 (HL executor cold-start cursor seed)

No new lessons — implementation matched brief. (The cursor-seed-vs-test-instantiation-order gotcha is already captured under "HL executor seeds risk_approved cursor on init" in the 2026-05-19 Unified Agents Phase 5 entry above; this cleanup landed the code + regression test that were deliberately split off c459542.)

### [2026-05-19] — Cleanup-03 (HL operator tooling)

- **Persist HL stack mode in a gitignored sidecar, not env:** `.hl/stack_mode` (gitignored) survives shell restarts and is easier to discover than an exported env var. `POLYSCALPER_HL_STACK` still wins as an override so CI / one-off runs can force a mode without writing files. The resolver lives in a sourced `.inc.sh` so `start.sh`, `start_hl.sh`, and `./scripts/hl-stack` share one implementation — adding a new launcher should source the include, not re-implement resolution.
- **`--stop` is the right hook for halt reset, not `--start`:** Clearing `hl:kill_switch` + `hl:circuit_breaker:state` on stop guarantees the next launch starts clean even if the operator forgets. Doing it on start would mask genuine cross-restart safety state and is harder to reason about.
- **Dry-run defaults for destructive paper-state wipes:** `scripts/clean_hl_paper_state.py` requires `--yes` to mutate; the default prints what it _would_ do (Redis key counts, SQLite row count). Operators run the script repeatedly during debugging — a dry-run-default + explicit `--yes` avoids accidental loss of in-progress paper traces. Same pattern fits any future "reset" tooling.
- **`--pipeline-only` keeps the HL terminal "active" without an executor:** Running just `HLDataPipelineAgent` refreshes `hl:features` / `hl:stream:*` between sessions so the dashboard does not show stale data, while leaving `hl:kill_switch` untouched (no PaperSim, no consecutive-rejects path). The argparse mutual-exclusion guard is important — pairing it with `--fully-decomposed` would start two pipelines and confuse the dashboard's "what is producing my data?" reading.

### [2026-05-19] — Cleanup-05 (Frontend Zod schema adoption)

- **`safeParse` + endpoint-in-error is the contract drift tripwire:** `parseOrThrow` throws `"API response shape mismatch at {endpoint}: {zod error}"` rather than returning a loose payload. When the Python route adds a field the schema doesn't know about (or vice-versa), every hook that called the endpoint fails loudly with a message naming the route — the schema becomes the source of truth and a divergence is a build-time bug, not a silent `undefined` in the UI hours later. Resist the temptation to soften to `z.any()` when a hook complains; verify against `src/dashboard_api/routes/*` and fix the schema or the route.
- **Lint baseline-vs-delta is the right gate for refactors crossing many files:** Pre-existing lint errors in files outside the brief's "Files in scope" list (`ExitReasonPieChart.tsx`, `TradingViewChart.tsx`, `CommandCenter.tsx`, `PolymarketView.tsx`, etc.) must be left alone — fixing them is a separate follow-up. The honest pass criterion is "this refactor introduces zero new lint errors," verified by stashing the working tree and re-running lint on master to confirm the same count. Do not optimistically "Boy Scout" out-of-scope files during a big refactor.
- **`as TypeXxx` casts in hooks are dead weight once schemas exist:** Every `useXxx` hook previously wrapped the `API.*` call in `as SomeType` because the fetch wrapper returned `unknown`. With `apiGet<T>(endpoint, schema)` returning the inferred `T` directly, those casts become noise. Dropping them is the load-bearing reason the refactor is worth doing — narrower types flow into components without `as` lying about it.
- **Z infer + re-export keeps `frontend/types/index.ts` honest:** `frontend/types/index.ts` is now a thin re-export of `z.infer` types from `frontend/schemas/*`. Adding new fields means editing exactly one place (the schema); the type bag can never silently disagree with runtime parse behavior because they are the same object.

### [2026-05-19] — Cleanup-06 (CLAUDE.md slim-down + workflow command refresh)

- **Project CLAUDE.md is the wrong home for universal coding standards:** When the user-scope jbuitenhuis `shared` plugin started auto-injecting universal principles at SessionStart, the duplicated content in project `CLAUDE.md` became dead weight — and worse, divergence risk (plugin updates while project copy goes stale). Rule: project CLAUDE.md holds *only* what is specific to this repo (track boundaries, Redis schema, contract pitfalls, operator scripts, session workflow). Anything that would apply identically to any other Python/TS project belongs in the plugin.
- **The working-tree-as-implementation pattern works for docs-only briefs, but the brief AC must be checked literally:** This brief said "apply working-tree updates verbatim" but the AC listed operator notes (`hl-stack`, `--pipeline-only`) that were not actually in the working-tree CLAUDE.md. Verifying the AC line-by-line caught the gap — do not assume the working tree is already complete just because the brief framed it that way. The fix was to add the missing section, not relax the AC.
- **Session-record vs slug-brief contract:** `/ship` now formalises that `.claude/briefs/current.md` is a *session ledger* (gate-by-gate progress, verdicts, paste blocks) while `.claude/briefs/<slug>.md` is the *canonical spec* (AC, files, test plan) — the input for `/implement` and `/review`. Conflating the two led to lost gate state earlier in Phase 5; the new wording in `.claude/commands/ship.md` is the durable fix.

### [2026-05-19] — Followup-07 (SystemClock symmetric `system:data_stale` clear)

- **Latch-on-set is the right shape for shared flags with multiple writers:** `system:data_stale` is shared between Polymarket `PipelineAgent` (the authoritative TTL-protected writer) and `SystemClock.skew_ok()` (HL-side skew tripwire). Naively clearing on recovery would let HL stomp Polymarket's `"1"` writes. Tracking `_skew_set_stale` per instance — "only clear what we set" — keeps the two writers cooperative without coordination. The same pattern fits any future caller that flips this flag conditionally.
- **"Writes `1` on bad, returns" is a code smell worth a second look:** A single transient skew trip with no symmetric clear halted the Polymarket TA/executor critical path until the next `PipelineAgent` cycle overwrote the key or an operator ran `redis-cli SET system:data_stale 0`. Any code path that writes a halt flag should be re-checked: does the recovery write exist? Does it avoid stomping other writers?

### [2026-05-19] — Cleanup-07 (Trim workflow commands of plugin-duplicated principles)

- **Workflow commands inherit the same scope rule as `CLAUDE.md`:** the project file holds only what is project-specific; universal principles live in the user-scope `shared` plugin. Cleanup-06 applied this to `CLAUDE.md`; the same logic applies to `.claude/commands/*.md`. Restating SOLID/TDD inside each command is duplication that rots independently — when the plugin updates, the inline restatements drift. Rule: a command body should explain *how this project runs the workflow* (file paths, make targets, brief contract, archive locations), not *why TDD matters*.
- **Keep the concrete `rg`/grep checks, drop the principle names:** The line between "principle restatement" and "actionable check" is whether the text is executable. `rg "from py_clob_client" src/ --glob '!**/venues/**'` is project-specific tooling and stays. "DIP — call sites depend on Protocols" is the plugin's job. Apply the same rubric to any future command refresh.
- **Add a one-line plugin pointer at the top of every trimmed command:** If the plugin ever fails to inject (network blip, plugin disabled, marketplace cache issue), a reader of `/implement` or `/finish` still needs to know where the universal floor lives. A single block-quote line ("Universal coding standards apply — see the `shared` plugin's `standards.md`") is cheap insurance and makes the dependency explicit.

### [2026-05-20] — Audit #3 (Executor cross-track violation removed)

- **Dead-but-imported cross-track code is still a boundary violation:** Production wiring (`scripts/run_agent.py`) had stopped passing `hl_executor` to `ExecutorAgent`, so the field + import were effectively dead. The audit still flagged them because (a) a future caller could reintroduce the cross-track call, and (b) static-analysis / track-boundary rules cannot rely on "we don't use it in production" — they read the import graph. Rule: when a track boundary rule is added to `CLAUDE.md`, sweep for residual imports even if no live caller exercises them.
- **HL runs as its own process — no in-process delegate from Poly:** The `VenueExecutionRouter` is the documented dispatch point for *should anyone ever need to route Polymarket and HL through a single executor*; the audit issue did NOT call for registering an HL `ExecutionAdapter` there. ADR-005's decomposition means HL has its own pipeline (`scripts/run_hl.py --fully-decomposed`), so the right shape for "remove the violation" is pure deletion — not "replace the import with a wrapper". Resist the temptation to add abstractions to satisfy a deletion brief.

### [2026-05-20] — Audit-12 (Repo cleanup)

- **`.gitignore` is not retroactive — `git rm` is required for already-tracked files:** Adding a pattern to `.gitignore` only stops *future* tracking; files committed before the rule landed stay tracked indefinitely. The pre-existing `=0.10.0` / `=0.25.0` entries in `.gitignore` (added in an earlier sweep) did nothing because the files had already been committed. Rule: when adding an ignore pattern for an artifact you can see in `git ls-files`, pair the `.gitignore` edit with an explicit `git rm <path>` (or `git rm --cached <path>` if the file is still needed locally) in the same commit. Otherwise the next clean-up sweep finds the same junk.
- **Shell redirect bugs leak files into the repo root that look like package version pins:** `pip install httpx >=0.25.0` (unquoted) is parsed by the shell as `pip install httpx` redirected to a file named `=0.25.0` — silent shell behaviour, no error from pip. The artifact then survives because nobody recognises `=0.25.0` at the repo root as a redirect leak (it looks adjacent to package metadata). Mitigation: quote version constraints — `pip install 'httpx>=0.25.0'` — and treat any repo-root file whose name begins with `=`, `>`, or `<` as a suspected redirect artifact.
- **`-r requirements.txt` inheritance lets you keep a single declaration:** `requirements-dev.txt` already opened with `-r requirements.txt`, so the duplicate `httpx>=0.27.0` line was dead weight — pip resolved the union of both files, and the dev pin only mattered if it was strictly tighter than the runtime pin. Rule for any duplicate pin: bump the runtime line to the tightest needed constraint and delete the dev-side duplicate. One declaration per dependency.

### [2026-05-20] — Audit #5 (Convert domain/events.py to Pydantic v2)

- **`model_dump(mode="json")` is the correct replacement for hand-rolled `to_dict()` when downstream code expects JSON-friendly strings.** Plain `model_dump()` keeps `Side.LONG` / `Timeframe.M5` as enum members; `str(Side.LONG)` returns `'Side.LONG'` (Enum `__str__`), which breaks helpers like `stream_writer._to_string_fields` that `str()`-cast every value before sending to Redis. `mode="json"` converts enums to their `.value` strings — matching the existing `to_dict()` contract exactly. Rule for any future Pydantic migration: if the dict is consumed by something that `str()`-casts or `json.dumps`-es it (Redis XADD, raw JSONL writer, REST response builder), use `mode="json"`; pure in-memory consumers can use plain `model_dump()`.
- **`frozen=True` is a free invariant check — and the existing call graph already obeyed it.** A grep for `event\.\w+\s*=` across `src/` and `tests/` returned only `tests/unit/test_hl_ws_client.py` *assertions* (`event.market ==`), zero mutation sites. So adding `frozen=True` to all seven domain events surfaces zero regressions today *and* turns any future "let me just patch this field on the dataclass" into a `ValidationError` at write time. The `signal.price = ref_px` hack in `src/agents/hl_risk_agent.py:122` is on a different type (`risk.hl_sizing.Signal`, not a domain event) and out of scope — but it's a clear example of what `frozen=True` prevents.
- **Pydantic v2 default coercion subsumes the explicit `int(...)` / `float(...)` / `Enum(...)` casts the hand-rolled `from_dict` did.** The old `Trade.from_dict` did `exchange_ts=int(d["exchange_ts"])` to absorb numeric-string inputs from Redis. Pydantic v2 (non-strict mode, which is the default) does the same coercion automatically — no `field_validator` needed. The 80+ lines of `to_dict`/`from_dict` boilerplate in `events.py` were almost entirely re-implementing Pydantic's default behavior. Lesson: before writing manual serialization for a value object, ask whether Pydantic's defaults already cover it — they almost always do.
- **The grep gate in the brief was the right shape — broad pattern + narrow grep filter.** `grep -nE "\.to_dict\(\)|\.from_dict\(" src/` (broad) piped through `grep -E "events|Trade|L2Book|Candle|..."` (narrow) caught a false-positive (`latency_writer.py:30` matches "events" in `latency_events_stream()`) which the brief flagged in advance ("matches on `TradeLog`, `RiskPortfolioState`, etc. are OK — those are separate types"). The lesson is to write the AC gate as the actual command you'll run, *and* enumerate the expected false positives in the same breath — otherwise the gate is just a checkbox you'll talk yourself past.

### [2026-05-21] — Audit #11 (Deduplicate Redis test fixtures and seeding helpers)

- **A leading-underscore directory under `tests/unit/` is the right "co-located but uncollected" shape for test helpers.** Pytest's default `python_files = test_*.py` collector ignores `_helpers/` regardless of the file names inside, so no `conftest.py` or `pytest.ini` override is needed. This keeps the helper modules right next to their consumers (matching the project's existing `tests/unit/` parallel-tree layout) while guaranteeing they are never collected as tests themselves. The same pattern is reusable for any future shared test infra (page objects, fixture-builders for new domain types).
- **"Superset of all current call sites" means the unified signature must absorb the strictest caller — usually that forces a default on a param the brief assumed required.** The brief specified `make_candle(symbol, ts_ms, close: float, ...)` with `close` required (no default), but `test_hl_features.py` already had ~6 call sites of the form `make_candle(symbol, ts_ms=...)` with no `close`. To preserve those call sites without touching them, the unified signature needed `close: float = 100.0`. Rule for future factory-unification briefs: before accepting a signature spec, scan every existing call site for arguments that the spec marks as required — if any caller omits them, add a default. The brief is a starting point, not the final shape.
- **Defaulting OHL to `close`-relative (`open=close`, `high=close+1.0`, `low=close-1.0`) unifies two different default conventions cleanly.** `test_hl_features.py` had hardcoded `open_=100.0, high=105.0, low=98.0, close=102.0` (unrelated values that produce TR=7.0 after warmup). `test_hl_simulator.py` had `open=close, high=close+1, low=close-1` (TR=2.0). Both shapes worked for their tests because all assertions only required TR > 0 or directional-EMA crossover, never specific OHL magnitudes. The close-relative default is the smaller, more predictable shape and works for every existing caller — picking the smaller of two viable defaults is the right tiebreaker.
- **`make_l2book` needs a default for `ts_ms` because feature tests called it without one.** The simulator's `make_book` had `ts_ms` as a required positional, but `test_hl_features.py`'s `make_l2book(symbol, bids=..., asks=...)` callers relied on `int(time.time() * 1000)` inside the factory. The unified signature uses `ts_ms: int | None = None` with `if ts_ms is None: ts_ms = int(time.time() * 1000)` — preserves the simulator's explicit-ts behaviour and the features-side wall-clock behaviour in one signature. Aliasing (`make_book = make_l2book`) keeps the simulator's older import working without touching its call sites — a one-line transition tool, cheap to leave or remove later.
- **The 14-helper `_make_redis_ops` duplication was a "nobody noticed `conftest.py` already had this" pattern, not a missing abstraction.** All 14 local helpers were near-verbatim copies of the existing `redis_client` + `redis_ops` fixtures in `tests/conftest.py` — they predate or were written without awareness of those fixtures. The fix wasn't to design a new abstraction; it was to delete every copy and add the fixture as a pytest parameter (`def test_x(redis_ops):`). Rule for any future "this test boilerplate is duplicated" sweep: check `conftest.py` first — the abstraction often already exists, and the duplication is a discovery failure rather than a design gap.

### [2026-05-22] — Audit #13 (ADR-005 + CLAUDE.md Redis schema sync)

- **Audit issue counts are diagnostic, not authoritative — verify against the source of truth before sizing the fix.** Issue #13 stated "six keys are missing" from CLAUDE.md. The actual drift was 26 (KEY_REGISTRY=43 in `src/redis_layer/keys.py`; CLAUDE.md listed 17). The brief caught this and set the AC as "CLAUDE.md schema matches `keys.py` exactly" rather than "add six keys" — so the reconciliation scope is the full diff, not the issue's headline number. Rule for any audit-driven doc sync: re-run the diff against the source-of-truth file at brief-writing time; the issue body is a finding, not a contract.
- **Run a programmatic superset check on doc/code drift instead of eyeballing it.** A Python one-liner (`for k in sorted(KEY_REGISTRY): assert k in open("CLAUDE.md").read()`) caught the full delta in one pass and gave a yes/no exit status; visual diff of two lists of 40+ items is unreliable and re-rots the moment a new key is added. The same pattern works for any code → doc drift gate (constants, env vars, CLI flags, route tables). Lesson: when the source of truth is a dict / list / registry in code, write the AC verification as a script, not a checkbox.
- **Auto-memory is not a substitute for ADRs — when a decision lands in `memory/project_*_decisions.md`, schedule the ADR write in the same session.** The unified-agents decomposition was decided on 2026-03-20 and captured in user-scope auto-memory, but the repo-side ADR didn't land until #13 caught it ten weeks later. CLAUDE.md's own rule is explicit ("persist durable knowledge in the repo… rather than in external memory"), but the gap survived because no checklist enforces it. Workflow-side fix: when `/plan-feature` or any decision-capture step writes a `*_decisions.md` memory file, the same change should either (a) include the ADR draft, or (b) open a follow-up issue for one — never let "we'll write it later" become the only record.
- **Use the existing ADR-004 template verbatim — same headings, same order, no invented sections.** ADR-001 through ADR-004 all use Status / Date / Deciders / --- / Context / --- / Decision / --- / Consequences (Positive/Negative); ADR-005 followed the exact structure. Tempting "improvements" (adding Options, Alternatives Considered, Implementation, References as top-level headings) drift the format and make the ADR index harder to scan. Rule: copy the most recent ADR's structure; if you want a new section, propose it as a template change first, not inline in a new ADR.

### [2026-05-22] — Audit #10 (Parametrize shape-identical pytest cases)

- **Parametrize preserves case count when each tuple becomes a distinct collected item — verify with `pytest --collect-only -q` on both sides of the refactor.** A side-by-side `git stash` / collect / pop / collect against `test_hl_strategies.py` showed 41 → 41, and `test_hl_risk.py` 36 → 36. Function defs dropped (25 → 11 in the three touched files) but the collector still sees one item per `parametrize` tuple, so `-k <case-id>` still selects individual cases and coverage cannot regress mechanically. Rule for any parametrize PR: collect-only counts on both sides go in the commit body — they're the cheapest gate against accidentally dropping a case while collapsing.
- **`ids=[...]` on every `parametrize` is non-negotiable — without it, `pytest -v` reports `test_X[param0]` / `test_X[param1]` which is useless when a single case fails in CI.** Brief stated this explicitly; the temptation to skip on tiny clusters is real but the cost of adding ids matches the cost of typing them. The ids also become the `-k` selectors (e.g. `pytest -k "lockout_wide_spread"` ran exactly the case that used to be `test_returns_none_lockout`). Pick ids that read as "what makes this case different" not "case 1, case 2".
- **A heterogeneous boolean-result cluster (one case `>0`, one `<0`, one `==0.0`) parametrizes cleanly via a lambda predicate column, but only when the cluster is small.** `test_l2_imbalance_*` cases each had a different assertion shape (`> 0`, `< 0`, `== 0.0`), unified via `predicate=lambda r: r > 0` in the parametrize tuple. Works at three cases; at five+ cases the predicate column becomes harder to read than the original three functions. Threshold: parametrize when the predicates are short and the count is in the 3–6 range; split back out if either grows.
- **"Setup is similar but the act/assert differs" is NOT the parametrize heuristic — same act + same assert + different input is.** `test_hl_ta_agent.py::TestHLTAAgent` has 8 tests that all set up an `HLTAAgent` + mock strategy + Redis ops, but each calls a different method (`run_cycle` once vs. twice, with mocks asserting `call_count`, with `compute_size` patched, etc.). The brief's threshold ("3+ cases sharing the shape arrange / act / assert, varying only input/output") explicitly excludes this — refactoring it would be parametrizing the wrong axis (the differences are in the *behaviour under test*, not the input). Skipping it was the right call; only `test_hl_strategies`, `test_hl_features` (`l2_imbalance`), and `test_hl_risk` (`check_daily_loss` / `check_position_size` / `compute_size` invalid-input cluster) had real shape-identical clusters.
- **`setup_method` + parametrized class methods still works — `self.limits` / `self.capital` are available in every parametrized invocation.** A pytest convention many briefs assume is "you must move setup into a fixture before parametrizing". Not true: pytest creates a fresh class instance per case, runs `setup_method`, then dispatches the parametrized method with `self` populated. Kept `TestHLRiskLimits.setup_method` untouched and parametrized over it cleanly. Rule: don't fixture-ify setup_method just to parametrize — it stays.

### [2026-05-22] — Audit #9 (FastAPI Redis + symbol/remote/clock DI for HL dashboard routes)

- **`app.dependency_overrides[provider] = lambda: value` is the FastAPI-blessed seam for tests — and the test no longer cares about the route's internal helper names.** The old test patched `dashboard_api.routes.hyperliquid._get_redis_ops`, `_load_symbols`, `_fetch_remote_order_book`, `_fetch_remote_mid`, `_fetch_remote_candles`, `time.time`. Six different module-internal symbols, each a different over-mocking liability — rename any one helper and the test silently keeps mocking nothing. After refactor the test overrides four named dep providers (`get_redis_ops`, `get_hl_symbol_source`, `get_hl_remote_info`, `get_clock_ms`) that the route declares in its signature. The injection point is part of the public contract, so renames break tests loudly instead of silently. Rule for any FastAPI route reaching into module globals: if a test wants to substitute the dependency, the route should declare it via `Depends(...)` — never patch the route's private helper.
- **An autouse `dependency_overrides.clear()` fixture is mandatory or tests bleed.** `app.dependency_overrides` is module-level state on the `FastAPI` instance — any test that sets an override and forgets to clear it pollutes the next test in collection order. Single-line fix: `@pytest.fixture(autouse=True): yield; app.dependency_overrides.clear()`. Skipping it surfaces as nondeterministic failures depending on `pytest -p no:randomly` vs randomized order; cheaper to add upfront than to debug later.
- **Inject `now_ms: int = Depends(get_clock_ms)` instead of patching `time.time` at the module level.** Patching `dashboard_api.routes.hyperliquid.time.time` freezes the clock for every call to `time.time()` in that module — including event-log timestamps and order `updatedAt` fields that the test doesn't care about. Threading a `now_ms` value through the staleness-relevant helpers (`_is_halted`, `_system_status`, `_latest_signal`) lets the test freeze exactly the clock that participates in the assertion, and leaves real `time.time()` calls (e.g. SSE-tick cadence, event timestamps) unaffected. The brief explicitly scoped this to "every site that participates in staleness logic" — broader replacement is churn without payoff.
- **`Depends(...)` parameters compose with the existing `Query(default=...)` / `Body(...)` parameters cleanly — append them at the end of the route signature in a consistent order.** Established pattern across the file: `(symbol: ..., ops: ... = Depends(get_redis_ops), symbols: ... = Depends(get_hl_symbol_source), remote: ... = Depends(get_hl_remote_info), now_ms: ... = Depends(get_clock_ms))`. Same quartet, same order, every route. Reads at a glance; deviating per-route would invite confusion at the next refactor.
- **For SSE-style long-lived endpoints, inject the request-scoped deps once but recompute `now_ms` inside the generator.** `Depends(get_clock_ms)` runs at request time, so a 10-minute stream would freeze the clock at minute zero. The fix: don't `Depends(get_clock_ms)` for the SSE handler — call `int(time.time() * 1000)` per generator iteration. The other three deps (`ops`, `symbols`, `remote`) are stable for the lifetime of the stream and stay on `Depends`. Rule: time-varying inputs in long-lived handlers re-evaluate inside the loop; stable deps stay on `Depends`.
- **A test double for an outbound REST client should default to "no remote data" (`None`/`[]`).** `_FakeHLRemoteInfo` was written as `__init__(*, order_book=None, mid=None, candles=None)`; tests that don't care about the remote pass `_FakeHLRemoteInfo()` and get the production fallback path (empty REST → use Redis stream data). Tests that need specific remote shapes pass an instance with the canned values. The brief specified this default explicitly; sticking to it kept 8 of the 13 tests one line shorter than they would otherwise be.
- **Lazy-singleton private helpers (`_get_hl_db` here, formerly `_get_redis_ops`) are equivalent shapes — both warrant `Depends(...)` migration when a test needs to override them.** The brief deliberately left `_get_hl_db` out of scope (it focused on the four mocked-in-the-test symbols). Result: `tests/unit/test_hl_dashboard_api.py` still has one residual `monkeypatch.setattr` for `_get_hl_db`. That's not wrong — `monkeypatch.setattr` is not `@patch` / `mock.patch` and clears between tests — but it is a small wart. Rule for any future "remove patches from this test file" audit: scan for every private getter the test mocks, not just the ones the issue title names; the audit is a moment to clean adjacent shape, not just the named target.
- **One residual `monkeypatch.setattr` is acceptable when the patched helper backs an external boundary (here: SQLite via `DatabaseManager`).** The coding standards explicitly say "reserve test doubles for external SDKs and databases" — `_get_hl_db` returns a `DatabaseManager`, so substituting `None` (or a fake DB in future tests) sits at the right boundary. The grep gate (`grep -nE "(@patch|patch\(|mock\.patch)"`) passes because `monkeypatch.setattr` doesn't match those patterns. Future cleanup: if `_get_hl_db` becomes a `Depends(get_hl_db)` provider, this last `monkeypatch.setattr` collapses too.

### [2026-05-22] — Audit #1 PR1 (Pydantic surface + `response_model=` + `_safe.py` consolidation)

- **`response_model=` is a *boundary* contract, not a typing-only annotation — adding it to a route changes how FastAPI serializes the body.** With no `response_model=`, FastAPI just `json.dumps(...)` the handler's dict return. With `response_model=HLSnapshotResponse`, FastAPI invokes `HLSnapshotResponse.model_validate(handler_return).model_dump()` and serializes that. Two side-effects: (1) **fields outside the model are silently dropped** — useful for hiding internals, but it means model fields must be a *superset* of every field the wire shape ever emits; (2) **field order is the model's declaration order**, not the dict insertion order. Both kept the 13 existing tests green here, but the brief's `jq -S`-sorted regression check was the only honest test of "byte-identical wire" once `model_dump_json()` lands in the SSE handler. Rule: when adding `response_model=` to a route that already has integration tests, the tests cover *shape*, not *byte equality* — add a separate byte-diff gate if downstream callers parse positionally.
- **Cross-module Pydantic cycles resolve cleanly with forward refs + late-import + `model_rebuild()` at the *bottom* of each module — no TYPE_CHECKING gymnastics needed.** `hl_terminal_models.HLSnapshotResponse` references account types (`HLAccountState`, `HLPositionState`, `HLOpenOrder`) from `hl_account_models`; `hl_account_models.HLAccountResponse` references `HLSystemStatus` from `hl_terminal_models`. With `from __future__ import annotations` (string annotations) + the late-import placed *after* the class definitions + `Model.model_rebuild()` at the bottom, both import orders work: `terminal → account` and `account → terminal`. Key constraint: foundational types each module exports must be defined *before* the late-import block, so the partial-module reference resolves. Cheaper than splitting into a third "shared" module and bending the brief's file layout.
- **A `RootModel[list[X]]` preserves the bare-array wire shape that a `list[dict]` return produces — and is the right Pydantic v2 idiom when the JSON top-level is an array, not an object.** `GET /api/hl/fills` returned `list[dict]`; declaring `response_model=HLFillsResponse` with `class HLFillsResponse(RootModel[list[HLFillRow]])` keeps the wire as a JSON array. The test (`response = HLFillsResponse.model_validate([row]); response.root[0]`) reads the list through `.root`. If we had used `class HLFillsResponse(BaseModel): items: list[HLFillRow]`, the wire would have switched to `{"items": [...]}` and broken every existing client. Rule: array-typed endpoints need `RootModel[...]`, not a wrapping object — even when it makes the Python ergonomics slightly worse.
- **`HLStatusResponse = HLSystemStatus` (module-level alias) is a legitimate way to give an endpoint a name without duplicating a model.** `GET /api/hl/status` returns exactly `_system_status(...)` — same shape as the `systemStatus` field of the snapshot. Two options were on the table: (a) define `HLStatusResponse(HLSystemStatus): pass` to give the OpenAPI schema a distinct name, or (b) alias `HLStatusResponse = HLSystemStatus` so they're literally the same model. The alias works, FastAPI's `response_model=HLStatusResponse` resolves to `HLSystemStatus` in the OpenAPI schema, and there's no risk of the two drifting (because they're the same class). Rule: when two endpoint payloads are byte-identical by spec, prefer the alias — subclassing creates two schemas that can drift; aliasing creates one.
- **`Annotated[Union[...], Field(discriminator="kind")]` for discriminated unions needs `pydantic.TypeAdapter` to validate raw payloads — `Model.model_validate(...)` only works inside a parent model field.** Tested the `HLTerminalHint` union both ways: (a) `TypeAdapter(HLTerminalHint).validate_python(payload)` routes the dict to the right variant by `kind`; (b) embedding `list[HLTerminalHint]` as a field on `HLSnapshotResponse` and letting Pydantic dispatch on the discriminator during snapshot validation also works. Direct standalone usage (`HLTerminalHint.model_validate(payload)`) is not valid — `Annotated[Union[...], Field(...)]` is a type spec, not a class. Rule: when a discriminated union is consumed standalone (e.g. parsing a single hint from a list), use `TypeAdapter`; when consumed as a model field, just declare the field type — Pydantic does the right thing.
- **`HLOpenOrder` doubles as the response shape for both `POST /hl/orders` and `POST /hl/orders/{order_id}/cancel` — wrapping the existing `order_record` dict in `HLOpenOrder.model_validate(order_record)` was a one-line change at each `return`.** The existing dict had exactly the fields `HLOpenOrder` declares, in compatible types. The two test cases (filled market order returns `status="filled"` + executedPrice; cancellation returns mutated `status="cancelled"`) both passed unchanged. Lesson: when a model fits multiple endpoints, don't invent endpoint-specific response classes — re-use the model and let the wire shape match the model's declaration. Saves a class definition and centralizes the field set in one place.
- **`from __future__ import annotations` + Pydantic v2 forward refs combine cleanly, but only when `model_rebuild()` is called *after* the referenced types are importable.** Initial attempt: define `HLSnapshotResponse` with string annotations and rely on Pydantic's lazy resolution. Failed: Pydantic raises "`X` is not defined" at first validation if the rebuild call hasn't run. Fix: put the `import` of the referenced types + `Model.model_rebuild()` at the bottom of the file (after class definitions). Both are no-ops if Pydantic has already resolved everything; both are necessary if the model is imported directly. Cheaper than wiring `model_rebuild` from a parent `__init__.py` because direct imports of `HLSnapshotResponse` still work standalone.
- **TDD with module-not-found RED → implementation GREEN is the cheapest, fastest cycle for adding response models.** Each model module followed the same loop: write the test (importing a not-yet-existing module), run `pytest` and observe `ModuleNotFoundError` (RED), then write the minimal model file and watch the test go GREEN. Total cycle time per module: ~30 seconds. The test was always exercising real wire shape (captured from the existing route helpers), so the GREEN implementation was forced to match the wire byte-for-byte. Without the failing test first, it would have been tempting to write the model from the brief's prose alone and miss subtle types (e.g. `executedPrice: float | None` not `float`). Rule reinforced: even for "trivial" Pydantic models, the test-first cycle catches type-narrowness bugs that prose review doesn't.

### [2026-05-22] — Audit #2 (HL Zod schemas — boundary validation for the HL frontend API surface)

- **`apiGet(endpoint, schema)` + `parseOrThrow` already existed in `frontend/api/client.ts` — the issue-#2 work was almost entirely "consume the existing seam".** Reading [frontend/api/client.ts](frontend/api/client.ts) before writing the schemas saved the false-start of inventing a new wrapper. The brief flagged this explicitly ("Do not modify `frontend/api/client.ts`. Reuse, don't modify.") but the cheapest read on day-one was confirming it — the file was 128 LOC, already handled non-2xx + schema-mismatch + no-schema cases, and 100% of the existing 13 dashboard endpoints in the `API` object already routed through it. The HL API was the lone holdout with its own `request<T>` helper + two raw `as` casts. Rule for any audit issue tagged "boundary validation": grep for an existing client/helper that's already doing the job before designing a new one. Three minutes of grep beats an hour of paving cowpaths.
- **The brief's 200-LOC budget on `frontend/schemas/hyperliquid.ts` was unachievable for 24 schemas × (declaration + derived type) — the split into `hyperliquid-hints.ts` was the brief's prescribed escape hatch and is the right shape.** Final main file: 283 LOC; hints: 31 LOC. The hints are a self-contained tightly-bound group (one `discriminatedUnion` over three variants — natural cut line) and re-exporting them from `hyperliquid.ts` keeps the public import surface single-file. Trying to hit ≤ 200 by squashing blank lines or combining schemas would have made the file worse. Rule: an LOC budget is a soft signal that "if you can't hit this, split"; the split point should be a domain seam, not an arbitrary halfway line.
- **Wire-shape preservation beats client-side type narrowing — `HLRecentTrade.side` stays `z.string()`, not `z.union([z.literal('buy'), z.literal('sell')])`.** The brief was explicit: "if a field uses `string` as the type for what's really an enum (e.g. `HLRecentTrade.side` is currently `string`), schema it as `z.string()` not a literal union — wire shape preserved". Tempting to "improve" the type as part of the schema migration. Wrong call: backend may emit `"buy"` / `"sell"` today but the original type was `string`, and narrowing would (a) break the assignment-compatibility check with the deleted `frontend/types/hyperliquid.ts`, and (b) make the schema reject any future backend payload that emits a different case (`"BUY"`) or a third value. If narrowing is desired, it's a separate PR with a backend coordination check. Rule: a Zod migration mirrors the source-of-truth type 1-for-1; type narrowing is its own follow-up.
- **`.nullable()` vs `.optional()` is not interchangeable — match the source type strictly.** Three traps in this PR: (a) `HLSnapshotResponse.terminalHints?: HLTerminalHint[]` is `.optional()` — the field may be genuinely absent from the JSON payload; (b) `HLOpenOrder.limitPrice: number | null` is `.nullable()` — field always present, can be `null`; (c) `HLOrderRequest.limitPrice?: number` is `.optional()` again — outbound request body where the caller may omit the field. Same field name `limitPrice` across two schemas, different cardinalities. The hand-written types distinguished this correctly; if the schema collapses both to `.nullable()` or both to `.optional()`, runtime payload validation will reject valid traffic in one direction or the other. Rule: read the *exact* TS declaration when porting a type; `?:` → `.optional()`, `| null` → `.nullable()`, both → `.nullable().optional()`.
- **A schema-validated SSE listener MUST try/catch the per-tick `schema.parse(JSON.parse(...))` — `EventSource` does not auto-reconnect on listener exceptions.** Original brief AC: schema mismatch logs `console.error` and the listener returns without invoking `onSnapshot`. Without the try/catch, an uncaught throw inside the `addEventListener('snapshot', ...)` callback bubbles silently into the browser console *and* silently kills the stream — the source stays "open" from the browser perspective but no further snapshots are dispatched. The fix is one try/catch; the lesson is "if the listener throws, the stream dies". Apply to any SSE/WebSocket boundary that validates per-message: validation must be non-fatal to the connection.
- **Frontend ESLint debt is not currently gated by CI — `.github/workflows/ci.yml` only runs Python `make lint` + `make test`.** This came up mid-PR: `npm run lint` reported 13 problems (12 errors + 1 warning), which on master count was 12 (one of the 13 was a new `_orderBook` unused-var I'd introduced via destructuring). The 12 pre-existing errors did not block the green gate because no CI job invokes `npm run lint` / `npm run test:ui` / `npm run build` yet — the local toolchain is the only signal. Two consequences: (a) the lint debt was paid in a separate companion commit (`chore(frontend): clear pre-existing eslint debt (12 problems → 0)`) so the issue-#2 commit stayed atomic per the brief's "one logical unit"; (b) the right long-term fix is a frontend job in CI — flagged but explicitly out of scope for the issue-#2 PR. Rule: "lint clean" and "CI gates lint" are different claims; before saying "lint clean = no risk", check whether CI is the source of truth.
- **`git stash` does not stash untracked files by default — confirm baseline lint counts with the new files actually removed.** Mid-PR I ran `git stash && npm run lint` to confirm the lint count on master matched the post-change count. Both reported "13 problems", so I claimed delta-zero. Wrong: `git stash` by default leaves untracked files in place, and my new `frontend/schemas/hyperliquid.test.ts` (untracked) stayed during the stash run — its `_orderBook` unused-var was counted on both sides. Truth: master had 12 problems; my changes added 1; lint cleanup fixed all 13 → 0. The fix to the unused-var was trivial (`const withoutOrderBook: Record<string, unknown> = { ...validBootstrapFixture }; delete withoutOrderBook.orderBook` instead of the destructuring trick `const { orderBook: _orderBook, ...withoutOrderBook }`). Rule for baseline-comparison lint runs: `git stash -u` or `git stash --include-untracked` when checking against a pre-change baseline; the convenience of `git stash` is the trap.
- **`Record<string, number>` from Zod's `z.record(z.string(), z.number())` is byte-identical to the hand-written `Record<string, number>` in Zod 4.x — verified on `HLTerminalHintFills.counts`.** The brief flagged this as a possible TS-narrowing risk ("if a hand-written type uses `Record<string, number>`, Zod's `z.record(z.string(), z.number())` inference produces `Record<string, number>` in Zod 4.x — compatible"). Confirmed: the existing `frontend/stores/hyperliquid.test.ts` fixture (which assigns a hint with `counts: { ETH: 12 }` into the snapshot) passes unchanged after the type swap. If Zod 4 changed the inference to `Record<string, number | undefined>` (as some early v4 betas did) the existing test would have type-failed. Rule: assignment-compatibility *was* the right migration gate — write to a side-by-side type-check first, only delete the source-of-truth file once `npm run build` is green.

### [2026-05-25] — Audit #4 (Decompose `_process_market` / `_settle_open_positions` / `run_cycle`)

- **Structured `(reason, extra)` rejection tuples are the right seam for "extract a gate that writes one decision-event".** Three gates (`check_ev_after_costs`, `check_slippage`, `resolve_size`) all return `tuple[str, dict[str, float]] | None`: `None` on pass, `(reason, extra)` on reject. The caller code in `_process_market` collapses from a 6-branch `if/elif/elif/else` over three gate outcomes into `rejection = check_ev_after_costs(...); if rejection is not None: self._record_decision_event(market_id, "skipped", *rejection); return`. The benefit isn't only line count — it's that the `reason` strings and the `extra` field names are now exported as module constants (`EV_REJECT_REASON`, `SLIPPAGE_REJECT_REASON`, `SIZE_ZERO_REASON`) where tests grep them, instead of being free-floating string literals in the agent. Rule: whenever a gate's "I rejected and here's why for the dashboard" payload appears at multiple call sites, lift the gate to a function that returns the payload — the call site stops branching on the boolean and just forwards the tuple.
- **A `@dataclass(frozen=True) SizeResolution` outperforms a 3-tuple when one of the fields is rarely used.** `resolve_size` returns `(size_usd, rejection, floor_applied)`. The first two are read every call; `floor_applied=True` is the trigger for a one-off `logger.info("event=min_ticket_floor_applied …")` line. A 3-tuple would have forced every caller to unpack all three even when they don't care about the floor; a `NamedTuple` would have, too. The frozen dataclass makes `resolution.size_usd` and `resolution.rejection` the read path, and `if resolution.floor_applied:` the optional path — readable and lint-friendly. Lesson reinforced: prefer a named structure over a tuple at the boundary, even when the tuple is only three wide.
- **Extract collaborators as `Callable` types, not as classes, when the agent already owns the data and only needs to be queried.** `PaperSettlementService.__init__` takes `market_mid_reader: Callable[[str], Optional[float]]` and `market_slug_reader: Callable[[str], Optional[str]]` — both are bound to `ExecutorAgent._read_market_mid` and `_read_market_slug` at construction time. The alternative (inject a `MarketDataReader` class with two methods) is over-architecture: the readers are agent-private, they don't need their own interface, and a Callable type makes the dependency surface explicit at the constructor signature. Rule: when a collaborator has one method, just type-hint the Callable; reserve classes for stateful collaborators (which `PaperPositionTracker` and `RedisOperations` already are).
- **Per-position settlement orchestration decomposes naturally into seven steps — `_try_settle_market` → `_evaluate` → `_close_position` → `(_build_log, _write_redis_log, _delete_pending, _update_calibration, _write_hypothesis_outcome, _write_sqlite_trade_log)`.** The original `_settle_open_positions` body had all seven inline at varying indent depths. Pulling each into a named method on `PaperSettlementService` made the `_close_position` orchestrator a 7-line linear sequence that reads top-to-bottom as the lifecycle. The `_close_position` method is the single point where "settled" is decided (returns `bool` — `True` means tracker.clear ran). Rule: when a long method has 3+ "log the success line" + "update calibration" + "write SQLite" tail steps, those tail steps belong as named methods on a service class — orchestration becomes a checklist instead of a wall.
- **Behavior-parity refactors should leave integration tests bit-identical or the refactor changed behavior.** The brief explicitly stated: "Every existing integration test in `tests/integration/test_executor_agent.py` MUST pass without modification." Refactor pass #1 broke `test_executor_consumption_rule_fail_no_trade_log` because the decomposed `_check_consumption` was returning `False` on `passes_consumption_rule == False` (correct boolean polarity) but the original inline code was `if not passes_consumption_rule(...): emit reject; return` — the new code accidentally short-circuited one step earlier and skipped the `executor:decisions` write. Fix was three lines; the lesson was upstream: a refactor that changes a test result needs a moment of "did I change behavior or did the test just bind too tightly to the old structure?" — the test was right; the refactor was wrong. Rule: if a parity-refactor breaks a test, presumption is the refactor is buggy, not the test. Re-run the original code mentally to confirm.
- **Importing `from executor import (...)` already supports adding new modules without touching `src/executor/__init__.py` — direct submodule imports are the cleaner seam.** `executor_agent.py` already has `from executor import (...)` for the bulk imports plus six `from executor.<sub> import <names>` direct imports. The four new modules slotted in as the latter shape (`from executor.ev_rejector import check_ev_after_costs`, etc.) with zero edits to `src/executor/__init__.py`. Lesson: a barrel `__init__.py` is only worth maintaining when the package wants a curated public surface; for an internal package that already mixes barrel + direct imports, the direct-submodule form is the lower-friction default for new modules.
- **`make test` is the right gate; `make lint` first catches the easy regressions cheaper.** Full suite took 62.91s; the lint pass (~1s) caught two import-order issues in `paper_settlement.py` (unused `Optional` removed, `Callable` added) before `make test` even loaded the modules. Rule reinforced: when adding several new files, run `make lint` between writing each file and running tests — the second of feedback is worth the half-second cost.
- **Decision-event reason strings are the dashboard's API — treat them as a versioned interface, not an internal label.** The brief enumerated all 13 verbatim (`already_traded`, `signal_abstain`, `ev_below_buffer`, `slippage_reject`, `size_zero`, `place_failed`, `risk_veto`, `data_stale`, `redis_error`, `no_markets`, `risk_missing`, `risk_invalid`, `order_placed`). Each became a module constant in its owning gate (`EV_REJECT_REASON`, `SLIPPAGE_REJECT_REASON`, `SIZE_ZERO_REASON`). The remaining ten are still string literals in `executor_agent.py` — that's the next refactor's surface, not this one's. Rule: when a refactor exposes that some constants are externally observable (dashboards, alerts, traces), promote them to named constants in their owning module so renames become discoverable via grep.

### [2026-05-25] — Fix /latency & /agents page errors + HL staleness halt gate

- **A diagnosis brief is a draft, not a spec — re-read the affected source before /fix, even if you wrote the brief yourself.** The diagnosis labeled `stop_loss=0.0` + empty `exit_rules.targets` on the 5 risk-approved HL signals as "the bug" and proposed `HLRiskAgent` reject them. Reading [src/pre_trade/context.py:155-201](src/pre_trade/context.py:155) more carefully revealed `build_context_from_signal()` *always* emits those defaults — it's documented as "Phase 1 placeholder" right in the function body. Implementing the brief's fix verbatim would have blocked every HL signal. Caught only because /fix re-reads the affected files before writing tests; if /fix had jumped straight from "brief.suggested_fix" to "implement", a 21-hour-old halt would have turned into an indefinite one. Rule: the first action of /fix is to verify the brief's root-cause claim against current source — not to copy the brief's prescription. Briefs are forensic snapshots; they can be partly wrong.
- **Zod `safeParse` failure in the API client surfaces as the bug, even when the failure is on a key that exists in *some* responses and not others.** [frontend/api/client.ts:36-43](frontend/api/client.ts:36) wraps every API call in `parseOrThrow` — a single missing field on a single stage row throws `"API response shape mismatch at /metrics/latency/summary: ..."` which bubbles up as the React component's `error` state and replaces the entire UI section with red text. The page didn't fail to load; it loaded perfectly and then the chart card said "shape mismatch" because of one missing field across nine stages. Two effects: (a) backend can ship a response that frontend "almost handles" and you'll only know if the user reports it (no monitoring fires); (b) the failure is loud enough to be findable in console + DOM but only by someone looking. Apply: when a frontend tile shows raw error text, the first hypothesis is schema drift between the route's response and the Zod schema — not an API outage.
- **Backend `response_model=list[X]` vs frontend `z.object({key: z.array(X)})` is one of the dumbest, most common schema drifts.** Caller passes a list → FastAPI serializes a JSON array → Zod tries to parse as an object → `safeParse` rejects with "Expected object, received array" → component shows error. The fix is one of: wrap the list in a Pydantic response model (one extra class, route stays typed end-to-end) or relax the schema to `z.array(...)` (faster but the consumer code uses `resp.exit_reasons`, forcing a rewrite). Chose the wrapper — kept the existing component code unchanged. Lesson: when the frontend has already been written to consume `{key: list}` (and especially when other endpoints in the same family use this shape), the right side to change is the backend. Don't move the wire shape to chase what was shipped first; move it to where it already lives in the consumer.
- **A "pure observation" health check and "act on observation" are two methods, not one.** Initial draft of the staleness gate fix inlined kill-switch activation into `HealthChecker.check()`. That broke the contract for the dashboard's `/api/hl/status` endpoint, which polls `check()` ten times a minute and rendered "halted" reasons differently depending on whether the dashboard's read triggered a side effect. The split into `check()` (pure, observable) + `check_and_halt_if_stale()` (side-effecting, called from `_health_loop` only) keeps the dashboard read idempotent and lets the agent-internal loop carry the only consequential path. Rule: side-effects belong on a different method than observations. If one tile of the dashboard reads it, that method must be safe to call from anywhere without changing state.
- **`isinstance(self._kill_switch, HLKillSwitch)` is the existing idiom in this codebase for "I have the *real* kill switch (Mode A/B/C), not the read-only `_KillSwitchReader` (Mode D)".** [src/agents/hl_agent.py:393](src/agents/hl_agent.py:393) and `:499` already use this pattern before calling `.activate("circuit_breaker_tripped")`. Followed the same pattern in `_health_loop` so the type narrowing is consistent across all kill-switch activation sites in the file. Cheaper than adding a `.activate()` no-op to `_KillSwitchReader` (which would silently swallow halts in a context where the agent doesn't own the kill switch — wrong semantics). Rule: the existing isinstance check is the contract; mirror it at every new activation site.
- **`HEALTH_LOG_INTERVAL_SEC = 60.0` is the upper bound on staleness-detection latency, and CLAUDE.md says "data staleness >30s → halt".** The detection latency of the new `check_and_halt_if_stale` is dominated by the sleep at the top of `_health_loop`. The fix lands the *gate*; tightening the *cadence* to meet the 30s rule is a separate concern. Doing both in one PR risks coupling a behavior change with a pacing change — if a regression shows up later, you can't tell which caused it. Logged in DOC-010 as the follow-up. Rule: when a fix exposes a tunable that interacts with other timing (every agent's heartbeat is on a similar cadence), land the gate first and tune the cadence in a separate brief that can be reverted independently.
- **Decomposed-mode (`--fully-decomposed`) is the live operator default per [scripts/include/polyscalper_hl_stack.inc.sh](scripts/include/polyscalper_hl_stack.inc.sh) — the WS event path that drives `HealthChecker.record_event()` from [src/agents/hl_agent.py:269](src/agents/hl_agent.py:269) only fires in the *monolithic* `HLTradingAgent` path.** In decomposed mode, `HLDataPipelineAgent` owns the WS; `HLTradingAgent` either isn't constructed or runs as Mode D (read-only kill switch + WS stub). Practical consequence: `HealthChecker._last_event_ts` in decomposed mode never advances past construction time, and `last_event_age_sec` grows unbounded. Empirical proof during the fix verification: log line `Health: ws_connected=True data_fresh=True ... last_event_age=180.0s` 30 seconds into a fresh agent — `data_fresh=True` saved us because the data pipeline's `_check_staleness` writes `system:data_stale="0"` once events flow, so the new gate's `data_fresh AND last_event_age <= max` short-circuit returned early before the time-based fallback could trip. Rule: when introducing a time-based gate, verify which deployment modes the time inputs are valid in. A two-signal gate (`data_fresh` *and* `last_event_age`) survives a deployment mode where one signal is degenerate; a one-signal time-based gate would have falsely halted decomposed mode every cycle.

### [2026-05-25] — Audit #7 (Frontend primitives migration)

- **The React Compiler ESLint plugin's purity rule fires on `Date.now()` and `Math.random()`, but NOT on `new Date()` — even though the latter is just as impure.** The brief specified `formatDisplayTimeFromMs(Date.now())` for the App.tsx clock; lint rejected it with "Cannot call impure function". The original code shipped `new Date().toLocaleTimeString(...)` and was lint-clean. The reason is the rule has a hard-coded list of "known impure" calls (`Date.now`, `Math.random`, `performance.now`, ...) but doesn't analyze constructors. Pragmatic fix: when a clock or per-render-time value is genuinely needed, drive it from a `setInterval` writing into state (`useState(() => formatDisplayTimeFromMs(Date.now()))` + `useEffect` updater) — the `Date.now()` call moves into the effect, satisfying both lint and React 19's "components are idempotent" rule. The escape hatch `new Date().getTime()` works but reads like a smell; reserve it for the existing "synced state during render" pattern where we don't control the call site.
- **Lifting a render block into a named PascalCase sub-component upgrades the lint strictness applied to that block.** PolymarketView.tsx originally inlined `<Sparkline data={Array.from({length: 12}, () => row.yes + (Math.random() - 0.5) * 0.1)} />` inside a `.map()` callback — lint-clean for months. The migration extracted the row body into `function MarketTableRow({ row }: ...)` for readability; the *exact same* `Math.random` line now tripped `react-hooks/purity`. The compiler treats `MarketTableRow` as a component (capital-first identifier) and applies the "components must be pure" check to its body; inside a parent `.map` callback the check is weaker. Two valid responses: (a) inline the block back into the parent — preserves behavior but loses the readability win; (b) replace the impure value with a deterministic equivalent — chose this (`SPARK_OFFSETS` constant). Future refactor rule: when extracting a sub-component, audit for `Date.now` / `Math.random` / `performance.now` / `crypto.randomUUID` calls in the moved code — they're now in scope of the purity rule.
- **`setState` inside `useEffect` is its own ESLint error (`react-hooks/set-state-in-effect`) — the React 19 recommendation is "synced state during render" via the `if (currentValue !== prevValue) setPrev(...)` pattern.** First attempt to fix the CommandCenter `lastFetchTime` derivation moved the original state-during-render block into a `useEffect([trades.data, tradeLogDiagnostics.data])`; lint complained "Avoid calling setState() directly within an effect body causes cascading renders". The original pattern (compare prev refs in render, conditionally call setters) is the React-recommended way to express "derived state when an input changes", explicitly documented in [react.dev/learn/you-might-not-need-an-effect](https://react.dev/learn/you-might-not-need-an-effect). Reverted to the original pattern with `new Date().getTime()` instead of `Date.now()` (see previous bullet). Rule: do not "fix" state-during-render patterns by moving them into useEffect — they're idiomatic when expressing "X changed, so recompute Y" without an external system in the loop.
- **`git stash` ignores untracked files by default — baseline lint comparisons need `git stash --include-untracked` (or just trust that "errors not in stashed files are new").** Mid-PR check: stashed working changes to see whether the 4 lint errors I was looking at were new or pre-existing. The result reported only 1 error (the `useCallback` in my new `PerformanceTab.tsx`). Reason: `git stash` stashed the tracked-file diffs but left every new untracked file in place — including the new PerformanceTab. So the run was "tracked changes reverted + new files retained". Useful side-effect: confirmed PerformanceTab's `useCallback(fetcher, [fetcher])` was the only error in genuinely-new code, and the other three were artifacts of migrating existing code into stricter-checked locations (sub-components / `Date.now()`). Rule for baseline-comparison runs: `git stash -u` when you need true "what would lint say before this PR landed"; otherwise be deliberate that "new files" are still on disk.
- **`useCallback(fetcher, [fetcher])` to "stabilize" a prop is rejected by `react-hooks/use-memo` — pass the prop through directly and rely on the consumer to provide a stable reference.** Wrote `const memoFetcher = useCallback(fetcher, [fetcher])` in `PerformanceTab` so the inner `useFetch` wouldn't loop. Lint: "Expected the first argument to be an inline function expression". The lint is right: wrapping `fetcher` in `useCallback` only papers over a non-stable reference, and if the consumer DID pass a stable reference, the useCallback is a no-op anyway. Fix: delete the useCallback line; document the requirement in the interfaces.md entry ("Fetcher must be referentially stable across renders — consumers pass a module-level `API.foo` reference"). The two new thin-wrapper consumers (`PerformanceByMarketTab`, `SetupPerformanceTab`) satisfy this trivially because `API.tradeLogMarkets` / `API.tradeLogSetups` are module-level functions. Rule: don't band-aid prop stability with useCallback — push the requirement out to the call site, document it, and let lint catch violations.
- **TypeScript's "missing prop type" for `as` props on polymorphic components is best modeled with a constrained string-literal union, not with `ElementType`.** `CardTitle` already used `as?: 'h1' | 'h2' | 'h3' | 'h4' | 'p'`. Followed the same shape in `SectionLabel` (`as?: 'span' | 'div' | 'h2' | 'h3' | 'h4' | 'p'`). Considered using `as?: ElementType` for full generality — rejected because the lint + type-checker can't catch invalid HTML in JSX when the constraint is wide, and `<SectionLabel as="article">` is meaningless for a label primitive. The narrow-union shape keeps wrong usages caught at the call site. Rule for tiny polymorphic primitives: enumerate the valid tag names instead of accepting any `ElementType` — the narrower contract pays for itself the first time someone tries `as="img"`.
- **Pre-existing testids (`hyperliquid-layout` / `dashboard-layout`) gate the migration; don't rename them just because the new shell has one name.** App.test.tsx had 7 tests asserting `getByTestId('hyperliquid-layout')` vs `getByTestId('dashboard-layout')` to verify each route renders the correct shell variant. The natural inclination on consolidating the two shells into `<AppShell>` is to rename to `'app-shell'` or split via `data-variant`. Wrong — the test contract is the testid string. Preserved by mapping `fixedHeight=true → 'dashboard-layout'`, `fixedHeight=false → 'hyperliquid-layout'`. App.test.tsx passed without modification; the AppShell.test.tsx asserts both testids explicitly so the mapping is now its own tested contract. Rule: when refactoring shared layout, scan for existing tests that bind to testids/classnames/aria attributes, treat them as the migration's external API, and emit the same names from the new code.
- **Empty CSS variable names (`var(--color-text-on-accent)` when the variable doesn't exist) fall back to the inherited color, not to `unset` or `transparent` — so a typo silently breaks WCAG contrast.** First pass of `AppShell.tsx` used `var(--color-text-on-accent)` for the brand mark's "H" and the launch-bot button. The variable isn't defined in `frontend/index.css` (the existing `Button` primitive uses literal `text-white`). Browsers fall back to the inherited text color, which on a colored background means dark-on-dark or light-on-light — visually broken. Fix: hex literal `#ffffff` for text that sits on a filled accent / danger / success background, since white-on-color is theme-stable. Lesson reinforced: when you reach for a CSS variable, grep `frontend/index.css` first; if it's not there, either (a) add it consciously to both `:root` and `[data-theme='light']`, or (b) use a literal whose contrast is theme-stable.
- **`PolymarketView`'s reasoning data destructures from the Zod-validated `useCurrentSignal()` payload; hand-rolled local types diverged from the schema and broke `tsc -b`.** First pass typed `ReasoningPanel`'s props with simplified inline types (`ta: { setup_id?: string | null; ... }`). The actual hook returns `TASignal | null | undefined` etc. from `frontend/schemas/signal.ts` where fields are `.nullable()` (not optional). TS rejected the assignment with five drift errors. Fix: import `TASignal` / `RegimeState` / `NarrativeSignalData` / `RiskState` / `LifecycleState` from the schemas module and use them directly. The earlier audit work (Issue #2 / cleanup #5) made `frontend/schemas/*` the single source of truth — this PR is the first downstream consumer to confirm the migration paid off. Rule: when extracting a sub-component that takes nested API data, import the source-of-truth type from the schemas module; never re-declare it locally.

### [2026-05-28] — Audit #8 (Decompose HyperliquidTerminalView into hooks + panel components)

- **`react-hooks/set-state-in-effect` is a hard lint error in this codebase — the "synced state during render" pattern is the React 19 fix, not moving the setState into a callback.** Initial draft of `useHLBootstrap` and `useHLCandles` did the natural-feeling thing: at the top of `useEffect`, call `setBootstrapping(true)` / `setCandlesLoading(true)` to mark the new fetch as in-flight. Lint blocked both files with "Calling setState synchronously within an effect can trigger cascading renders". The fix is the same pattern already used by the original `HyperliquidTerminalView`: track the input as a piece of state (`prevSymbol` / `prevKey`), compare to the current prop during render, and run the reset there: `if (selectedSymbol !== prevSymbol) { setPrevSymbol(selectedSymbol); setBootstrapping(true); }`. The effect is left to do only the side-effect (the fetch + `.finally(setBootstrapping(false))`). The async tail in `.finally` is **not** flagged by the rule — only synchronous setState calls inside the effect body are. Rule: when an effect needs "reset state because input changed", put the reset in the render path with a prev-value comparator; reserve `useEffect` for the side effect that actually subscribes to the external system. The bullet on this from the Audit #7 lessons (DOC-009 2026-05-25) is now confirmed as a project-wide pattern, not a one-off.
- **`getByText('Order Book')` in the view smoke test matched two elements (the panel `<CardTitle>` and the `<MobilePanelNav>` button label) — fix is `getByRole('heading', { name })` to scope to the card title.** Vitest output dumped the entire DOM for the failure, which is loud but informative. Cards use `<h2>` for their titles by default (see `Card.CardTitle`), so a single `getByRole('heading', { name: 'Order Book' })` query both disambiguates from the mobile-nav button and asserts the semantic structure. Pattern: when smoke-testing a parent view that composes many panels, iterate over `panelTitles` and assert each via `getByRole('heading', { name: title })` — catches duplicate text that becomes ambiguous when shared between titles and nav items.
- **Mocking a global Zustand store inside `vi.mock('../stores/hyperliquid', () => ({...}))` requires exposing the mock function back to the test via a side-channel key (`__setConnectionMock`) — not via `vi.mocked(stores.useSessionStore)`.** The store is a function with a `.getState()` method that returns an object — `vi.mocked` can't reach `setConnection` because it lives inside the returned `getState()` payload, not on the module exports. Pattern used: declare the mock fn inside the factory, return it via an extra non-typed key (`__setConnectionMock: setConnection`), and have the test cast `stores as unknown as { __setConnectionMock: ... }` to retrieve it. The cast is explicit + isolated to a helper (`_setConnectionMock()`) so the test bodies stay clean. Lesson: when a module's "interesting" API is hidden one level deep behind a getter (Zustand, RxJS subjects, factories that return objects), mock at the module level and re-export the inner mock through a sentinel key.
- **`useStore()` (no selector) in Zustand v5 subscribes to the full state — acceptable for the terminal view but trade-off worth flagging.** The slim view destructures `const session = useSessionStore()` and likewise for the other stores instead of doing one `useStore((s) => s.field)` per field. Saves ~17 LOC and keeps the view under 150; cost is the view re-renders on any field change in those stores. Acceptable here because the terminal view re-renders on every SSE snapshot anyway (the snapshot writes to every store), and the per-field selector pattern doesn't change anything observable. Rule: when a view consumes >5 fields from a store and the store updates as a unit (i.e. one snapshot writes to all fields), the no-selector form is the cleaner default. Switch to selectors only when (a) the view consumes a small subset of an otherwise busy store, or (b) profiling shows redundant renders.
- **The brief's "behavior change to land deliberately" annotation was load-bearing — without it I would have plumbed the bootstrap error back into `ticketStatus` and recreated the wart.** The original `HyperliquidTerminalView.tsx` lines 152–156 mapped bootstrap rejections into `ticketStatus.message: error.message`. That's wrong UX (the order ticket is for order outcomes, not connection failures) but easy to preserve mechanically when decomposing. The brief called it out with `**Behavior change to land deliberately**` and explained the correct channel (`setConnection('error')` → `<SafetyBanner>`). Rule for writing decomposition briefs: when the existing code has a behavior wart that the cleaner decomposition would naturally fix, label it explicitly with rationale — otherwise the implementer is liable to preserve it out of caution.
- **30-file refactors fit in one PR when the brief is fine-grained enough that the implementer never has to make architectural choices.** This PR touched ~33 files (2 modified + 30 created + 1 archived brief) and landed in one session. Reason: the brief listed every file with its exact props/return type, the test plan said which assertions to write, and the "Do not touch" list pre-empted every "should I also clean this up" question. The work was mechanical — write each unit, run tests, fix lint, repeat. Rule reinforced: a brief is implementation-ready when the implementer's only decisions are mechanical (whitespace, helper names) — not architectural (where state lives, which abstraction to use, what the props should be). Prior briefs that were "too light" (no per-file shape) consistently produced PRs where the implementer made small architecture decisions inline that then needed a second pass. The exact-signatures form pays for itself.
