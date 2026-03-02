# PolyScalper AI — Lessons Learned

**Purpose:** Compound learning across specs. **Read at session start** (with CLAUDE.md, DOC-004, DOC-010). **Update at session end** (after tests pass).

**Format:** `S-XXX` = SPEC-XXX, `ST-XXX` = STRAT-XXX. Entries: ✓ worked | ✗ avoid | 📖 context | ➜ next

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

*(Add new entries above this line after each spec session.)*
