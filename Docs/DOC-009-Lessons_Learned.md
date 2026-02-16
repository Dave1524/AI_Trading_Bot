# PolyScalper AI — Lessons Learned

**Purpose:** Compound learning across specs. **Read at session start** (with CLAUDE.md, DOC-004, DOC-010). **Update at session end** (after tests pass).

**Format:** `S-XXX` = SPEC-XXX, `ST-XXX` = STRAT-XXX. Entries: ✓ worked | ✗ avoid | 📖 context | ➜ next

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

---

*(Add new entries above this line after each spec session.)*
