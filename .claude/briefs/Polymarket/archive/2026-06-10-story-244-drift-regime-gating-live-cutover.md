# Brief: Drift/regime gating + controlled live cutover (Story 244)
**Spec:** Notion Sprint 4 / Story 244  **Track:** Shared safety  **Date:** 2026-06-10

> Gate learner adaptation on regime/drift safety signals, then define a reversible minimum-size live cutover. Learning can pause or revert; deterministic risk and kill-switch paths stay outside the learning loop.

## Acceptance criteria

Verbatim from the story, refined against current code:
- Learner adaptation pauses or reverts when regime shift or input drift breaches threshold.
- Live mode trades at minimum position size behind all existing deterministic guardrails.
- A documented, reversible cutover procedure covers paper -> live and live -> paper.
- No live cutover until Story 243 shows out-of-sample challenger improvement.

## Key implementation changes

- Add learner gating before weight mutation:
  - Read the existing Polymarket `system:regime:current` for Polymarket learner gating.
  - For HL safety context, use the existing `hl:regime:current:{symbol}` path via `regime_current(symbol)`.
  - If a drift/regime gate is tripped, do not apply a new learner update.
  - If configured as revert, restore previous weights through the Story 242 rollback/provenance path.
- Keep deterministic safety outside learning:
  - Risk caps, daily loss cap, drawdown circuit breaker, liquidity/slippage guards, `system:data_stale`, `hl:kill_switch`, and `hl:circuit_breaker:state` are never learnable.
  - Live mode must start at minimum size and must pass current risk checks on the first live cycle.
- Add cutover procedure documentation:
  - Preflight: Story 241 cloud health, Story 242 provenance, Story 243 promotion evidence, current heartbeats, Redis fresh, SQLite writable, no active stale/halt/kill state.
  - Paper -> live: set live config through documented env/config path, restart only the required service(s), run risk preflight, verify no stale paper approval carries into live.
  - Live -> paper kill path: set kill switch / stop services / revert config / confirm no new live orders / preserve logs.
- Add operator visibility:
  - Surface gate state and last gate reason in Redis and/or dashboard API through helper-backed keys if new keys are needed.
  - Log every pause/revert/cutover decision with timestamp and evidence.

## Interfaces

Any new key must be added through `src/redis_layer/keys.py` and `KEY_REGISTRY`. Candidate key if needed:

```text
learner:gate:state
  Hash or JSON string: status, reason, regime, drift_score, ts, action.
```

Live cutover config must be explicit and reviewable. Do not rely on ad hoc runtime mutation. Any env toggle must be documented with its safe default, and `executor.paper_mode` must remain `true` until the cutover checklist is satisfied.

## Test plan

- `make lint`
- `make test-unit`
- `make test-hl`
- Targeted tests:
  - learner update is skipped when drift/regime gate says pause.
  - learner rollback path is invoked when gate action is revert.
  - gate state is written with reason and timestamp.
  - live cutover preflight refuses when Story 243 evidence is absent.
  - first live risk cycle re-evaluates existing trade history and does not reuse a stale paper approval.
  - `system:data_stale=1`, `hl:kill_switch=1`, or tripped circuit breaker blocks live cutover.
- Operational dry-run:
  - run the cutover checklist in paper mode and confirm it reports blocked/not-live until all evidence exists.

## Out of scope

- Turning on live capital before 243 promotion evidence exists.
- Relaxing risk parameters, daily loss cap, drawdown breaker, kill switch, or stale-data halt.
- Multi-region failover or managed database migration.

## Risk flags

- The dangerous failure is carrying paper-mode approval into live. The first live cycle must force fresh risk evaluation.
- Learning may decide signal weighting only. It must never decide whether risk caps apply.
- A regime classifier miss or malformed payload should fail safe: pause learning or keep current weights, never promote.

## Definition of done

- Learner adaptation is gated by regime/drift state.
- Cutover and rollback are documented and test-covered.
- Live mode cannot be enabled without Story 243 evidence and clean safety preflight.
- Minimum-size live behavior remains behind all deterministic guardrails.
