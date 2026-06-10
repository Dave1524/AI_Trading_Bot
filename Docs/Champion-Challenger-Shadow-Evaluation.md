# Champion/Challenger Shadow Evaluation (Story 243)

Makes learner-weight learning **falsifiable before it affects capital**. When
enabled, a qualifying weight update is not applied directly — it is staged as a
*challenger* and evaluated in shadow against the *champion* (the active weights)
on out-of-sample settled paper trades. The challenger is promoted to champion
only when it wins out-of-sample with statistical significance, and the promotion
is written through the Story 242 provenance path (so it is auditable and
reversible). Otherwise it is discarded and logged.

## Roles

- **Champion** — the active weights consumed by every reader through
  `learner:weights:current` / `learner:weights:current:{regime}`. Unchanged by
  shadow evaluation; mutated only by a passed promotion gate (or the existing
  deterministic circuit-breaker revert).
- **Challenger** — the candidate weight set produced by a learner update,
  evaluated in shadow. It never reaches the executor, never opens a position,
  and never writes active weights.

## Configuration (`learning.*`, conservative defaults)

| key | default | meaning |
|---|---|---|
| `challenger_enabled` | `false` | master switch. OFF = champion updates directly (pre-243 behavior). ON = stage + significance-gate. |
| `challenger_min_samples` | `30` | minimum paired out-of-sample samples before a promotion can pass. |
| `challenger_significance_alpha` | `0.05` | one-sided paired sign-test alpha for promotion. |

Enable in `config/defaults.yaml` or via `POLYSCALPER_*` env. With it OFF the
feature is entirely dormant.

## Redis keys (helper-backed, in `KEY_REGISTRY`)

- `learner:challenger:current` — JSON of the staged challenger (weights,
  champion weights, regime, out-of-sample boundary, provenance id, sampled
  opportunity ids). Absent = no active challenger.
- `learner:challenger:evaluations` — list of JSON entries: paired shadow samples
  and promotion/rejection decisions (capped). Durable evidence mirror.

## SQLite (queryable source of truth)

- `challenger_shadow_samples` — one row per paired out-of-sample opportunity.
  `UNIQUE(challenger_id, opportunity_id)` makes recording idempotent.
- `challenger_decisions` — the promotion/rejection ledger with sample size,
  discordant counts, p-value, alpha, PnL evidence, regime, and window.

Both are created idempotently (`CREATE TABLE IF NOT EXISTS`).

## How the gate decides

For each out-of-sample settled trade, both weight sets get a `decision` +
`confidence` (reusing the real `executor.fusion.fuse_signal`). A side's realized
score on an opportunity is the realized `pnl_pct` if it would have traded, else
`0`. The pair is `challenger_better` / `champion_better` / `tie`. Promotion
requires **all** of:

1. at least `challenger_min_samples` paired samples,
2. more `challenger_better` than `champion_better` discordant pairs,
3. that edge significant under a one-sided paired sign test (exact binomial) at
   `alpha`.

PnL/R is recorded as **evidence only** — never the promotion criterion. Outcomes:

- insufficient samples → keep gathering (promotion rejected for now, reason
  `insufficient_samples`).
- enough samples, no divergence / challenger not better / not significant →
  **discard** the challenger and log the reason.
- significant out-of-sample win → **promote** through the Story 242 provenance
  writer (`trigger=challenger_promotion`, with the evidence in the provenance
  payload), then clear the challenger.

## Conservative-by-default note (important)

`fuse_signal` consumes only the `ta`/`narrative` weights; the learner weight that
`compute_weight_update` nudges does not change a taken trade's fusion decision.
So on the realized trade log a challenger that differs only in the learner weight
produces **tie** samples — and the gate will not promote without genuine
discordant evidence. This is the intended safe behavior: a change that cannot be
shown to differ out-of-sample does not reach capital. The pure comparison engine
already supports diverging decisions; surfacing richer per-opportunity signal
snapshots (so champion/challenger decisions can diverge on the learner dimension)
is a documented follow-up and does not change this contract.

## Operator notes

- Promotions/rejections are queryable in `challenger_decisions` and mirrored to
  `learner:challenger:evaluations`.
- A promotion is reversible exactly like any other update — see
  [Learner-Weight-Rollback.md](Learner-Weight-Rollback.md) (`trigger` will be
  `challenger_promotion`).
- This is the evidence source the Story 244 live-cutover preflight requires.
