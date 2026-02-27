# Development Plan: SPEC-004 — Trader/Executor Agent

**Spec:** [SPEC-004-trader-executor-agent.md](Architecture_Specs/SPEC-004-trader-executor-agent.md)  
**Phase:** 5 — Task 12 (implement after S-006)  
**Status:** Planning  
**Date:** 2026-02-16

**Phase 5 overview:** [DEV-PLAN-002-Phase5-Backtester-Executor.md](DEV-PLAN-002-Phase5-Backtester-Executor.md)

---

## 1. Goal

Implement the Trader/Executor agent per SPEC-004: consume StrategySignal, Risk, Learner weights; signal fusion with weighted voting; enforce consumption rule (ev_after_costs_bps > min_edge_buffer_bps) and slippage; paper mode (log intent, write trade log, no CLOB); CLOB adapter (paper + mock, optional testnet); API retry/alert; write `trade:log:{trade_id}` for Meta-Learner and Risk. **One spec per session** — this plan covers S-004 only.

---

## 2. Spec Coverage (SPEC-004)

### 2.1 Functional requirements (FR) → implementation

| FR | Requirement | In scope (MVP) | Notes |
|----|-------------|----------------|-------|
| FR-01 | Signal fusion (TA + optional Narrative); weights from learner:weights:current; abstain if confidence ≤ 0.58 | Yes | Narrative weight 0 ok |
| FR-02 | Consumption rule: expected_edge_bps - expected_cost_bps > min buffer | Yes | ev_after_costs_bps > min_edge_buffer_bps |
| FR-03 | Polymarket CLOB execution (create, sign, submit, cancel, monitor) | Paper + mock; optional testnet | Full live after gate |
| FR-04 | Order lifecycle; nonce; retry max 3 then alert | Yes | Must |
| FR-05 | Slippage protection > 1% → reject | Yes | Must |
| FR-06 | Maker/taker per trade; record realized fill cost | Yes (paper: realized = expected or 0) | — |
| FR-07 | Write trade:log:{trade_id} with all SPEC-000 fields | Yes | Must |
| FR-08 | Structured logging; optional Telegram/Discord | Optional | — |
| FR-09 | Paper mode: full pipeline, log only; no CLOB submit | Yes | Must |
| FR-10 | CLOB/signing validation fail → remain in paper mode | Yes | Must |

### 2.2 Acceptance criteria (AC)

- **AC-01:** Risk approval + confidence > 0.58 → Executor evaluates ev_after_costs_bps and places only if above minimum buffer. **Must.**
- **AC-02:** Fusion uses learner:weights:current; one decision per market. **Must.**
- **AC-03:** CLOB: EIP-712, nonces, idempotent place/cancel/replace. (Paper + mock for gate.) **Must for live path.**
- **AC-04:** Slippage > 1% → reject, do not submit; log. **Must.**
- **AC-05:** Executor writes trade:log with expected_cost_bps, realized cost, fill outcome. **Must.**
- **AC-06:** Paper mode → log intent; no CLOB submit. **Must.**
- **AC-07:** CLOB/signing validation fails → system stays in paper mode. **Must.**
- **AC-08 (DeFi/API enhancement):** API failures: retry max 3 with backoff, then alert; no silent failure.

---

## 3. Scope Summary

| Item | In scope | Defer |
|------|----------|-------|
| Signal fusion | Yes: signal:ta, risk:portfolio, learner:weights:current | — |
| Guardrails | Yes: liquidity min $5k, risk veto, data stale | — |
| Consumption rule | Yes: ev_after_costs_bps > min_edge_buffer_bps | — |
| Paper mode + trade log | Yes: all SPEC-000 §5.1 fields via TradeLog | — |
| Slippage check | Yes: reject if > max_slippage_pct; E2E test 100% reject | — |
| CLOB adapter | Paper + mock; optional testnet; security stubs (env-only keys, rotation stub) | Full live |
| API failure handling | Yes: retry 3, backoff, then alert | — |

---

## 4. Design Choices

- **Signal source:** Read `signal:ta:{market_id}` (StrategySignal) per market; fusion with learner weights; abstain if confidence < min_confidence_threshold or Risk veto.
- **Paper outcome:** Outcome = abstain or simulated win/loss (random or MC-based); realized cost = expected or 0; document in DOC-004/DOC-010.
- **CLOB adapter:** Interface (e.g. ClobClient / OrderExecutor); **paper** impl (no network); **mock** for tests; optional **testnet** impl; keys from env only; stub for key rotation.

---

## 5. Key Files to Add/Change

- **New:** `src/agents/executor_agent.py`; `src/executor/` with e.g. `fusion.py`, `consumption_rule.py`, `slippage_check.py`, `trade_log_writer.py`, `clob_adapter.py` (interface + paper + mock + optional testnet; security stubs).
- **Config:** min_edge_buffer_bps, min_confidence_threshold, max_slippage_pct exist; add executor/paper_mode flag if needed.
- **Contracts:** Use existing StrategySignal, RiskPortfolioState, TradeLog.

### 5.1 Tests

- **Unit:** Fusion and confidence threshold; consumption rule (ev_after_costs_bps vs min_buffer); slippage (reject when > 1%).
- **Integration:** Read Risk, TA, Learner from Redis; compute decision; write trade log (mock CLOB).
- **E2E:** Full pipeline; failure scenarios (slippage >1% rejects 100%; API failure → retry then alert). CLOB/signing test (mock or testnet).

---

## 6. Session Workflow (S-004 Only)

1. **Context:** CLAUDE.md, DOC-004, DOC-009, DOC-010, SPEC-004, `src/contracts/__init__.py`.
2. **Build:** Against this plan and SPEC-004 AC; use contracts from `src/contracts/`; extend BaseAgent; Redis keys from `redis_layer.keys`.
3. **Test:** `make test`; add unit + integration + E2E for S-004 and Phase 5 gate.
4. **Closeout:** DOC-004 §5 log, §4 infra, §3 Phase 5 gates that S-004 enables; DOC-009 S-004 entry; DOC-010; CLAUDE.md source paths.

---

## 7. Prerequisites (Available)

| Component | Location |
|-----------|----------|
| StrategySignal, RiskPortfolioState, TradeLog | `src/contracts/` |
| signal:ta, risk:portfolio, learner:weights:current, trade:log keys | `src/redis_layer/keys.py` |
| min_edge_buffer_bps, min_confidence_threshold, max_slippage_pct | `src/config/schema.py`, `config/defaults.yaml` |
| BaseAgent | `src/agents/base.py` |
| learner:weights:current (populated by S-006) | After Task 11; cold start when empty per SPEC-000 §5.3 |

---

## 8. Build Plan (Ordered Implementation)

Execute in order. One spec per session; run `make test` after each logical step.

### 8.1 Step 1 — Executor config and contracts

- [ ] **Config:** Add `ExecutorConfig` in `src/config/schema.py`: `paper_mode: bool = True`, `retry_max: int = 3`, `retry_backoff_base_sec: float = 1.0`. Wire in `GlobalConfig` and loader; add `executor:` section in `config/defaults.yaml` with `paper_mode: true`.
- [ ] **Contracts:** No new contracts. Use existing `StrategySignal`, `RiskPortfolioState`, `LearnerWeights`, `TradeLog`, `OrderIntent`, `TradeOutcome` from `src/contracts/`. Ensure `TradeLog.to_redis_hash` / `from_redis_hash` used for `trade:log:{trade_id}` (already present).
- [ ] **Params:** Executor reads `min_confidence_threshold` from `config.risk`, `max_slippage_pct` from `config.liquidity`, `min_edge_buffer_bps` from `config.playbook` (all exist).

### 8.2 Step 2 — Executor modules (pure logic, no Redis)

- [ ] **New package:** `src/executor/` with `__init__.py`.
- [ ] **fusion.py:** `fuse_signal(ta_signal: StrategySignal | None, narrative_signal: NarrativeSignal | None, weights: LearnerWeights) -> (direction: str | None, confidence: float, probability: float)`. Weighted vote; if no TA signal or confidence ≤ min_confidence_threshold → abstain (return direction=None). One decision per market; Narrative optional (weight 0 ok).
- [ ] **consumption_rule.py:** `passes_consumption_rule(ev_after_costs_bps: float, min_edge_buffer_bps: float) -> bool`. Return `ev_after_costs_bps > min_edge_buffer_bps`.
- [ ] **slippage_check.py:** `slippage_reject(slippage_pct: float, max_slippage_pct: float) -> bool`. Return `slippage_pct > max_slippage_pct` (reject when true).
- [ ] **trade_log_writer.py:** `build_trade_log(market_id, direction, size, outcome: TradeOutcome, pnl_pct, timestamp_placed, expected_cost_bps, realized_cost_bps, order_intent, filled, timestamp_fill) -> TradeLog`; helper to write to Redis via `redis_ops.hash_set(keys.trade_log(trade_id), log.to_redis_hash())`. Generate `trade_id` (e.g. `f"{market_id}:{timestamp_placed}"` or uuid) in caller/agent.

### 8.3 Step 3 — CLOB adapter (interface + paper + mock)

- [ ] **clob_adapter.py:** Define abstract `ClobAdapter` (or `OrderExecutor`) with `place_order(...) -> PlaceResult`, `cancel_order(...)`, optional `get_fill_status(...)`. Methods return structured result (success, order_id, error_message).
- [ ] **Paper impl:** `PaperClobAdapter`: no network; `place_order` logs intent and returns success with simulated order_id; no real submit.
- [ ] **Mock impl:** `MockClobAdapter` for tests (configurable success/failure, slippage rejection simulation).
- [ ] **Optional later:** Testnet adapter (same interface); keys from env only; stub for key rotation (doc only or no-op function).

### 8.4 Step 4 — Executor agent

- [ ] **New:** `src/agents/executor_agent.py`. Class `ExecutorAgent(BaseAgent)`, name `"executor"`; heartbeat key `system:health:executor`.
- [ ] **Cycle (run_cycle):**  
  1. Check `system:data_stale`; if "1" → skip (no orders).  
  2. Read `risk:portfolio`; if status == "veto" → abstain for all markets, optionally write trade log outcome=abstain where applicable.  
  3. Get market list from `config.data_pipeline.market_ids`.  
  4. For each market_id: read `signal:ta:{market_id}`, optionally `signal:narrative:{market_id}`; read `learner:weights:current` (once per cycle); if empty use cold start TA=1.0, Narrative=0, Learner=0.  
  5. Fusion: `fuse_signal(ta_signal, narrative_signal, weights)`; if direction is None → abstain (log, optionally write trade log with outcome=abstain).  
  6. Consumption rule: if not `passes_consumption_rule(signal.ev_after_costs_bps, config.playbook.min_edge_buffer_bps)` → do not place; log.  
  7. Slippage: if `slippage_reject(estimated_slippage_pct, config.liquidity.max_slippage_pct)` → reject, do not submit; log.  
  8. Call CLOB adapter (paper or mock): place_order; on success write `trade:log:{trade_id}` with expected_cost_bps, realized_cost_bps (paper: use expected or 0), filled=True/False, outcome=abstain or simulated win/loss per design.  
- [ ] **Paper mode:** When `config.executor.paper_mode` is True, use only PaperClobAdapter; never call live CLOB.
- [ ] **API retry (FR-04, AC-08):** For any CLOB/adapter call, retry up to `retry_max` with backoff; after max failures call alert (log or stub); no silent failure.
- [ ] **Exports:** Add `ExecutorAgent` to `src/agents/__init__.py`.

### 8.5 Step 5 — Unit tests

- [ ] **tests/unit/test_executor_fusion.py:** Fusion with weights; confidence below 0.58 → abstain; one decision per market; cold start weights when LearnerWeights empty.
- [ ] **tests/unit/test_executor_consumption_rule.py:** passes_consumption_rule true when ev_after_costs_bps > min_buffer; false otherwise.
- [ ] **tests/unit/test_executor_slippage.py:** slippage_reject true when slippage_pct > max_slippage_pct (e.g. 1%); false when within limit.
- [ ] **tests/unit/test_executor_trade_log_writer.py:** build_trade_log produces TradeLog; round-trip to_redis_hash/from_redis_hash; writer writes to Redis (fakeredis).
- [ ] **tests/unit/test_clob_adapter.py:** Paper adapter logs intent, no network; Mock adapter returns configurable result.

### 8.6 Step 6 — Integration tests

- [ ] **tests/integration/test_executor_agent.py:** With fakeredis: seed `signal:ta:{market_id}`, `risk:portfolio`, `learner:weights:current`; run executor cycle; assert trade log written (or abstain path); paper mode no CLOB submit. Idempotent place (same idempotency key does not double-write trade log if you add idempotency).

### 8.7 Step 7 — E2E and Phase 5 gate alignment

- [ ] **E2E:** Add or extend `tests/e2e/test_full_pipeline.py`: Data → TA → Risk → Executor; trade log present; paper mode only. Slippage > 1% scenario: assert order rejected and logged (100% reject in test).
- [ ] **API failure:** Test retry 3 then alert (stub or log); no silent failure.
- [ ] **Phase 5 gate:** Document that CLOB/signing validation (mock or testnet) is covered by `tests/integration/test_clob_signing.py` (add if missing) and that executor enforces ev_after_costs_bps > min_buffer per `tests/unit/test_executor_rules.py` (or merge into consumption_rule tests).

### 8.8 Step 8 — Session closeout

- [ ] Update **DOC-004** §5 (implementation log), §4 (add `src/executor/`, `src/agents/executor_agent.py`), §3 (Phase 5 gates that S-004 enables).
- [ ] Update **DOC-009** with S-004 entry (what worked, avoid, context tips).
- [ ] Update **DOC-010** if new snags (e.g. paper outcome simulation method, trade_id scheme).
- [ ] Update **CLAUDE.md** source paths: `src/executor/`, `src/agents/executor_agent.py`.

### 8.9 File checklist

| Action | Path |
|--------|------|
| Add | `src/executor/__init__.py` |
| Add | `src/executor/fusion.py` |
| Add | `src/executor/consumption_rule.py` |
| Add | `src/executor/slippage_check.py` |
| Add | `src/executor/trade_log_writer.py` |
| Add | `src/executor/clob_adapter.py` |
| Add | `src/agents/executor_agent.py` |
| Add | `tests/unit/test_executor_fusion.py`, `test_executor_consumption_rule.py`, `test_executor_slippage.py`, `test_executor_trade_log_writer.py`, `test_clob_adapter.py` |
| Add | `tests/integration/test_executor_agent.py` |
| Add/Extend | `tests/e2e/test_full_pipeline.py` (and optionally `test_clob_signing.py`) |
| Modify | `src/config/schema.py` (ExecutorConfig, GlobalConfig) |
| Modify | `src/config/loader.py` (executor section if needed) |
| Modify | `config/defaults.yaml` (executor section) |
| Modify | `src/agents/__init__.py` (export ExecutorAgent) |

### 8.10 AC → Test mapping

| AC | Verification |
|----|---------------|
| AC-01 | consumption_rule unit test; integration test with Risk approved + ev above buffer → trade log written |
| AC-02 | fusion unit test; integration test with learner:weights:current |
| AC-03 | clob_adapter interface + mock; integration/E2E with mock CLOB |
| AC-04 | slippage unit test (reject when > 1%); E2E slippage reject 100% |
| AC-05 | trade_log_writer unit test; integration test trade:log fields |
| AC-06 | integration + E2E with paper_mode=True; no CLOB submit |
| AC-07 | Document: CLOB/signing validation failure → remain paper; testnet/mock test |
| AC-08 | Retry + alert in executor_agent; unit or integration test retry then alert |
