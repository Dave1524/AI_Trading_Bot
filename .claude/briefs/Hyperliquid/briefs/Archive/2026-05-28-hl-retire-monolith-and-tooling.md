# Brief: Retire src/agents/hl_agent.py (legacy HL monolith)
**Spec:** Audit #14 (2026-05-19) — sprint:4, severity:minor  **Date:** 2026-05-28
**GitHub:** https://github.com/jbuitenhuis/AI_Trading_Bot/issues/14
**Track:** Hyperliquid

## Acceptance criteria

Verbatim from issue #14:

- [ ] The legacy agent file is removed from the repo
- [ ] No test files reference the removed class
- [ ] Startup scripts and Docker entrypoints contain no reference to the legacy agent
- [ ] `make test-hl` passes

The user has approved **full cleanup scope**: alongside `hl_agent.py` we also delete the multi-mode tooling that exists solely to switch between monolith and decomposed (the monolith was the only "other" option). After this PR, the decomposed stack is the single, default, only HL stack.

## Files to delete

- `src/agents/hl_agent.py` — 539 LOC; the `HLTradingAgent` class plus `_KillSwitchReader` and `_PipelineTradingWsStub` shims. Modes A/B/C/D inside this file all become dead code.
- `tests/unit/test_hl_agent.py` — 501 LOC; tests the deleted class directly (AC-2/4/6/9 + RC1 + BUG-2/3 + Mode D).
- `tests/integration/test_hl_agent_loop.py` — 270 LOC; AC-8 integration over `HLTradingAgent._on_message`/event loop.
- `scripts/hl-stack` — 89 LOC; bash CLI for switching between decomposed/monolith/legacy. Only useful when monolith exists.
- `scripts/include/polyscalper_hl_stack.inc.sh` — 37 LOC; helper sourced by `start.sh` / `start_hl.sh` that resolves the stack mode and emits `--fully-decomposed` for decomposed, nothing for monolith. With monolith gone, both branches collapse to a no-op (`--fully-decomposed` is the only path → flag itself becomes implicit, see below).
- `scripts/include/` directory itself — empty after the `.inc.sh` deletion; remove with `rmdir`.

## Files to modify

- `scripts/run_hl.py` — Currently parses `--use-pipeline`, `--use-ta-agent`, `--fully-decomposed`, and `--pipeline-only`, then constructs `HLTradingAgent` in one of 4 modes (A/B/C/D). Replace with:
  - Drop `--use-pipeline`, `--use-ta-agent`, `--fully-decomposed` argparse args (and the validation that `--pipeline-only` cannot combine with them; simplify to just the new flag set).
  - Drop `from agents.hl_agent import HLTradingAgent` and the entire `agent = HLTradingAgent(...)` / `asyncio.run(agent.run())` block at the tail of `main()`.
  - The default mode is now: spawn `HLDataPipelineAgent` + `HLTAAgent` + `HLRiskAgent` + `HLExecutorAgent` as daemon threads, then block in the main thread on a `threading.Event()` that is set by `signal.SIGINT` / `SIGTERM` (or simpler: `try: while True: time.sleep(3600) except KeyboardInterrupt`). Pattern already exists in the `--pipeline-only` branch — extend it.
  - Keep `--pipeline-only`: same behaviour as today (HLDataPipelineAgent only — useful between sessions).
  - Keep `--testnet`, `--symbols`, `--config`, `--capital` — these remain meaningful for the decomposed stack.
  - The HL `DatabaseManager("data/hl_trading.db")` + `hl_fills_repo.initialize(db)` block stays, and `db` is wired into `HLExecutorAgent(db=db)` as it already is in the `--fully-decomposed` branch.
- `scripts/start.sh` — three edits:
  - Remove `source "$SCRIPT_DIR/include/polyscalper_hl_stack.inc.sh"` (line 10).
  - Strip the monolith/hl-stack help text (lines 60–62 inside the `-h|--help` branch).
  - Replace both `HL_EXTRA_FLAG="$(polyscalper_hl_stack_run_extra_args)" || exit 1` blocks (lines 282–286 and 419–423) with the direct invocation: no extra flag — `run_hl.py` with no mode flag IS the decomposed stack. Drop the `info "Hyperliquid stack mode: ..."` line (becomes meaningless).
- `scripts/start_hl.sh` — analogous to `start.sh`:
  - Remove `source "$SCRIPT_DIR/include/polyscalper_hl_stack.inc.sh"` (line 18).
  - Strip the "HL stack (decomposed vs monolith)" help block in `print_help` (lines 82–86).
  - Remove `HL_EXTRA_FLAG` / `polyscalper_hl_stack_run_extra_args` / "HL stack mode:" log line (lines 255–259).
- `tests/unit/test_hl_data_pipeline.py` — delete the `TestHLTradingAgentDualMode` class (lines 287–350: `test_mode_a_has_data_components`, `test_mode_b_skips_data_components`, `test_mode_b_on_bar_close_reads_redis_features`). Update the module docstring on line 1 to drop `, HLTradingAgent dual-mode`. The file's remaining classes (HLDataPipelineAgent tests, HLMarketListSource tests, `test_track_boundary_no_contracts_import`) are kept.
- `tests/unit/test_hl_ta_agent.py` — delete the `TestModeC` class (lines 415+, including `_make_mode_c_agent`, `test_mode_c_skips_strategies`, `test_mode_c_requires_pipeline`, `test_mode_c_consumes_signal`, `test_mode_c_skips_consumed_signals`). Update the module docstring on line 1 to drop `, Mode C monolith`. The HLTAAgent, publish_signal, HLSignalSource, and exclusive_stream_start tests are kept.
- `tests/unit/test_hl_normalize.py` — line 52 has a comment "missing piece was the subscription in hl_agent.py (RC1 fix)" inside a docstring. Reword to reference the decomposed pipeline equivalent (`HLDataPipelineAgent` → activeAssetCtx subscription) or just drop the parenthetical since the test itself stays valid.
- `CLAUDE.md` — rewrite the **Hyperliquid Stack Operator Notes** section (line 124 onward). New text reflects single-mode reality:
  - Drop the `scripts/hl-stack` and `POLYSCALPER_HL_STACK` paragraphs entirely.
  - Keep the `python scripts/run_hl.py --pipeline-only` description (still relevant — quiet-terminal pipeline-only mode).
  - Keep the `scripts/reset_hl_trading_halt.py` and `scripts/clean_hl_paper_state.py` paragraphs (unaffected).
  - Add a short note: `python scripts/run_hl.py` (no flags) now runs the decomposed stack (HLDataPipelineAgent + HLTAAgent + HLRiskAgent + HLExecutorAgent).
- `Docs/HL-Architecture.md` — line 173 says `./scripts/start_hl.sh (non-Docker) → HLTradingAgent only`. Replace with `→ runs the decomposed HL stack (HLDataPipelineAgent + HLTAAgent + HLRiskAgent + HLExecutorAgent)`. Skim the rest of the file (~lines 150–200) for any other `HLTradingAgent` mentions and reword in the same spirit.
- `Docs/Trading-Tracks-Reality-Check.md` — line 65 says `HL agent has no heartbeat … you will not see an "hl_agent" row`. The decomposed stack writes four heartbeats (`hl_data_pipeline`, `hl_ta`, `hl_risk`, `hl_executor`). Update the paragraph: each decomposed agent extends `BaseAgent` so heartbeats DO appear; mention the four agent names. (Verify by reading the current `BaseAgent` heartbeat behaviour and the `system:health:hl_*` keys.)
- `Docs/AUDIT-2026-05-19.md` — mark Audit #14 as resolved (or note "fixed in PR …" against rows 29, 127, 169, 193 that mention `hl_agent.py`). Follow whatever pattern the audit doc uses for other resolved items.

## Files NOT to touch

- `src/agents/hl_data_pipeline.py`, `src/agents/hl_ta_agent.py`, `src/agents/hl_risk_agent.py`, `src/agents/hl_executor_agent.py` — the decomposed stack. No changes needed; their public interfaces and lifecycle are exactly what `run_hl.py` already wires up under `--fully-decomposed`.
- `src/features/**`, `src/execution/**`, `src/strategy/**`, `src/monitoring/**`, `src/risk/hl_*` — all consumed by the decomposed agents directly.
- `src/venues/hyperliquid/**` — WS client, stream writer, normalizer, exchange client. Unaffected.
- `src/domain/**`, `src/redis_layer/**`, `src/config/**` — shared, untouched.
- All Polymarket code (`src/contracts/`, `src/agents/{ta,risk,executor,narrative,learner}_agent.py`, `src/playbook/`, etc.) — cross-track rules forbid Polymarket touching `venues/hyperliquid`. This PR is HL-only.
- `tests/unit/test_hl_data_pipeline.py::TestHLDataPipelineAgent` and `test_track_boundary_no_contracts_import` — keep.
- `tests/unit/test_hl_ta_agent.py::TestHLTAAgent`, `::TestPublishSignalPriceField`, `::TestHLSignalSource`, `::TestExclusiveStreamStart` — keep.
- `tests/unit/test_hl_risk_agent.py`, `tests/unit/test_hl_executor_agent.py`, `tests/integration/test_hl_unified_pipeline_e2e.py` — these are the decomposed-stack regression tests and must continue to pass unchanged. They are the *replacement* for `tests/unit/test_hl_agent.py` + `tests/integration/test_hl_agent_loop.py`.
- `Dockerfile`, `docker-compose.yml` — grep confirms no reference to `HLTradingAgent`, `hl_agent`, `run_hl.py` flags, `POLYSCALPER_HL_STACK`, or `hl-stack`. The Docker stack runs the Polymarket entry point; HL runs via `scripts/start_hl.sh` outside Docker. AC #3 is satisfied without touching Docker files.
- `Docs/ADRs/ADR-005-decompose-hl-trading-agent.md` — historical record of the migration. Leave intact.

## New interfaces

None. This PR is pure deletion + simplification. The interface registry (`memory/interfaces.md`) will be updated by `/finish` to remove the `agents/hl_agent.py` section and add a note that the file was retired.

The visible behaviour change in `run_hl.py`:

```
# Before
python scripts/run_hl.py [--testnet] [--symbols ...] [--config PATH] [--capital USD] \
    [--use-pipeline] [--use-ta-agent] [--fully-decomposed] [--pipeline-only]

# After
python scripts/run_hl.py [--testnet] [--symbols ...] [--config PATH] [--capital USD] \
    [--pipeline-only]
# No-arg form = decomposed stack (the only stack).
```

## Test plan

- **unit:** `make test-unit` — full suite must pass. Specifically the kept-and-modified files:
  - `tests/unit/test_hl_data_pipeline.py` — minus the deleted `TestHLTradingAgentDualMode` class.
  - `tests/unit/test_hl_ta_agent.py` — minus the deleted `TestModeC` class.
  - `tests/unit/test_hl_risk_agent.py`, `tests/unit/test_hl_executor_agent.py`, `tests/unit/test_hl_normalize.py` — should pass without changes (or with only the comment reword in normalize).
- **HL subset:** `make test-hl` — the AC bar. Must be green.
- **integration:** `tests/integration/test_hl_unified_pipeline_e2e.py` (`test_hl_signal_risk_executor_paper_fill_chain`) — already covers the decomposed-stack happy path end-to-end (features → publish_signal → HLRiskAgent → HLExecutorAgent → `hl:trade_log:*` with `fill_px`). Must still pass.
- **smoke (manual):** after the implementation lands —
  - `python scripts/run_hl.py --pipeline-only` writes `hl:features:BTC:latest` within ~5s (Redis must be up).
  - `python scripts/run_hl.py` (no flags) starts four daemon threads and writes heartbeats to `system:health:hl_{data_pipeline,ta,risk,executor}`; ctrl-C shuts down cleanly.
  - `./scripts/start_hl.sh` succeeds and PID file is written; `./scripts/start_hl.sh --stop` terminates cleanly.
- **lint:** `make lint` — fast syntax/import check. No dangling imports from deleted modules.
- **no new tests required** — this is a deletion PR. The decomposed-stack tests already exist and provide the regression coverage.

## Pre-conditions / notes

- **Decomposed stack is already production default.** Per `polyscalper_hl_stack.inc.sh` line 9 ("`decomposed` is the default"), HL has been running in decomposed mode since the file landed (2026-05-19, Cleanup-03 / UA Phase 5).
- **No live-trading mode for HL exists.** `HLTradingAgent.__init__` raises `NotImplementedError` for `paper_mode=False`, and `ExecutionRouter` raises the same. We do not lose live-trade capability by deleting the monolith; live trade for HL must be a future, deliberate feature against the decomposed stack.
- **`.hl/stack_mode` file is gitignored** and may exist on operators' machines pointing at "decomposed" or "monolith". After this PR it has no effect. CLAUDE.md / Hyperliquid_Startup_Manual.md should mention operators may delete it (low-priority cleanup note).
- **`scripts/include/` directory:** delete the `.inc.sh`, then remove the now-empty directory. If anything else lands in `scripts/include/` later we can re-create it.
- **`Docs/Hyperliquid/Hyperliquid_Startup_Manual.md` and `Docs/UAT/DOC-022-HL-Backend-Readiness.md`** reference `.hl/hl_agent.pid` and `logs/hl_agent.log` — these PID/log file names live in `start_hl.sh` and are not part of the legacy class. Leaving them as-is is fine for this PR; renaming `hl_agent` → `hl_stack` is a separate cosmetic refactor and out of scope.
- **`Docs/DOC-010-Snag_List.md` row 37** ("HL data-staleness halt-gate detection latency is bounded by `HEALTH_LOG_INTERVAL_SEC = 60.0` in `src/agents/hl_agent.py:48`") becomes a dangling reference after the file is deleted. The same constant must now live somewhere in the decomposed stack — confirm during implementation that the health/staleness gate is owned by one of `HLDataPipelineAgent` / `HealthChecker` and update the snag row's file-path reference accordingly (or close it as moot if the constant no longer exists).
- **`Docs/HL-24h-Data-and-Signals.md`, `Docs/PR-Unified-Agents-03-…`, `…-04-…`, `…-01-…`, `…-02-…`, `Docs/DOC-009-Lessons_Learned.md`** all mention `HLTradingAgent` in historical context — these are PR/lessons docs, do NOT rewrite them, they describe the migration that just happened.
- **CLAUDE.md "Hyperliquid Stack Operator Notes" section** must stay accurate — the `--pipeline-only` mode and `reset_hl_trading_halt.py` notes are still load-bearing.
- **Commit hygiene:** this is a single coherent change. One commit, conventional commit format: `refactor(hl): retire HLTradingAgent monolith — delete src/agents/hl_agent.py + multi-mode tooling (Audit #14)`. The implementation may stage the deletions and modifications in one go.

## Suggested order of operations (for /implement)

1. Delete the five files listed under "Files to delete" (this is the load-bearing change; everything else is cleanup of references that now don't compile).
2. Simplify `scripts/run_hl.py` — drop the monolith flag set and the `HLTradingAgent(...)` instantiation block; the decomposed-agent thread-spawn block becomes the only non-pipeline-only path.
3. Trim `scripts/start.sh` + `scripts/start_hl.sh` of `polyscalper_hl_stack_run_extra_args` and the monolith help text.
4. Remove the now-orphaned test classes in `tests/unit/test_hl_data_pipeline.py` and `tests/unit/test_hl_ta_agent.py`.
5. Reword the `tests/unit/test_hl_normalize.py:52` docstring comment.
6. Run `make lint` → `make test-hl` → fix any failures.
7. Update CLAUDE.md, `Docs/HL-Architecture.md`, `Docs/Trading-Tracks-Reality-Check.md`, `Docs/AUDIT-2026-05-19.md` (Audit #14 row → resolved).
8. Run `make test-unit` and `make test-all` to confirm no Polymarket regression.
9. Smoke-test `python scripts/run_hl.py --pipeline-only` and `python scripts/run_hl.py` against a local Redis to confirm both paths still work end-to-end.
