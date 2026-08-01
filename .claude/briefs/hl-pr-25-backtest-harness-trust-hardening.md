# Brief: HL backtest-harness trust hardening — P1 through P7
**Spec:** RESEARCH-001 §5 / §7  **Track:** HL  **Date:** 2026-07-17
**Notion:** N/A
**Isolation:** worktree  **Slug:** hl-pr-25-backtest-harness-trust-hardening

## Decision and prerequisite

The promotion gate remains **blocked** until this brief is green and all candidate
strategies have been re-run.  Do not reinterpret historical `bt_*` results: they
were written before a trustworthy, immutable net-of-cost run identity existed.

**P0 status: SATISFIED 2026-07-17.**  P0 is in master at `8e7f8a4`.  It adds
`hl_trade_journal.net_realized_R`, `run_id`, a generated run ID per replay, and
requires `research.evaluate_promotion_gate --run-id`.  Do not reimplement or weaken
that contract.  Its `run_id` becomes the primary key for every result in this brief.

> **How P0 landed (worth knowing).**  PR #53 merged P0 into the feature branch
> `hl-park-v-reversal-allocator` — which had *already* been merged to master 16h earlier
> via PR #52 — so P0 was stranded off master while every surface (closed PR, empty PR
> board) reported it shipped.  Because its base was a feature branch, CI ran **Vercel
> only**: no Python suite, no CodeRabbit.  PR #54 carried it to master with the real gate
> attached (lint + unit/integration both green).  Lesson: a PR whose base is a feature
> branch silently bypasses the master CI gate.

Delivery is **four sequenced PRs**, not one (agreed 2026-07-17):
1. **Slice 1 — P2:** `backtest_runs` table, manifest, run state machine, repository.
2. **Slice 2 — P3:** `net_pnl_usd`, the run-scoped metrics service, reader migration.
3. **Slice 3 — P5:** pure runtime-default builder + typed research overlays, parity tests.
4. **Slice 4 — P1/P7 (+P4/P6):** conservative exit policy, golden traces, registry coverage.

Use a worktree (`.worktrees/hl-pr-25-backtest-harness-trust-hardening`) so the main
checkout stays runnable.  Do not start a later slice while its predecessor is red.

## Amendments — 2026-07-17 (code wins over the original text)

An 8-agent read-only subsystem map surfaced 17 conflicts between this brief and the
actual code.  Where they disagree, **the code wins**; the claims below are corrected
in place elsewhere in this document.  Recorded here so the reasoning is not re-derived:

- **The "P0 migration-order failure" is a phantom — it never happened.**  P0
  (`d440609`) never touched `src/storage/database.py` or `src/storage/hl_fills_repo.py`,
  the files that own table/index/migration order.  No commit, DOC-009 entry, or comment
  records such a crash.  A **real, dormant** inversion does exist nearby —
  `hl_fills_repo.initialize_journal` creates indexes (`:39-40`) *before* running its
  ALTER-TABLE migrations (`:41`) — but it is **out of scope here** and tracked as its own
  task.  Slice 1 sidesteps the whole class: `backtest_runs` ships every column in its base
  `CREATE TABLE` and has **no migrations list at all**.
- **`BacktestRunRepository` is a function module, not a stateful Protocol class.**  Every
  repository in this codebase (`journal_repo`, `hl_fills_repo`, `trade_repo`,
  `pattern_repo`, `strategist_repo`) is a plain function module taking
  `db: DatabaseManager` as first positional arg.  The `New interfaces` block below
  originally implied a class holding its own connection; that would mint a one-off pattern
  and a second connection lifecycle on the same DB file.  (`RunStore` is the sole
  class-shaped exception and is deliberately outside `DatabaseManager` — see below.)
- **`provenance()` does not join the `BacktestDataSource` Protocol in slice 1.**  Adding it
  breaks 8 duck-typed test doubles plus `CleanCandleSource`.  Slice 1 lands the column
  contract via a tolerant `source_provenance(source)` helper that falls back to the type
  name; slice 2 hardens the Protocol.
- **Name the execution model honestly: `ohlc-threshold-v0`, never "conservative".**
  `bar_exit_resolver.py:49-115` never reads `bar.open`, so today's fills are **optimistic
  on gaps** (a bar gapping clean through a stop still fills at the stop price), and no test
  pins a gap case.  P1/P7's genuine conservative policy becomes `v1`, keeping old rows
  distinguishable.  P1 is therefore a real behaviour change to fill prices and reported R —
  not the naming/structure exercise the original text implied.
- **Name collision:** `src/storage/run_store.py::RunStore` already owns a `runs` table with
  `status` running/complete and `start_run`/`end_run` — for the **exit-engine validator**,
  in its own SQLite file, keyed by autoincrement int.  It is unrelated to the backtester's
  uuid4-hex `run_id`.  `backtest_runs` is a deliberately separate table living in the same
  DB as `hl_trade_journal` (reconciliation must be a single-connection count).  Cross-
  reference both in docstrings; never conflate.
- **The `trade_id` collision is already closed — do not re-solve it.**  P0 embeds
  `uuid4().hex` in every `trade_id` (`pipeline_backtester.py:280`, `:415-418`), pinned by
  `test_backtest_pipeline_e2e.py:437-448`.  Consequence for P2: `INSERT OR IGNORE` will
  essentially never drop a row, so expected==persisted always — **a passing reconcile
  proves nothing**.  Force the mismatch at the repository level instead.
- **`DomainEvent` does not exist in `data_source.py`.**  The only alias is
  `replay.py:38` (`Union[Trade, L2Book, Candle, OI]`), which *includes* `Trade`, whereas
  `data_source.py:21` is `Iterator[Candle | L2Book | OI]` and `ArchiveDataSource` filters
  `Trade` out deliberately.  Do not import the wide alias by reflex (slice 2).
- **Real bug found, owned by slice 2:** `equity_curve.iloc[-1]` — printed as `final_equity`
  by `scripts/run_backtest.py:156` — overstates true equity whenever a run ends
  mid-position.  The last point is appended in `_on_candle` (`:297-308`) *before*
  `_flush_open_position()` (`:272`), missing the exit fee/slippage `_close()` deducts
  (`:641-660`).  P3's reconciliation must recompute `capital + realized_net` **after** the
  flush; it must never trust the curve's last point.
- **Counts in the original text are stale:** the registry has **9** registered strategies,
  not the "7" in `strategy_adapter.py:12`'s comment; and there are **7** independent
  metric-derivation sites across 6 files, not 3 — including an unlisted third seeder,
  `src/research/promo_1h_registry_seed.py`.

## Acceptance criteria

1. **P1 — ladder/exit trace conformance.** The backtester has a named, documented
   OHLC execution policy and deterministic transition traces for the ladder states:
   initial protective stop; TP1 partial; TP2 partial; final full target; runner;
   ratcheted stop; runner trail; time stop; and end-of-data close.  For each trace,
   the independent expected ledger records tranche quantity, fill price, remaining
   quantity, stop level/reason, `n_exits`, net USD, gross R, and net R.  The harness
   must exactly match this oracle.  Test the equivalent live executor state changes
   with the same tick sequence where tick data is available; never claim that a
   single OHLC bar reveals an unknown intrabar order.

   The explicit conservative policy is: protective stops gapped through at the bar
   open fill at the adverse open, never the more favourable stop price; a crossed
   TP fills at its stated limit price (no price improvement); an OHLC bar containing
   both a stop and a TP resolves the stop first; and a multi-rung bar cannot bank a
   later rung after a stop is selected.  The policy applies symmetrically to LONG and
   SHORT, including a gap after one or more partial fills.

2. **P2 — completed-run provenance, not merely row uniqueness.** Add a new
   SQLite `backtest_runs` table and repository.  Each generated P0 `run_id` has one
   manifest row with `status` (`running`, `completed`, or `failed`), strategy,
   variant, source provenance, canonical config JSON + SHA-256, event-stream digest,
   code revision, execution-model version, started/finished timestamps, expected
   closed-trade count, persisted closed-trade count, and aggregate assumption flags.
   A replay creates `running` before it consumes data, marks `completed` only after
   the final forced close and journal persistence reconcile, and records `failed`
   with an error summary on any exception before re-raising.  `run_id` remains
   generated internally; the CLI must not accept a caller-selected ID.

   The promotion gate, registry seed, CLI summary, and any run-metric reader must
   refuse unknown, `running`, `failed`, incomplete, mismatched-count, missing-digest,
   or unknown-revision runs.  A rerun of the same strategy/variant/data must produce
   another immutable manifest and cannot change a prior completed run or blend its
   rows.  Legacy rows with no manifest stay auditable but are ineligible.

3. **P3 — one metrics source of truth.** Add a run-scoped metrics service that reads
   only a completed manifest and its `hl_trade_journal` rows.  Persist each backtest
   row's `net_pnl_usd` alongside P0 `net_realized_R` (nullable for live/legacy rows).
   The service owns net P&L, net-R series, total net R, trade count, win rate, profit
   factor, and equity/reconciliation values.  `scripts/run_backtest.py`, the optional
   report, `research.evaluate_promotion_gate`, and `a1_registry_seed` must call this
   service rather than independently querying/deriving `realized_R` or an in-memory
   equity curve.  Gross fields remain clearly labelled observational metrics and
   cannot feed promotion.

   For every deterministic fixture, `sum(net_pnl_usd)` equals the simulator's final
   equity less starting capital, and the run-metrics net-R series equals the series
   consumed by the promotion gate byte-for-byte in chronological order.  A mismatch
   is a data error, not a warning or fallback.

4. **P4 — complete strategy-registry harness coverage.** Add a test-only backtest
   contract catalogue keyed by `strategy.registry.list_registered()`.  CI fails if a
   registered strategy is absent, a stale catalogue entry remains, or a scenario only
   proves construction/no exception.  Each registered strategy needs a deterministic
   fixture that reaches its intended bar-sampling and entry/gate path, then closes via
   the appropriate exit-policy trace.  The catalogue must also cover all supported
   source modes (`yahoo`, `hl`, `archive`) at least once at the adapter/preset level;
   archive-only gates require L2/OI input.  A new strategy cannot silently become
   backtestable without an explicit contract case.

5. **P5 — config parity is explicit and auditable.** Extract one side-effect-free
   HL runtime-default builder from the current `run_hl.py` / HL risk configuration
   homes.  The live runner and the backtest config adapter consume that builder.
   Backtest presets may deviate only through a typed, named research-assumption
   overlay (for example OHLC has no L2, archive has recorded L2/OI); every override
   has a reason and appears in the manifest.  Cost model, stop/target/sizing,
   management-profile, and active entry-gate keys must otherwise come from the same
   values as live.  Reject an unknown override and fail a parity test when a new
   material live key lacks an explicit backtest disposition.  Do not import
   `scripts/run_hl.py` into library code and do not create another default dict.

6. **P6 — coverage is a maintained contract.** Add a coverage test that derives its
   universe from the real strategy registry and the canonical runtime-default
   builder, not a hand-maintained subset.  It must prove that every registered
   strategy has (a) a deterministic contract case, (b) a valid config disposition,
   and (c) at least one closed-trade accounting/reconciliation assertion.  Include
   `--strategy` CLI validation so an unknown or unsupported strategy fails before
   it can create a manifest.  Keep all tests offline: `tmp_path`, synthetic event
   sources, and no Yahoo/HL network call.

7. **P7 — surface OHLC/gap uncertainty and fail closed.** Replace implicit threshold
   fills in `bar_exit_resolver` with the named conservative policy from P1.  Count
   same-bar ambiguities and adverse stop gaps in the run manifest's aggregate flags;
   report them in the CLI/result.  Promotion requires the accepted execution-model
   version and fails closed if that field is absent or unrecognised.  It may report
   the flags but must not silently discard or “correct” affected trades.  No
   optimistic fill, bar-order heuristic, or zero-slip fallback is permitted.

8. **Evidence and re-baseline.** After the code gates pass, record in DOC-004 that
   pre-P0/P1–P7 backtest and promotion verdicts are superseded.  Re-run each candidate
   from fresh source data into a research DB, save its completed manifest/config hash,
   and evaluate that exact `run_id`.  A passing test suite validates the mechanism;
   it does not establish a trading edge.

## SOLID mapping

| Principle | How satisfied | Key file |
|---|---|---|
| S — SRP | Exit policy resolves fills; run repository persists state; metrics service aggregates completed runs; CLI only adapts presentation. | `bar_exit_resolver.py`, `backtest_run_repo.py`, `run_metrics.py` |
| O — OCP | New sources and strategies add provenance/contract cases without branching the runner; execution policies are selected by version. | `data_source.py`, test contract catalogue |
| L — LSP | Every `BacktestDataSource` supplies the same event iterator and provenance value; synthetic sources substitute for network sources. | `data_source.py` |
| I — ISP | Provenance, run persistence, and metrics interfaces stay small and consumer-specific. | `run_manifest.py`, `backtest_run_repo.py` |
| D — DIP | Research/gate/CLI code depends on run repository/metrics interfaces, not raw SQLite queries or live scripts. | `run_metrics.py`, `evaluate_promotion_gate.py` |

## Files to modify

- `src/backtest/pipeline_backtester.py` — P0 run ID lifecycle; event digest;
  start/complete/fail manifest calls; journal net USD; reconciliation; execution-policy
  counters.  Do not allow an exception to leave a promotable partial run.
- `src/backtest/bar_exit_resolver.py` — named conservative OHLC policy, including
  LONG/SHORT gap and ladder behaviour; return resolution metadata needed for flags.
- `src/backtest/data_source.py`, `src/backtest/yahoo_source.py`,
  `src/backtest/hl_source.py`, `src/backtest/archive_source.py` — source provenance
  contract.  Preserve strict timestamp ordering and keep sources network-agnostic in
  unit tests.
- `src/backtest/reports.py` and `scripts/run_backtest.py` — display only completed
  run metrics, manifest identity/config hash/execution-policy flags, and clear error
  status; validate strategy before starting a run.
- `src/backtest/journal_bridge.py`, `src/exits/trade_journal.py`,
  `src/storage/journal_repo.py`, `src/storage/schema.py`,
  `src/storage/hl_fills_repo.py` — add nullable backtest `net_pnl_usd`, the
  `backtest_runs` DDL/init path, and repository access.  **Amended:** `backtest_runs`
  ships every column in its base `CREATE TABLE` with **no migrations list**, so the
  index-ordering class is designed out rather than remembered.  (The "P0 migration-order
  failure" this line originally cited never happened — see Amendments.  The real, dormant
  inversion in `hl_fills_repo.initialize_journal` `:39-41` is tracked as a separate task
  and is **out of scope**.)
- `src/research/evaluate_promotion_gate.py` and `src/research/a1_registry_seed.py` —
  use the completed-run metrics reader and reject invalid manifests/legacy rows.
- `src/risk/hl_default_risk_config.py` and `scripts/run_hl.py` — move runtime
  defaults to one pure library builder consumed by both live and research adapters.
- `src/backtest/strategy_adapter.py` (only if needed for early strategy validation)
  and existing backtest unit tests — use the canonical registry; do not hard-code a
  subset of strategy IDs.
- `Docs/DOC-004-Development_Plan.md`, `Docs/DOC-009-Lessons_Learned.md`, and
  `/Users/davehamelink/.claude/projects/-Users-davehamelink-dev-AI-Trading-Bot/memory/interfaces.md`
  — record the new contracts and invalidate old promotion verdicts.

## Files to create

- `src/backtest/run_manifest.py` — immutable provenance dataclasses, canonical JSON
  serialization/hash helpers, execution-model version, and validation errors.
- `src/storage/backtest_run_repo.py` — start/fail/complete/load completed-manifest
  persistence; no statistics or CLI formatting.
- `src/backtest/run_metrics.py` — the sole completed-run metric/reconciliation reader.
- `src/backtest/config_adapter.py` — canonical runtime defaults plus the typed,
  named research-assumption overlays (or place this beside the extracted runtime
  builder if that is clearer; keep one public import path).
- `tests/unit/test_backtest_exit_trace_conformance.py` — golden P1/P7 traces,
  independent expected ledger, live tick-state comparison where meaningful.
- `tests/unit/test_backtest_run_manifest.py` — P2 status/retry/failure/reconciliation
  and legacy fail-closed tests.
- `tests/unit/test_backtest_run_metrics.py` — P3 metric identity and dollar/R
  reconciliation tests.
- `tests/unit/test_backtest_config_parity.py` — P5 material-key and explicit-overlay
  tests.
- `tests/unit/test_backtest_registry_contracts.py` plus
  `tests/unit/backtest_contract_cases.py` — P4/P6 registry-derived deterministic
  cases.  The case file is test data, not production strategy metadata.

## New interfaces

**Amended 2026-07-17** — the original block (a stateful `BacktestRunRepository` Protocol,
a `provenance()` Protocol method, and a bare `DomainEvent`) contradicted the codebase; see
Amendments.  The corrected shape:

```python
# src/backtest/run_manifest.py — pure, no DB import
@dataclass(frozen=True)
class BacktestSourceProvenance:
    source: str
    parameters: dict[str, object]

EXECUTION_MODEL_VERSION = "ohlc-threshold-v0"   # honest: today's fills are OPTIMISTIC on gaps.
                                                # P1/P7's conservative policy becomes "v1".

def canonical_json(obj: object) -> str: ...          # sort_keys, tight separators, date/Enum coercion
def config_hash(cfg: dict) -> str: ...               # sha256 hex of canonical_json
def code_revision() -> str: ...                      # env -> git rev-parse --short (+ "-dirty") -> "unknown"
def source_provenance(source: object) -> BacktestSourceProvenance: ...
                                                     # tolerant: falls back to type(source).__name__
                                                     # so the 8 duck-typed doubles keep working (slice 2 hardens)

# src/storage/backtest_run_repo.py — FUNCTION MODULE, db first (matches journal_repo.py:53)
def initialize_backtest_runs(db: DatabaseManager) -> None: ...
def start(db: DatabaseManager, manifest: BacktestRunManifest) -> None: ...   # plain INSERT; duplicate run_id MUST raise
def complete(db: DatabaseManager, run_id: str, *, expected_trade_count: int,
             persisted_trade_count: int, event_digest: str, event_count: int,
             assumption_flags: dict[str, int]) -> None: ...
             # raises on count mismatch and LEAVES the row 'running' — reconciliation lives
             # here so no caller can skip it
def fail(db: DatabaseManager, run_id: str, error_summary: str) -> None: ...
def load(db: DatabaseManager, run_id: str) -> BacktestRunRecord | None: ...
def load_completed(db: DatabaseManager, run_id: str) -> BacktestRunRecord: ...
             # raises RunNotCompletedError for unknown/running/failed — the fail-closed seam

# slice 2
def load_completed_run_metrics(db: DatabaseManager, run_id: str) -> BacktestRunMetrics: ...
```

`load_completed` returns a `BacktestRunRecord` (manifest **plus** status/counts/digest/flags),
not a bare `BacktestRunManifest` — readers need the status and counts to fail closed.

`backtest_runs` is a **new table created by this brief**.  P0-provided
`hl_trade_journal.run_id`, `net_realized_R`, and this brief's nullable
`hl_trade_journal.net_pnl_usd` are the only journal columns used for promotion.
There are no new Redis keys, HTTP endpoints, or live execution imports.

## Implementation order

1. Rebase onto the landed P0 commit.  Write failing manifest/metric tests first;
   implement schema/repository migrations and prove a legacy DB upgrades cleanly.
2. Define source provenance, canonical config snapshot/hash, event digest, and the
   run state machine.  Wire `PipelineBacktester.run()` with `try/except/finally` so
   failure is durable and successful completion reconciles journal count.
3. Add `net_pnl_usd` and the run-metrics service.  Migrate the CLI, promotion gate,
   and registry seeder to it; delete duplicate promotion-series queries rather than
   retaining a fallback.
4. Extract the pure runtime-default builder and implement explicit research overlays.
   Add parity tests before changing preset behaviour.
5. Implement the conservative exit policy and its golden traces.  Test no-ladder,
   partial, runner, stop/TP ambiguity, and both directions before refactoring shared
   helpers.  Do not share production resolver logic with the expected-value oracle.
6. Add the registry-derived contract catalogue and CI coverage checks.  Expand every
   registered strategy's fixture until it proves an entry/gate/close path.
7. Update documentation, run the complete verification set, then perform fresh
   research reruns separately.  Do not treat the reruns as an implementation test.

## Test plan

- **Red/green first:** each P1–P7 defect gets a failing focused test before its
  implementation.  Record the first red command/output in the PR description.
- **P1/P7 golden traces:** LONG and SHORT; no-ladder; 40/40/20 ladder; TP1→ratchet
  stop; TP1+TP2 in one bar; runner trail; adverse stop gap; TP gap; same-bar TP/stop;
  end-of-data.  Assert exact per-tranche and whole-trade net dollar/R values, no
  price-improvement, `n_exits`, and ambiguity/gap flags.
- **P2:** two identical reruns persist separate IDs/manifests/rows; failed run is
  retained but gate/seed/metrics reject it; bad row count/digest/revision rejects;
  no P0 run ID/manifest rejects; a partial SQLite schema upgrades cleanly.
- **P3:** three independent totals reconcile: journal net USD, `SimResult` equity
  delta, and `BacktestRunMetrics`; promotion receives exactly the ordered stored
  net-R series.  Inject any mismatch and assert a hard error.
- **P4/P6:** parametrise against `registry.list_registered()` and assert exact set
  equality with the contract catalogue; every case reaches a non-empty accounting
  assertion.  A temporary extra registry entry must fail as uncovered.
- **P5:** canonical live defaults match the no-override archive-compatible adapter
  for all material keys; each intentional source limitation is named; an unseen
  material live key or unknown override fails.
- **Required commands:** `make test-unit`, `make test-hl`, `make lint`, and
  `make test-all` once before merge.  `make test-hl` alone is insufficient because
  several new `test_backtest_*` files are not selected by its `-k test_hl` filter.
  Do not call raw `pytest`; do not retry a red command automatically.

## Documentation updates

- Append the public provenance/metrics/repository interfaces to the interface
  registry with the merge date.
- Add a DOC-004 implementation log stating that old promotion verdicts are
  superseded and listing the required fresh-run evidence (run ID, config hash,
  source/event digest, execution-model version, gate output).
- Add the narrow DOC-009 lesson: correct net-cost arithmetic is insufficient unless
  the persisted, completed run and promotion reader prove the same series.
- Add a DOC-010 snag only if a residual unverifiable source limitation remains;
  do not use a snag entry to waive any acceptance criterion.

## Do not touch

- No strategy alpha, thresholds, `strategies_enabled`, allocator weights, risk limits,
  live order/executor behaviour, or Polymarket code.  This is measurement and
  simulation trust work, not a route to promote a strategy.
- No `src/research` import from live code, no `src/contracts` import into HL code,
  no research dependencies in `requirements.txt`, and no mutation of the canonical
  live DB in tests.
- No network-dependent unit tests, caller-chosen run IDs, implicit metric fallback,
  silent row replacement, or optimistic OHLC fill assumptions.

## Pre-conditions / notes

- The P0 PR is a hard dependency and must be part of the base before any test in this
  brief is written.  Its schema additions are nullable so existing live data remains
  readable; this brief preserves that compatibility.
- `hl_trade_journal.realized_R`, `mae_R`, and `mfe_R` remain gross price-space
  observability fields.  They are never relabelled as net or used for promotion.
- `backtest_runs` is research/run provenance only; it does not alter the live trade
  journal's semantics.  Use a `tmp_path` database in tests and make DB initialization
  safe for old schemas before attempting indexes.
- Source provenance is not a claim that Yahoo/HL/archive equals future execution.
  It makes the exact data/config/execution assumptions inspectable, so an honest gate
  can reject what it cannot identify.
