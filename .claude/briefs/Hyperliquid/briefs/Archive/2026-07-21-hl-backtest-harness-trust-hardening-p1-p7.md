# Brief: HL backtest-harness trust hardening — P1 through P7
**Spec:** RESEARCH-001 §5 / §7  **Track:** HL  **Date:** 2026-07-17
**Notion:** N/A
**Isolation:** worktree  **Slug:** hl-pr-25-backtest-harness-trust-hardening

## Decision and prerequisite

The promotion gate remains **blocked** until this brief is green and all candidate
strategies have been re-run.  Do not reinterpret historical `bt_*` results: they
were written before a trustworthy, immutable net-of-cost run identity existed.

This brief starts only after the P0 change on
`codex/hl-pr-24-net-r-promotion-trust` is committed and present in the base.  P0
adds `hl_trade_journal.net_realized_R`, `run_id`, a generated run ID per replay, and
requires `research.evaluate_promotion_gate --run-id`.  Do not reimplement or weaken
that contract.  Its `run_id` becomes the primary key for every result in this brief.

Use a worktree because P0 is active in another worktree and the main checkout must
remain runnable.  Make the changes in dependency order below, with a separate
commit after each completed slice; do not start a later slice while its predecessor
is red.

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
  `backtest_runs` DDL/migration/init path, and repository access.  Ensure tables are
  created before any indexes; do not repeat the P0 migration-order failure.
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

```python
@dataclass(frozen=True)
class BacktestSourceProvenance:
    source: str
    parameters: dict[str, object]

class BacktestDataSource(Protocol):
    def events(self) -> Iterator[DomainEvent]: ...
    def provenance(self) -> BacktestSourceProvenance: ...

class BacktestRunRepository(Protocol):
    def start(self, manifest: BacktestRunManifest) -> None: ...
    def complete(self, run_id: str, *, trade_count: int, event_digest: str,
                 assumption_flags: dict[str, int]) -> None: ...
    def fail(self, run_id: str, error_summary: str) -> None: ...
    def load_completed(self, run_id: str) -> BacktestRunManifest: ...

def load_completed_run_metrics(db: DatabaseManager, run_id: str) -> BacktestRunMetrics: ...
```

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
