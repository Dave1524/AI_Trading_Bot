# Brief: Champion/challenger shadow evaluation of learner weights (Story 243)
**Spec:** Notion Sprint 4 / Story 243  **Track:** Polymarket learner/evaluation  **Date:** 2026-06-10

> Make learning falsifiable before it affects capital. Challenger weights run in shadow against the same opportunities as the active champion and can be promoted only through the provenance path from Story 242.

## Acceptance criteria

Verbatim from the story, refined against current architecture:
- Challenger weights run in shadow on live paper data without affecting champion decisions.
- Champion vs challenger is compared on out-of-sample trades with a significance test, not raw PnL alone.
- Promotion is gated: challenger replaces champion only when it wins out-of-sample with significance; otherwise it is discarded and logged.
- Promotions/rejections are recorded with evidence: sample size, metric, regime, window, and provenance reference.

## Key implementation changes

- Define roles:
  - Champion: currently active weights consumed through `learner:weights:current` / `learner:weights:current:{regime}`.
  - Challenger: proposed weights generated from learner updates but evaluated in shadow before promotion.
- Store paired shadow samples:
  - opportunity id, market id, regime, setup id, timestamp
  - champion weights id/provenance id
  - challenger weights id/provenance id
  - champion decision and confidence
  - challenger decision and confidence
  - realized outcome and pnl metric when available
  - comparison result for the pair
- Keep shadow mode non-invasive:
  - Challenger evaluation must not place orders, open paper positions, update risk state, or write active weights.
  - It can reuse pure fusion/scoring logic, but must not duplicate executor side effects.
  - Promotion writes only through the Story 242 provenance/rollback path.
- Promotion rule:
  - Require a configurable minimum paired sample count.
  - Default significance method: paired binary test over pair-level win/loss agreement, rejecting when sample size is insufficient.
  - Track PnL/R metrics as evidence, but do not promote on raw PnL alone.
  - On failure, discard challenger and record rejection evidence.

## Interfaces

Prefer a small learner/evaluation module with pure comparison functions and a storage adapter. Any new Redis keys must be helper-backed and registry-backed. Candidate key shapes:

```text
learner:challenger:current
  Hash or JSON string with challenger weights + provenance id.

learner:challenger:evaluations
  Stream/list of paired shadow samples or promotion decisions.
```

If SQLite is used, add idempotent schema for shadow samples and promotion decisions. Keep evidence queryable by `challenger_id`, `update_id`, regime, and timestamp range.

Config additions, if needed, must be explicit and default safe:

```text
learning.challenger_min_samples
learning.challenger_significance_alpha
learning.challenger_enabled
```

Defaults should keep promotion conservative and paper-mode friendly.

## Test plan

- `make lint`
- `make test-unit`
- Targeted tests:
  - challenger sample is recorded for a settled paper opportunity without writing `learner:weights:current`.
  - champion active decision path remains unchanged when challenger is enabled.
  - insufficient sample count rejects promotion and records the reason.
  - statistically significant challenger outperformance promotes through the Story 242 provenance writer.
  - non-significant or worse challenger is discarded and logged.
  - storage writes are idempotent enough to avoid duplicate promotion on rerun.
- Regression:
  - existing learner weight, history, and executor fusion tests stay green.

## Out of scope

- Live trading and live cutover.
- Changing risk caps, circuit breakers, stale-data halt, or executor order placement.
- New ML model training. Challenger is alternate bounded weight evaluation, not a new model.

## Risk flags

- Do not let challenger decisions leak into active executor behavior.
- Do not promote without paired out-of-sample evidence.
- Do not treat a small lucky PnL run as significance.
- Promotion must be reversible through Story 242 provenance.

## Definition of done

- Shadow challenger can accumulate paired evidence in paper mode.
- Promotion/rejection decisions are durable and explainable.
- Active champion behavior is unchanged unless a tested promotion gate passes.
- 244 has a reliable evidence source for the live-cutover gate.
