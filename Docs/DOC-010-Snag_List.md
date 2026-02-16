# PolyScalper AI — Snag List

Tracks outstanding items, tech debt, and deviations across all specs. Review at the start of each session.

## Open

| # | Severity | Spec | Item | Notes |
| 21 | Info | S-008 | Alert sender (LogAlertSender) implemented; not yet wired into OpenRouter >5min, Executor place failure, Risk drawdown | Dashboard and alerting module ready; integration in callers is follow-up |
|---|----------|------|------|-------|
| 1 | Low | SPEC-000 | `src/redis/` renamed to `src/redis_layer/` to avoid pip collision | Works but unconventional; revisit if we add a top-level package wrapper |
| 2 | Low | SPEC-000 | `redis_layer/operations.py` coverage at 57% | Error-handling branches untested; needs fakeredis error injection |
| 3 | Low | SPEC-000 | `redis_layer/client.py` coverage at 67% | `connect()`, `reconnect()` use real Redis; need mock or integration test |
| 4 | Low | SPEC-000 | `agents/base.py` coverage at 79% | `_run_loop()`, `_wait_for_redis()`, signal handlers partially uncovered |
| 5 | Info | SPEC-000 | `utils/logging.py` agent_name record factory not fully tested | Edge case; low priority |
| 6 | Low | SPEC-001 | Polymarket Gamma API `condition_ids` param format unverified | When `market_ids` config used, `/markets` called with array; verify against real API |
| 7 | Low | SPEC-001 | E2E with real Gamma API + Binance WebSocket deferred | Plan listed as optional; integration tests use mocks only |
| 8 | Info | STRAT-003 | p_break_even formula and gas_usd_per_trade are MVP; Polymarket payoff calibration and gas lifecycle source open (spec §10 Q1, Q2) | Documented in code; revisit when calibrating to live data |
| 9 | Info | STRAT-001 | Hypothesis feature computation deterministic but MVP thresholds (odds_lag_min_move_bps=10, wyckoff_min_sweep_bps=15) not validated on live market data | Phase 2 UAT validated determinism; parameter tuning TBD in Phase 3+ when agents run |
| 10 | ~~Low~~ | ~~STRAT-003~~ | ~~LLM cost cap enforcement in place but not yet integrated with TA/Narrative agents~~ | **Resolved:** Narrative agent uses OpenRouterWrapper which enforces daily cap (Session 9, S-005) |
| 11 | Low | STRAT-004 | Slippage tracker per-market state isolated; no cross-market adaptive thresholds yet | MVP per STRAT-004; system-wide learning deferred to Phase 5 (Meta-Learner) |
| 12 | Info | SPEC-003 | Exposure decay formula is MVP linear; refinement deferred to UAT | Documented in risk/exposure.py |
| 13 | Info | SPEC-003 | trade:log:* discovered via SCAN; optional trade:log:index in SPEC-004 if SCAN slow at scale | Document in DOC-010; add index when Executor writes logs |
| 14 | Info | STRAT-002 | Playbook volume confidence modifier (FR-17) is no-op until pipeline provides volume series | missing_volume_no_penalty=True; when volume available, low_volume_penalty applies |
| 15 | Info | SPEC-006 | CLOB recording and replay backtester stubbed; full implementation when CLOB pipeline exists | DEV-PLAN-002a scope |
| 16 | Info | SPEC-006 | Circuit breaker N (stable trades to resume) = 20 per config; exact threshold for "divergence" documented in DOC-004 | Revisit per product feedback |
| 17 | Info | SPEC-004 | Paper outcome = random win/loss by signal probability; trade_id = `{market_id}:{timestamp_ms}`; document if formal MC-based outcome desired later | DOC-004 Session 13. **Paper PnL is simulated** (outcome drawn from signal probability each cycle), not backtest-quality; interpret Phase 5 metrics accordingly (DOC-017 Fix Now #2). |
| 18 | Info | SPEC-004 | Estimated slippage in agent = 0 (paper); real slippage check requires liquidity/order book at submit; MockClobAdapter used in tests for slippage reject | E2E test_slippage_exceeds_one_percent_reject_100_percent |
| 19 | Info | SPEC-004 | **Broker reconciliation (design):** When a real CLOB adapter is added, Executor SHALL reconcile open orders/positions vs broker state every cycle (or every N cycles) and align Risk/Executor state to broker; paper mode unchanged. No code change in Phase 5 (DOC-017 Fix Now #5). | DOC-002 PRD 4.2a |
| 20 | Info | STRAT-005 | FR-09 / AC-06–07: Walk-forward backtest and out-of-sample (20% held out) with CLOB replay deferred to post-MVP | DOC-017 post-MVP #1; metrics (win rate, cost per trade, etc.) implemented and testable |

## Resolved

| # | Spec | Item | Resolution | Date |
|---|------|------|------------|------|
| 1 | STRAT-001 | Hypothesis evaluator active/inactive logic missing | Implemented; determinism verified in Phase 2 UAT (TestDeterminism) | 2026-02-16 |
| 2 | STRAT-003 | Cost model expected_cost_bps computation incomplete | Implemented; hand-calc verified in Phase 2 UAT (test_compute_cost_hand_calculation_taker) | 2026-02-16 |
| 3 | STRAT-004 | Liquidity eligibility and position cap logic missing | Implemented; all 10 acceptance criteria validated in Phase 2 UAT | 2026-02-16 |
| 4 | STRAT-003 | LLM cost cap not integrated with Narrative agent | Narrative uses OpenRouterWrapper which enforces daily cap; fallback → neutral signal | 2026-02-16 |
