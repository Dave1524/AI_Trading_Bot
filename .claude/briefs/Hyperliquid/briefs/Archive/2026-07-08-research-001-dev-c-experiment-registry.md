# Brief: RESEARCH-001 DEV-C — experiment registry (append-only trials ledger, §7)
**Spec:** RESEARCH-001 §7 (Experiment registry — DSR honesty)  **Track:** HL — research-only (`src/research/`)  **Date:** 2026-07-05
**Notion:** N/A
**Isolation:** branch  **Slug:** research-001-dev-c-experiment-registry

> **Build-ahead gate note (roadmap):** DEV-C is sequenced BEHIND a positive Track-A H2 read
> (roadmap: "Do NOT start before Track-A confirms"). This brief is written ahead of that gate on
> purpose. Research-only: `src/research/` + artifacts under `data/research/`; nothing is promoted
> to the live book until Track-A returns a positive H2 read AND the §5 gate passes.

## Problem

DSR is only honest with a real trial count. Today every deflation input is caller-supplied with no
real supplier: `deflated_sharpe_ratio(sr, n, skew, kurt, trial_sharpes)` and
`expected_max_sharpe(sharpe_variance, n_trials)` (`src/research/deflated_sharpe.py:88,103`) take
`trial_sharpes`/`n_trials` as arguments nothing in the repo produces, and
`sample_sufficiency.min_sufficient_trades` defaults `trial_sharpe_variance=0.0` (no deflation) —
its own docstring says deflation happens "at §5, where CPCV actually runs against the §7
experiment registry" (`sample_sufficiency.py:22–27`). That registry does not exist: no module, no
ledger file, `data/research/` isn't even on disk yet (verified 2026-07-05; git history shows zero
registry commits). Until it exists, `N` is a guess and no §5 DSR verdict is honest — §7: "No
config is counted toward a verdict unless it is logged here."

## Expected behaviour (acceptance criteria)

1. **Append-only JSONL ledger under `data/research/`** (e.g. `data/research/experiments.jsonl`).
   Format decision pinned here: JSONL via stdlib `json`, matching the established research
   persistence pattern (`label_writer.py`/`label_reader.py`); §7 offers "SQLite or JSONL" and
   nothing in `src/research/` uses SQLite/pandas today — don't introduce either.
2. **One row per experiment config**, fields per §7: `config_hash`, full parameter snapshot,
   in-sample Sharpe, OOS Sharpe per CPCV fold (list), trade count, timestamp (ISO-8601 UTC),
   git SHA. Rows are never mutated or deleted (append-only).
3. **Config identity:** `config_hash` = hash of the canonical serialization of the full parameter
   snapshot (key-order independent — same params in different dict order → same hash). No such
   convention exists yet in `src/research/`; this brief introduces it.
4. **Idempotent append by config hash:** appending a row whose `config_hash` already exists in the
   ledger is a no-op (no duplicate line, existing row returned/kept). A changed parameter → new
   hash → new row.
5. **Git SHA capture** must never crash the run: resolve the current SHA if available, degrade to
   an explicit `"unknown"` (plus a dirty-tree flag if resolvable) otherwise. Mechanism is the
   implementer's call.
6. **Reader supplies the DSR inputs:** from a ledger the reader yields `n_trials` = count of
   distinct config hashes and `trial_sharpes` = one OOS Sharpe per config (its mean-over-folds).
   `trial_sharpes` feeds `deflated_sharpe_ratio` directly; its derived cross-trial variance is
   what `expected_max_sharpe(sharpe_variance, n_trials)` and
   `min_sufficient_trades(trial_sharpe_variance=…)` consume. Feeding K logged configs through
   produces `n_trials = K` and a correct cross-trial variance.
7. **Per-fold OOS Sharpe glue** (does not exist yet, and a §7 row needs it): a small pure helper
   that slices a per-trade net-R sequence by a `CPCVFold.test_indices` (`src/research/cpcv.py:40`)
   and computes that fold's Sharpe via `deflated_sharpe.sharpe_ratio` — the value the ledger stores
   per fold.
8. **Ledger survives reopen:** write → new reader instance → identical rows. Canonical
   `data/hl_trading.db` is never touched or referenced by the module; tests write under `tmp_path`
   only.
9. **Isolation preserved:** `src/research/` only, no `contracts` import, not imported by live code;
   `tests/unit/test_hl_research_isolation.py` green untouched. Stdlib-only (no new deps).

## Test scenarios

- Append K distinct configs → reopen → K rows, all fields round-trip intact.
- Re-append an already-logged config (same params, shuffled key order) → still K rows (idempotent;
  hash is canonical-order-independent).
- Reader → `n_trials = K`, `trial_sharpes` has K entries; wiring them into
  `expected_max_sharpe(variance, K)` yields > 0 for a synthetic set with variance > 0 and K ≥ 2
  (deflation activates with real registry inputs — the point of §7).
- Fold-Sharpe helper: hand-built net-R series + a synthetic fold → the expected Sharpe for the
  test-index slice; degenerate slices (n < 2, zero variance) behave like
  `deflated_sharpe.sharpe_ratio` (None), not a crash.
- Git SHA: monkeypatched/unavailable resolution → row written with `"unknown"`, no exception.
- No reference to `data/hl_trading.db` anywhere in the module; all test I/O under `tmp_path`.
- Test file named `test_hl_research_*` so `make test-hl` collects it.

## SOLID mapping

| Principle | How satisfied | Key file |
|---|---|---|
| S — SRP | ledger persistence ≠ Sharpe math: registry module owns rows/hashing/idempotence; fold-Sharpe helper is a separate pure fn; DSR math stays in `deflated_sharpe.py` | new registry module |
| O — OCP | DSR consumers read `n_trials`/`trial_sharpes` from the reader API, not the file format — format can evolve behind it | reader fn |
| D — DIP | stdlib `json` + paths only; no SDKs | — |

## Files to modify
- None (wiring the ledger into `evaluate_meta_label`/the §5 gate report is the DSR-in-reports
  brief's job — keep this one a clean leaf). No `.gitignore` change either: `data/` at
  `.gitignore:61` already ignores `data/research/` (verified via `git check-ignore`), so ledger
  artifacts stay untracked with zero edits — just confirm that stays true.

## Files to create
- `src/research/experiment_registry.py` — row schema, canonical config hash, append-only writer + reader (`n_trials`/`trial_sharpes` accessors).
- `src/research/fold_sharpe.py` (or a narrow fn beside the registry — implementer's call, one concept per file) — per-fold OOS Sharpe from `CPCVFold.test_indices` + a net-R sequence.
- `tests/unit/test_hl_research_experiment_registry.py` — scenarios above.

## New interfaces
- Registry row dataclass (`to_dict`/round-trip like `LabeledRow`), `append(...) -> row`,
  `read(path) -> rows`, `n_trials(rows) -> int`, `trial_sharpes(rows) -> list[float]`,
  `fold_sharpe(net_r, fold) -> float | None`. Names/shapes implementer's call; the contract is the
  §7 field list + the DSR-input shapes above.

## Verification
- verify: `make test-hl`
- extra-gates: `make lint`
- harness: N/A — infrastructure, not a strategy. Code-only brief.
- retries: 0 — stop on first red.

## Do not touch
- `data/hl_trading.db` and everything live (`src/agents/`, `src/executor/`, `scripts/run_hl.py`).
  No `contracts` import. No SQLite/pandas/new deps. Do not modify `deflated_sharpe.py` or
  `sample_sufficiency.py` semantics — this brief SUPPLIES their inputs, it doesn't change their math.

## Pre-conditions / notes
- Downstream consumer: the DEV-C DSR-in-reports brief (`research-001-dev-c-dsr-in-reports.md`)
  reads `n_trials`/`trial_sharpes` from this ledger for the §5 gate — build this one first.
- `sample_sufficiency.min_sufficient_trades` already accepts `n_trials=` and
  `trial_sharpe_variance=` overrides (`sample_sufficiency.py:143`) — once the ledger has real
  history, callers pass registry values instead of the CPCV-path-count placeholder (12,870); that
  call-site wiring lands with the gate-report brief.
- Population discipline is procedural, not enforced by code: every future CPCV eval run must log
  its config here or its trials silently don't count toward `N` — note this in the module docstring.
