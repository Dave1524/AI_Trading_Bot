# PolyScalper AI — Snag List

Tracks outstanding items, tech debt, and deviations across all specs. Review at the start of each session.

## Open

| # | Severity | Spec | Item | Notes |
|---|----------|------|------|-------|
| 39 | **HIGH** | Architecture | TA, Risk, Executor are Polymarket-only; HL is a separate system (run_hl.py). Target: **unified agents** — same TA/Risk/Executor, config to enable Poly and/or HL. Not a second codebase. | See `Docs/Unified-Agents-Roadmap.md` and `Docs/PR-Unified-Agents-01-Config-and-Abstractions.md`. **Phase 1 (2026-03-20):** `trading.venues` + `POLYSCALPER_TRADING_VENUES` + `src/adapters/` Protocols/types. **Phase 2 (2026-03-20):** HL ingestion split to `HLDataPipelineAgent` + optional `HLTradingAgent(use_pipeline=True)` / `run_hl.py --use-pipeline` — data pipeline extracted; **Phase 2 complete — remains open until Phase 5** (single TA/Risk/Executor not yet shared). |
| 28 | **LOW** | SPEC-004/008 | Dashboard could add \"blocked reason\" (lifecycle, zero size, risk veto) when signal exists but trade blocked. | Partially addressed: executor cycle_interval_sec=60 in paper mode catches lifecycle=trading; max_position display fixed (was showing 0.00% for 0.47% due to fraction vs %). |

## Resolved

| # | Spec | Item | Resolution | Date |
|---|------|------|------------|------|
| 38 | HL-PR-02/17 | `test_load_hl_config_testnet_defaults_false` fails because config defaults `testnet: true`. | Renamed test to `test_load_hl_config_testnet_defaults_true`; assertion updated to match intentional testnet-first default. | 2026-03-11 |
| 37 | HL-PR-16 | UAT expects `hl:signal:ta:{symbol}` and `hl:risk:portfolio`, but code writes to `hl:signals:{symbol}` (Stream). | Updated DOC-022 §7 P-01 and P-02 to match actual Redis key names (`hl:signals:{symbol}` Stream, `hl:trade_log:{trade_id}` Hash). Deferred `hl:risk:portfolio` to HL Risk Agent implementation. | 2026-03-11 |
| 36 | HL-PR-16/17 | Hyperliquid WS → Redis Streams (`hl:stream:{symbol}:{event_type}`) not yet wired; current HL agent only updates `hl:features:{symbol}:latest`. | Implemented `stream_writer` + wiring from `HLTradingAgent` and `MarketDataCollector`; HL backend readiness UAT re-run with populated `hl:stream:{symbol}:{event_type}` keys. | 2026-03-11 |
| 35 | SPEC-002 | `test_ta_abstains_at_mid_market` and `test_ta_cost_model_integration` failing in working tree due to uncommitted changes to `src/agents/ta_agent.py`. | `ta_agent.py` and `ta_signal_builder.py` changes committed in wip:HL-sprint; tests pass. | 2026-03-10 |
| 23 | SPEC-000 | Agent logging completely silent — `scripts/run_agent.py` never calls `setup_logging()`, so all agents default to Python WARNING level. | `setup_logging()` called in `scripts/run_agent.py`; committed in wip:HL-sprint. | 2026-03-10 |
| 34 | SPEC-004 | Executor crash on paper position open: `could not convert string to float: 'NEUTRAL'`. Narrative bias (YES/NO/NEUTRAL) was passed to float(); PaperPosition expects numeric. | Map bias→float: YES=+confidence, NO=-confidence, NEUTRAL=0.0. | 2026-03-02 |
| 32 | SPEC-001 | Lifecycle stuck in WAITING when no market has resolution_time > now+30s (timezone/timing edge). | pipeline_agent: fallback to resolution_time > now when primary filter yields empty; per-asset + legacy. | 2026-03-02 |
| 33 | SPEC-008 | Polymarket expiry display wrong (e.g. 9m for 5-min markets) when Gamma endDate lacks "Z". | polymarket_markets: append +00:00 for UTC when no tz; ensure expiry_dt is timezone-aware. | 2026-03-02 |
| 30 | SPEC-004 | Executor runs every 5 min; lifecycle is transitioning for 30s per market. When executor and pipeline align, executor often sees transitioning and skips — no trades. | executor.cycle_interval_sec=60 in paper mode; ExecutorAgent._get_cycle_interval_sec() override; BaseAgent._get_cycle_interval_sec() hook. | 2026-03-02 |
| 31 | SPEC-008 | Dashboard Max Position showed 0.00% when risk max_size_pct=0.004711 (0.47%). | max_size_pct is fraction; frontend now displays (risk.max_size_pct * 100).toFixed(2)%. | 2026-03-02 |
| 29 | SPEC-001 | Lifecycle \"resolves\" time 10 min in the past; executor stuck in WAITING so no trades. Caused by (1) Gamma API endDate without \"Z\" parsed as server local time so resolution_time wrong vs time.time(); (2) activation picked first eligible market instead of soonest-upcoming. | polymarket_client: parse endDate as UTC when no tz (append +00:00). pipeline_agent: when WAITING, activate market with min resolution_time > now+30s (per-asset and legacy). | 2026-03-02 |
| 1 | SPEC-000 | `src/redis/` renamed to `src/redis_layer/` to avoid pip collision | Accepted deviation: works correctly; unconventional but documented in CLAUDE.md | 2026-02-17 |
| 2 | SPEC-000 | `redis_layer/operations.py` coverage at 57% | Tests added: error-injection tests for all `except RedisError` branches in `test_redis_ops.py::TestErrorHandling` | 2026-02-17 |
| 3 | SPEC-000 | `redis_layer/client.py` coverage at 67% | Tests added: `connect()` success/failure, `reconnect()` success/failure/attempts in `test_redis_client.py::TestRedisClientConnect` | 2026-02-17 |
| 4 | SPEC-000 | `agents/base.py` coverage at 79% | Tests added: `_run_loop` redis health pause/resume, cycle error → HALTED, `_wait_for_redis` shutdown, `_signal_handler` in `test_base_agent.py::TestRunLoopCoverage` | 2026-02-17 |
| 5 | SPEC-000 | `utils/logging.py` agent_name record factory not fully tested | Test added: `test_agent_name_record_factory` in `test_utils.py` verifies `record.agent` attribute | 2026-02-17 |
| 6 | SPEC-001 | Polymarket Gamma API `condition_ids` param format unverified | Accepted deviation: mock-tested; real API verification at first live integration run | 2026-02-17 |
| 7 | SPEC-001 | E2E with real Gamma API + Binance WebSocket deferred | Accepted deviation: intentionally mocked for CI; real E2E is deployment-time validation | 2026-02-17 |
| 8 | STRAT-003 | p_break_even formula and gas_usd_per_trade are MVP calibration | Deferred to post-MVP; tracked in DOC-017 post-MVP #8 | 2026-02-17 |
| 9 | STRAT-001 | Hypothesis MVP thresholds not validated on live data | Deferred to post-MVP; tracked in DOC-017 post-MVP #9 | 2026-02-17 |
| 10 | STRAT-003 | LLM cost cap enforcement not integrated with agents | Already resolved: Narrative agent uses OpenRouterWrapper which enforces daily cap (Session 9) | 2026-02-17 |
| 11 | STRAT-004 | Cross-market adaptive slippage thresholds | Deferred to post-MVP; tracked in DOC-017 post-MVP #4 | 2026-02-17 |
| 12 | SPEC-003 | Exposure decay formula is MVP linear | Deferred to post-MVP; documented in `risk/exposure.py` | 2026-02-17 |
| 13 | SPEC-003 | `trade:log:*` discovered via SCAN; optional index if slow at scale | Deferred to post-MVP; tracked in DOC-017 post-MVP #6 | 2026-02-17 |
| 14 | STRAT-002 | Playbook volume confidence modifier is no-op until volume pipeline | Deferred to post-MVP; tracked in DOC-017 post-MVP #7 | 2026-02-17 |
| 15 | SPEC-006 | CLOB recording and replay backtester stubbed | Deferred to post-MVP; tracked in DOC-017 post-MVP #1 | 2026-02-17 |
| 16 | SPEC-006 | Circuit breaker N=20 threshold | Deferred to post-MVP; config-driven, revisit per product feedback | 2026-02-17 |
| 17 | SPEC-004 | Paper PnL is simulated (not backtest-quality) | Deferred to post-MVP; documented in DOC-004 §3 Phase 5 note | 2026-02-17 |
| 18 | SPEC-004 | Real slippage at submit requires order book | Deferred to post-MVP; tracked in DOC-017 post-MVP #2 | 2026-02-17 |
| 19 | SPEC-004 | Broker reconciliation design (no code until live CLOB) | Deferred to post-MVP; design documented in DOC-010 | 2026-02-17 |
| 20 | STRAT-005 | Walk-forward backtest OOS with CLOB replay | Deferred to post-MVP; tracked in DOC-017 post-MVP #1 | 2026-02-17 |
| 21 | S-008 | Alert sender not wired into callers | Alert sender wired: `LogAlertSender` integrated into `OpenRouterWrapper._record_failure`, `ExecutorAgent._alert_after_failure`, `RiskManagerAgent.run_cycle` (drawdown veto) | 2026-02-17 |
| 22 | SPEC-002 | RSI-to-probability mapping inverted (RSI 83 → 83% YES, phantom edge) | PR B: regime-conditional modulator, tanh saturation, caps [0.42,0.58]/[0.35,0.65]; `_indicators_to_probability` rewritten | 2026-02-26 |
| 24 | SPEC-004 | Baseline TA signals have `time_in_trade_exit_sec: 0` and no invalidation rules | PR C: ta_signal_builder uses InvalidationRules with time_in_trade_exit_sec=120, price_below/price_above per direction | 2026-02-26 |
| 25 | SPEC-008 | Dashboard "Performance by Market" shows hardcoded "0 trades" fallback | PR D: TradeLog.market_slug; frontend aggregates by market_slug; fallback to market_id | 2026-02-26 |
| 26 | SPEC-004 | Stale paper positions can block trading after crash | PR E: clear_stale_positions on executor startup; stale_position_max_age_sec config | 2026-02-26 |
| 27 | SPEC-001 | Dashboard shows future markets (Feb 27) instead of current live (Feb 26 9:25) | Gamma /events closed=false returns future markets first; added fetch_current_live_markets by slug; pipeline merges current live first | 2026-02-26 |
| — | STRAT-001 | Hypothesis evaluator active/inactive logic missing | Implemented; determinism verified in Phase 2 UAT (TestDeterminism) | 2026-02-16 |
| — | STRAT-003 | Cost model expected_cost_bps computation incomplete | Implemented; hand-calc verified in Phase 2 UAT (test_compute_cost_hand_calculation_taker) | 2026-02-16 |
| — | STRAT-004 | Liquidity eligibility and position cap logic missing | Implemented; all 10 acceptance criteria validated in Phase 2 UAT | 2026-02-16 |
| — | STRAT-003 | LLM cost cap not integrated with Narrative agent | Narrative uses OpenRouterWrapper which enforces daily cap; fallback → neutral signal | 2026-02-16 |
| 28 | HL-PR-16 | `_on_bar_close` passes `l2_snapshot=None` to OMS → all fills rejected as `no_market_data` | **FIXED 2026-03-19**: `OnlineFeatureEngine.get_l2_snapshot()` now caches last valid snapshot and returns it when book is empty. OMS Gate 6 no longer rejects on reconnect gaps or first bars. | 2026-03-10 |
| 29 | HL-PR-16 | `HLTradingAgent.run()` loops until `kill_switch.is_active()` via `asyncio.sleep(1.0)` — 1s polling lag | Acceptable for paper mode. A future improvement is to use an asyncio.Event to signal shutdown immediately instead of polling. | 2026-03-10 |
| 30 | Fix/2026-03-15 | `HealthChecker` or staleness monitors may read `exchange_ts` from the trade stream to determine data freshness. Snapshot-replayed stale trades would still trigger false staleness alarms. Health freshness should use Redis entry ID (write-time) not `exchange_ts`. | Deferred — verify staleness check implementation in monitoring/health.py; update to use stream entry ID if needed. | 2026-03-15 |
| 31 | Fix/2026-03-15 | `StreamWriter` has no trade deduplication. If the same live trade arrives twice (duplicate WS message), it is written twice to `hl:stream:{symbol}:trade`. | Low priority — track `trade_id` set with TTL to deduplicate; defer until duplicate WS messages observed in production. | 2026-03-15 |
| 30 | HL-Fix/2026-03-15 | HealthChecker may use exchange_ts for freshness instead of Redis entry write-time | Snapshot-replayed stale trades have old exchange_ts but fresh Redis IDs. If health check reads exchange_ts, false stale alarms fire after reconnect. Should use entry ID timestamp (Redis write-time), not exchange_ts field. | Deferred |
| 31 | HL-Fix/2026-03-15 | No deduplication in StreamWriter — duplicate WS messages written twice to stream | Low priority. If a live trade arrives twice (HL duplicate), it's written twice. Track seen trade_id set per symbol to deduplicate if this becomes noisy. | Deferred |
| 32 | HL-Fix/2026-03-15 | run_hl.py defaults --testnet=True but config/hyperliquid.yaml has testnet: false — config mismatch | **FIXED 2026-03-19**: `--testnet` default changed to `False`; YAML config respected unless `--testnet` explicitly passed. | Deferred |
| 33 | Diagnose/2026-03-19 | `SystemClock` never instantiated in `HLTradingAgent`; `system:data_stale` never written; staleness gate silently non-functional | **FIXED 2026-03-19**: `self._clock = SystemClock(redis_ops)` added to `__init__`; `_on_message` calls `update_from_exchange()` + `skew_ok()` on every event. | 2026-03-19 |
| 34 | Diagnose/2026-03-20 | `SystemClock.skew_ok()` wrote `system:data_stale="1"` on skew failure but never `"0"` on recovery — a transient skew trip latched the shared halt flag indefinitely, blocking Polymarket TA/executor until `PipelineAgent`'s next cycle or operator intervention | **FIXED 2026-05-19** (Followup-07): `skew_ok()` now performs a symmetric clear — writes `"0"` on recovery **only if** this instance previously latched `"1"` (`_skew_set_stale` per-instance state). Cold-start `True` leaves the key untouched so Polymarket `PipelineAgent`'s authoritative writes are preserved. Closes the clock half of `fix-trading-halted-data-stale.md`; the collector half was closed by Cleanup-01. | 2026-05-19 |
