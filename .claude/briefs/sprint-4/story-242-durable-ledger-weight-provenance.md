# Brief: Durable trade ledger + learner weight provenance (Story 242)
**Spec:** Notion Sprint 4 / Story 242  **Track:** Polymarket learner/storage  **Date:** 2026-06-10

> Make every learner weight update auditable and reversible. This story changes learner provenance only; deterministic risk gates and executor safety behavior are untouched.

## Acceptance criteria

Verbatim from the story, refined against current code:
- Every `learner:weights:*` update is tagged with the data window that produced it: trade-id range, timestamps, sample count, regime, and train/holdout metrics.
- `learner:weights:history` retains enough information to roll back to any prior weight set.
- A documented rollback path restores a previous weight set without restarting from cold-start.
- Trade ledger persistence across redeploys is verified once Story 241's persistent volume is available.

## Key implementation changes

- Extend learner provenance without breaking existing dashboard readers:
  - Current SQLite table `learner_weight_history` has `ts`, `weights_json`, and `trigger`; add idempotent migrations or a companion provenance table.
  - Preserve `src/dashboard_api/routes/learner.py` compatibility for existing weight-history chart reads.
  - Add provenance payloads to Redis `learner:weights:history` entries so rollback can work even when SQLite is unavailable.
- Capture update metadata at the point `MetaLearnerAgent.run_cycle()` receives a non-`None` weight update:
  - `update_id`
  - `regime`
  - `trigger`
  - previous weights
  - new weights
  - resolved trade count used
  - first/last trade id in the update window
  - first/last timestamp in the update window
  - train sample count, holdout sample count, train win rate, holdout win rate, baseline win rate
- Add a rollback script or command:
  - Input: `update_id` or history row id.
  - Reads prior/new weight payload from SQLite first, Redis history as fallback.
  - Restores the selected weight set to the relevant `learner:weights:current:{regime}` key when regime is known.
  - Always mirrors the restored weights to `learner:weights:current`.
  - Appends a new provenance entry with trigger `rollback`.
- Keep the trade ledger source of truth intact:
  - Polymarket Redis `trade:log:*` remains the online learner source.
  - SQLite `trades` remains durable read/reporting storage.
  - Do not change risk reads or executor settlement semantics in this story.

## Interfaces

Preferred SQLite shape can be either migration columns on `learner_weight_history` or a companion table. If using columns, add idempotent migrations for:

```text
update_id TEXT
regime TEXT
previous_weights_json TEXT
window_first_trade_id TEXT
window_last_trade_id TEXT
window_first_ts REAL
window_last_ts REAL
trade_count INTEGER
train_count INTEGER
holdout_count INTEGER
train_win_rate REAL
holdout_win_rate REAL
baseline_win_rate REAL
```

Redis `learner:weights:history` entries should become JSON objects containing the same fields plus `weights_json` or `new_weights_json`. Keep parsing backward compatible with old entries that are just weight hashes.

Any new Redis helper must live in `src/redis_layer/keys.py` and `KEY_REGISTRY`; prefer reusing `learner_weights_history()` unless a separate key is clearly needed.

## Test plan

- `make lint`
- `make test-unit`
- Targeted tests:
  - learner provenance entry is written after a qualifying 50+ trade update.
  - provenance records previous/new weights, regime, trade window ids/timestamps, train/holdout metrics, and trigger.
  - old Redis history entries without provenance still parse for existing revert behavior.
  - SQLite migrations are idempotent on an existing `learner_weight_history` table.
  - dashboard learner weight history endpoint still returns the existing shape.
  - rollback by `update_id` restores the selected weights to `learner:weights:current:{regime}` and mirrors to `learner:weights:current`.
- Story 241 verification, once cloud host exists:
  - run a paper-mode update, redeploy/restart, and confirm SQLite trade rows plus learner provenance rows persist.

## Out of scope

- Champion/challenger evaluation, promotion logic, live mode, and risk-gate changes.
- Managed Postgres migration.
- Per-regime learner math changes; this story records provenance for updates, not new learning math.

## Risk flags

- Do not replace the existing `learner:weights:current` mirror contract. Executor, strategist, and dashboard readers depend on it.
- Do not make rollback depend on restarting the process.
- Do not let a provenance write failure block deterministic trading or settlement. Learner is async; provenance failures should be logged and surfaced, not routed into risk bypasses.

## Definition of done

- Every new weight update has a durable, queryable provenance record.
- Rollback is documented and test-covered.
- Existing learner history readers keep working.
- Persistent-volume verification is explicitly marked pending until Story 241 is deployed if cloud infrastructure is not yet available.
