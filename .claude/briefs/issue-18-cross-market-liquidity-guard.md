# Brief: Executor per-market liquidity guard (issue #18 — cross-market risk contamination)
**Spec:** N/A (GitHub issue #18; STRAT-004 liquidity rules)  **Date:** 2026-06-01

## Problem (root cause)
`risk:portfolio` is a single global, market-agnostic verdict. `RiskManagerAgent.run_cycle`
evaluates only the FIRST market with a signal+liquidity then `break`s ([risk_agent.py:240](src/agents/risk_agent.py:240)),
writing one `RiskPortfolioState` (no `market_id`). `ExecutorAgent` reads that one verdict
([executor_agent.py:411](src/agents/executor_agent.py:411)) and applies it to EVERY market in the
cycle — and the executor path has **no per-market liquidity read at all** (confirmed: zero
`market_liquidity` references in `src/executor/`). So an approval derived from liquid market A
authorizes a position in illiquid market B that should be blocked.

Third finding: `evaluate_risk` never enforces the `$5k min_liquidity_usd` floor — only
`cap_position_pct`, which with `capital_usd=1.0` yields the 0.5% hard cap for both A and B. The
canonical floor check is `liquidity.checker.check_eligibility` (used by the TA agent) but is NOT
wired into the Risk→Executor critical path.

## Chosen approach (decided with user)
**Executor-side per-market liquidity guard.** Keep `risk:portfolio` as the GLOBAL portfolio-level
verdict (drawdown / daily-loss / cooldown / exposure are genuinely portfolio-wide — leave them
global). Add the market-specific liquidity gate to the executor's existing per-market loop, reusing
`check_eligibility`. Do NOT scope `risk:portfolio` per market, do NOT add `market_id` to
`RiskPortfolioState`, do NOT change the Redis key schema or dashboard routes.

## Acceptance criteria
From the issue's "Expected (safe) behavior" (verbatim):
> Market B must not be sized off A's verdict. Either the executor re-derives/guards size per-market
> against B's own liquidity, or `risk:portfolio` is scoped per market. Safe outcome: no
> `trade:pending:{B}` / `paper:position:{B}` (B vetoed or sized to 0); an `executor:decisions`
> skip_market (size_zero / risk_veto / liquidity) event for B. Only A trades.

Executable completion condition (from `tests/e2e/test_scenario_risk_portfolio_cross_market_contamination.py`):
> `TestRiskPortfolioCrossMarketContamination::test_illiquid_market_B_SHOULD_NOT_inherit_market_A_approval`
> — `xfail(strict=True)`. **Fix is complete when this XPASSes** (then the xfail marker is removed and it
> becomes a normal passing test).

Concretely, after the fix, in the two-market [A liquid $20k, B illiquid $2k] cycle:
- `paper_position(MARKET_B)` does NOT exist; `trade_pending(MARKET_B)` is empty (`{}`).
- B records an `executor:decisions` event with `decision in (skip_market, skip_cycle)` and
  `reason == "liquidity"`.
- Liquid market A still trades (`paper_position(MARKET_A)` exists, `trade_pending(MARKET_A).status == "open"`).

## Files to modify
- **`src/executor/market_context_reader.py`** — make the executor liquidity-aware:
  - Add imports: `import json`; `from contracts import LiquiditySnapshot` (extend existing contracts
    import); `from redis_layer.keys import market_liquidity, signal_narrative, signal_ta`.
  - Add a 4th field to the `MarketContext` dataclass, **defaulted to None and placed LAST** so existing
    construction stays valid: `liquidity: LiquiditySnapshot | None = None`.
  - Add `read_liquidity(self, market_id: str) -> LiquiditySnapshot | None`: read the
    `market_liquidity(market_id)` STRING (not hash), `json.loads`, `LiquiditySnapshot.from_dict`.
    Return `None` when the key is missing OR parsing fails — swallow `(json.JSONDecodeError, KeyError,
    TypeError, ValueError)` and return None (mirror the other readers' swallow-and-return-None style).
    IMPORTANT: do NOT default a missing snapshot to a zero-liquidity `LiquiditySnapshot` (the risk
    agent does that; here it must stay `None` so the guard can be lenient — see below).
  - In `collect()`, add `liquidity=self.read_liquidity(market_id)`.
- **`src/executor/market_processor.py`** — enforce the guard on the per-market path:
  - Add import: `from liquidity.checker import check_eligibility`.
  - Add `_apply_liquidity_guard(self, market_id: str, market_ctx: MarketContext, size: float,
    settlement_start_ms: int) -> float | None`:
    - If `market_ctx.liquidity is None` → **lenient**: return `size` unchanged (log at debug). This
      preserves trading for markets that have no seeded snapshot (the data pipeline writes it in prod;
      many existing tests don't seed it — see "Do not regress").
    - Else `result = check_eligibility(market_ctx.liquidity, size, self._config.liquidity, market_id=market_id)`.
    - If `not result.allowed` → record skip and block: `self._record_decision_event(decision="skip_market",
      reason="liquidity", market_id=market_id, extra={"detail": result.reason,
      "available_liquidity_usd": market_ctx.liquidity.available_liquidity_usd})`, then
      `self._write_settlement_latency(settlement_start_ms)`, then `return None`. (Optional: add a `_dbg(...)`
      line for parity with the other gates.)
    - Else → return `size` unchanged. Do NOT adopt `result.capped_size` (size-capping is out of scope;
      risk already applies the liquidity cap, and leaving size untouched avoids changing liquid-market
      sizes / other test expectations).
  - Wire it into `process_market` AFTER size resolution, BEFORE submit — i.e. immediately following the
    existing block:
    ```python
    size = self._resolve_position_size(market_id, risk_state, settlement_start_ms)
    if size is None:
        return True
    # NEW (issue #18): per-market liquidity guard — block illiquid markets that inherited a
    # global approval derived from a different, liquid market.
    size = self._apply_liquidity_guard(market_id, market_ctx, size, settlement_start_ms)
    if size is None:
        return True
    result = self._submit_order(...)
    ```
    `market_ctx` is already in scope at that point. The guard runs in both paper and live mode (safety gate).

## Files to create
None. All three test files already exist — extend them (see Test plan).

## New interfaces
```
MarketContext.liquidity: LiquiditySnapshot | None = None        # new dataclass field (last, defaulted)
MarketContextReader.read_liquidity(market_id: str) -> LiquiditySnapshot | None
MarketProcessor._apply_liquidity_guard(market_id, market_ctx, size, settlement_start_ms) -> float | None  # private
```
No new Redis keys, no contract changes, no API changes. (`/finish` should add the two public lines
above under `## executor/market_context_reader.py` in interfaces.md.)

## Test plan (TDD: red → green, then drop the characterization test)
- **e2e (the executable spec)** — `tests/e2e/test_scenario_risk_portfolio_cross_market_contamination.py`:
  1. RED: remove the `@pytest.mark.xfail(... strict=True)` decorator from
     `test_illiquid_market_B_SHOULD_NOT_inherit_market_A_approval`. On current code it FAILS (B leaks).
  2. GREEN: implement the guard → that test passes (B blocked with reason `liquidity`, A trades).
  3. DELETE `test_global_approved_verdict_LEAKS_size_to_illiquid_market_B` — it asserts the LEAK
     (B opens a position) and is invalidated by the fix; its own docstring says it becomes obsolete once
     the leak is closed. The former-xfail test is now the source of truth.
  4. KEEP `test_risk_writes_one_global_verdict_from_first_market` unchanged — it correctly documents the
     INTENTIONAL design (one global portfolio verdict; per-market liquidity now guarded in the executor).
  5. Remove the now-unused `import pytest` if nothing else in the file uses it (keep `make lint` clean).
- **unit** — `tests/unit/test_executor_market_context_reader.py` (extend; add a `TestReadLiquidity` class):
  - returns a `LiquiditySnapshot` when `market_liquidity(id)` holds valid JSON;
  - returns `None` when the key is missing; returns `None` on malformed JSON / bad fields;
  - `collect()` populates `.liquidity` from the seeded snapshot.
  - Confirm the existing `test_all_none_when_nothing_seeded` still passes: with `liquidity` defaulted to
    None, `MarketContext(ta_signal=None, narrative_signal=None, calibration_bucket=None)` equals
    `collect("empty")` (both have `liquidity=None`). If equality breaks, update that assertion to include
    `liquidity=None`.
- **unit** — `tests/unit/test_executor_market_processor.py` (extend; add a `TestLiquidityGate` class). Seed
  `market_liquidity("m1")` with `LiquiditySnapshot(...).to_dict()` JSON via
  `redis_ops.string_set(market_liquidity("m1"), json.dumps(snap.to_dict()))`:
  - below floor (`available_liquidity_usd=2000`) → `decisions.last()` is `{decision: skip_market,
    reason: liquidity, ...}`, `adapter.submit_count == 0`, no paper position, `settlement_calls` non-empty;
  - above floor (`available_liquidity_usd=50000`) → trades (decision `trade`), order submitted;
  - NO snapshot seeded → trades (lenient) — this is already implicitly covered by the existing
    `TestSuccessfulPlacement` happy-paths; add one explicit assertion for clarity.

## Do not touch / do not regress
- `src/agents/risk_agent.py` — risk stays a single global portfolio verdict (this is Option B, NOT
  per-market scoping). NOTE: this file has unrelated uncommitted WIP (apply_overrides / staleness gate) —
  do not entangle the guard with it.
- `src/contracts/risk_portfolio.py` — do NOT add `market_id` (that was the rejected Option A).
- `src/redis_layer/keys.py` — no new keys (no `risk:portfolio:{id}`).
- `src/risk/evaluator.py`, `src/risk/position_sizing.py` (`cap_position_pct`) — unchanged.
- Dashboard routes `positions.py`, `risk_state.py`, and `strategist/context_builder.py` — they read the
  global `risk:portfolio`, which is unchanged; leave them.
- Entire Hyperliquid track (`src/domain/`, `src/venues/`, `src/risk/hl_*`, HL tests) — out of scope.
- **Lenient-on-missing is mandatory:** `tests/e2e/test_full_pipeline.py::_seed_pipeline` and the
  `MarketProcessor` happy-path unit tests trade WITHOUT seeding `market:{id}:liquidity`. A guard that
  rejected on a missing snapshot would regress them. Reject ONLY when a snapshot is present and fails
  `check_eligibility`.

## Pre-conditions / notes (verified against source 2026-06-01)
- The executable spec test is already committed on `master` (commit `4359333`); it is NOT in the working
  tree's untracked set. The two unit files (`test_executor_market_context_reader.py`,
  `test_executor_market_processor.py`) are untracked WIP already present — extend them in place.
- `check_eligibility(snapshot, order_size_usd, liquidity_config, market_overrides=None, market_id=None)`
  → `LiquidityCheckResult(allowed, reason, capped_size)`. It checks: edge case (mid/book ≤ 0) → FR-01
  min-liquidity floor → FR-02 cap → FR-05 impact. `config.liquidity` (config/schema.py `LiquidityConfig`)
  supplies `min_liquidity_usd=5000.0`, `max_position_pct_of_liquidity=0.01`, `max_impact_pct=0.005` — all
  present, so pass `self._config.liquidity` directly; `market_overrides` stays `None`.
- Sizing math in the e2e scenario: risk approves A with `max_size_pct=0.005` (hard cap); `paper_capital_usd
  =1000.0` → B's size = `0.005 × 1000 = $5.00`. B's snapshot `$2000 < $5000` floor → `check_eligibility`
  returns `allowed=False, reason="insufficient liquidity: $2000 < $5000"` → B blocked. A ($20k) passes
  (cap `$200 ≥ $5`, impact `5/(2·20000) ≈ 0.0001 < 0.005`) → A trades. The test sets
  `paper_dev_min_ticket_usd=0.0` so size is attributable solely to the inherited `max_size_pct`.
- `LiquiditySnapshot.from_dict` accepts a dict and floats the numeric fields; `market:{id}:liquidity`
  is a STRING holding `json.dumps(snapshot.to_dict())` (per risk_agent `_read_signal_and_liquidity`).
- Track boundary: `market_context_reader.py` / `market_processor.py` must NOT import `venues`/`domain`
  (asserted by `test_track_boundary_no_venues_or_domain_imports`). `json`, `contracts`,
  `redis_layer`, and `liquidity.checker` are all allowed (Polymarket-track).
- Observability: the `executor:decisions` stream event (reason `liquidity`) is the surface — do NOT add a
  new `CycleCounters` field or change the `_flush_metrics` summary line (would risk
  `tests/unit/test_cycle_summaries.py`).
- Run `make test-unit` plus the two e2e scenario files; the other executor-driving scenario
  (`test_scenario_risk_stale_verdict_n_plus_1.py`) seeds `$50k` liquidity (above floor) → no regression.
