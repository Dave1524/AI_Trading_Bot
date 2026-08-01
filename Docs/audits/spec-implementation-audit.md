# Specification → Implementation Audit (evidence-based)

**Date:** 2026-08-01 · **Baseline:** `master` @ `3e9177d` (working tree clean at time of measurement)
**Method:** repository-only. Every classification below is backed by a file/line, a command output, or a
runtime measurement taken during this audit. No production code was modified.

> **Note on the path.** The request named `docs/audits/`. This repo's documentation directory is `Docs/`
> and macOS's filesystem is case-insensitive, so `docs/audits/` and `Docs/audits/` are the same directory.
> The file lives at `Docs/audits/spec-implementation-audit.md`.

---

## 0. Scope, method and honesty about coverage

**Sources inspected:** `Docs/Architecture_Specs/SPEC-000…009`, `Docs/Strategy_Specs/STRAT-001…005`,
`Docs/Research_Specs/RESEARCH-001*`, `Docs/Vision/North-Star-*`, `Docs/ADRs/ADR-001…008`,
`Docs/DOC-004-Development_Plan.md` (113 dated entries), `Docs/DOC-009-Lessons_Learned.md`,
`Docs/DOC-010-Snag_List.md`, `.claude/briefs/` (72 briefs), `src/` (410 Python modules), `tests/`,
`.github/workflows/ci.yml`, `Makefile`, `pyproject.toml`, `.gitignore`, git branch/PR state, and the
Notion roadmap + Net-Edge Reset feature.

**What this audit is:** a reconstruction of closure evidence for the *load-bearing* requirements — the
ones that gate money, gate the keystone edge question, or gate a promotion decision. It samples the
Polymarket spec set (PARKED) rather than re-litigating it.

**What this audit is not:** a line-by-line trace of all ~300 spec statements. Where I could not establish
evidence I say "not established", not "missing".

**Spec Kit status.** The `specify` CLI **v0.15.1 is installed globally** (`~/.local/bin/specify`,
`specify check` → ready), but **this repository is not initialized with it**: there is no `.specify/`,
no `specs/<feature>/{spec,plan,tasks}.md`, and no `/speckit.*` commands in `.claude/commands/`.
`/speckit.analyze` and `/speckit.converge` both operate on that scaffolding, so **neither could be run
against this repo**. The audit below was therefore performed against the artefacts the repo actually
has. Adopting Spec Kit is a *remediation* (§9), not a precondition that was skipped.

---

## 1. Executive conclusion

**Specification drift and untracked deferred work both exist. The drift is real but narrow; the
untracked-work problem is broad and systemic.**

Three things are true at once, and they need to be held apart:

1. **This repo's deferral *documentation* is unusually good — better than most professional teams.**
   `DOC-010` snag entries carry root cause, file:line, mutation-verification results and an explicit
   "deferred with reason" clause. Nine known bugs are registered as `strict=True` `xfail` tests that
   encode the *intended* behaviour and will XPASS the moment they are fixed. The RESEARCH-001 isolation
   rule is enforced by a real test. There is nothing lazy here.

2. **What is missing is not documentation, it is *closure enforcement*.** Every one of those excellent
   records is advisory. Nothing in CI, in the merge path, or in any script asks "does this requirement
   have implementation and verification evidence?" The gap the user identified — "development completed"
   being treated as the same event as "specification fulfilled" — is precisely correct, and it shows up
   in five independent, measurable places (§3, §4).

3. **One finding is not debt — it is a live correctness defect on the keystone question**, and it is the
   reason this audit is worth the read (finding **F-01**). It is exactly the failure the repo's own rules
   name as "the #1 production risk", and it survived *because* the control that was supposed to catch it
   checks the wrong thing.

**Greatest operational risk, ranked:**

| Rank | Area | Why |
|---|---|---|
| 1 | **Live stop floor is 10 bps; the backtest's is 36 bps** (F-01) | Train-serve skew on the exact quantity the fee-floor keystone turns on. Live sizes ~3.6× larger per trade than every backtest that informed the decision to keep trading. Measured, not inferred. |
| 2 | **The e2e suite is red on master and no gate runs it** (F-02) | 6 failures, 9 registered known-bugs, 13 scenario files. CI runs `make test`, which does not collect `tests/e2e/`. `make test-slow` does not either (the scenario files carry no `slow` marker). |
| 3 | **32 commits of implemented work stranded on 14 unmerged branches, 0 open PRs** (F-03) | Including 7 commits of Phase C (Notion stories 257/258/259) that exist **only on un-pushed local branches**. Notion says "built". `origin` has never seen them. |
| 4 | **SPEC-009's own hard precondition was never closed** (F-04) | §S14.1 says 5 `[VERIFY]` items "must be resolved before implementation begins". The epic shipped complete. 0 of 5 have a recorded resolution; V4's `[VERIFY]` marker is still inline in live risk code that blocks trades. |
| 5 | **The snag-list ID namespace is not unique** (F-05) | 13 IDs are used twice with different content. "Snag #39" means two different things in the same file, and `CLAUDE.md` cites the one that is not in the Open table. |

---

## 2. Traceability matrix

Audit IDs are assigned here (`AUD-nn`) because the repo has no stable requirement-ID scheme outside
SPEC-009's `S*` sections. Status vocabulary is the one requested.

| ID | Requirement (summary) | Spec source | Status | Implementation evidence | Test evidence | Tracked as | Gap / risk |
|---|---|---|---|---|---|---|---|
| AUD-01 | Protective stop must floor at `min_stop_cost_mult × round-trip cost` so no stop is tighter than the fee it must pay | SPEC-009 S3; DOC-004 [2026-06-14] §1075-1077 | **Contradicted by the implementation** | `src/risk/hl_default_risk_config.py:42` sets `3.0` — but `HLRiskAgent._stop_config_for_signal` builds the stop dict from `config.hyperliquid.stop_engine_config()` (`src/config/schema.py:358`), i.e. YAML `hyperliquid.exits.stop_engine`, which **does not declare the key**. `src/exits/stop_engine.py:49` `_DEFAULT_MIN_STOP_COST_MULT = 0.0` → fails **open**. Measured live floor **10 bps** vs research **36 bps** on a 50 000 entry. | `test_hl_stop_engine.py:232-250` proves the *engine* honours the knob when present. Nothing asserts the **live call site supplies it**. | Nothing. No snag, no issue, no brief. | **CRITICAL.** Every live trade is sized off a stop 3.6× tighter than the harness assumed. Net-R comparisons between live and backtest are not comparing the same system. |
| AUD-02 | Research config must not diverge from live except through a named, reasoned overlay (parity contract) | RESEARCH-001 §9; `config_adapter.py` docstring | **Implemented but insufficiently tested** | `src/backtest/config_adapter.py` overlay registry; `min_stop_cost_mult` and `edge_vs_cost_round_trip_bps` both marked `SAME_AS_LIVE` (`:236`, `:259`) | `tests/unit/test_backtest_config_parity.py:454` — **passes**. It compares research against `build_hl_runtime_defaults()`, the config *builder*. | RESEARCH-001 §12 names train-serve skew "the #1 production risk" | The contract verifies *declared* parity, never *delivered* parity. It cannot see a call site that hands the pure function a narrower dict — which is exactly how AUD-01 happened. |
| AUD-03 | Partial fills must be recorded at the actually-filled size, not the requested size | SPEC-004; scenario test | **Deferred and properly tracked** (registered, not fixed) | Gap is real: `market_processor.py:547-550` discards `OrderResult.size`; `PlaceResult` carries no `filled_size` | `tests/e2e/test_scenario_partial_fill_size_recorded_as_intended.py:238` — `strict=True` xfail with full file:line reasoning | The xfail itself | Registration is exemplary. **But no gate runs this file** (F-02), so the XPASS that would announce the fix will never fire. A $12 fill on a $30 order books as $30 — 2.5× exposure overstatement. |
| AUD-04 | HL exit engine may not be implemented until V1–V5 `[VERIFY]` items are resolved | SPEC-009 §S14.1 (verbatim: "must be resolved before implementation begins") | **Deferred but not tracked** | Epic shipped complete (8 stories, Snag #36 closed). V4 shipped **with the marker still inline**: `src/risk/hl_perps_guard.py:39` `# [VERIFY] per-asset HL maintenance-margin tier`. V5 (`place_trigger_order`) — grep returns **zero** hits in `src/`. | None for V1/V2/V4 | Nothing. `grep` for V1–V5/S14 across DOC-004, DOC-009, DOC-010 → **0 hits** | V4 governs a **blocking** liquidation-distance guard on live trades, sitting on an unverified constant. V3 was incidentally answered on 2026-07-31 by story 256 and never linked back to S14.1. |
| AUD-05 | Live adapter for order execution | SPEC-004; ADR-003 | **Deferred and properly tracked** | `src/execution/router.py:18` `raise NotImplementedError("Live adapter not implemented")` | n/a | ADR-003 (paper mode mandatory before live) | Correct and honest. The refusal is loud, not silent. **No action.** |
| AUD-06 | Multiple partial closes must each be recorded; live TP must resize on partial close | Snag #44; HL-Terminal-P3 | **Partially implemented** | `hl_executor_agent.py::partial_close` re-places the STOP but not the TP trigger; `_write_partial_exit_fact` is last-wins | Not established | **Snag #44** (Open) | Correct for paper. Wrong for a real exchange. Snag says "fix before live mode" — but nothing enforces that ordering. |
| AUD-07 | Position-anomaly window must survive restart and measure filled (not approved) sizes | Snag #42; Story 222 | **Partially implemented** | In-memory deque in `src/risk/hl_position_anomaly.py`; measures risk-**approved** sizes | Not established | **Snag #42** (Open, MEDIUM) | Gate is a no-op after every restart until the window refills. Absolute position cap is the only guard meanwhile. |
| AUD-08 | Experiment registry must be appended for every trial so DSR's `N` is honest | RESEARCH-001 §7 | **Implemented but insufficiently tested** | `scripts/run_backtest.py` never calls `experiment_registry.append`; only two manual seeder scripts do | `test_hl_research_experiment_registry.py` tests the registry, not the discipline | **Snag #61** (Open, LOW severity / HIGH consequence) | Understated `N` under-deflates Sharpe **in the promotion-easier direction**. `N` currently 16. |
| AUD-09 | Kelly-cap sizing must pass an A/B before being enabled | SPEC-009 S4.3; brief `hl-kelly-sizing-estimator` | **Ambiguous — requires a decision** | Feature ships correct and flag-off. Its own verification path is unrunnable: backtester never constructs `_sizing_config()`, and journal rows are never `variant="live"` | Feature is tested; the *gate* cannot execute | **Snag #64** (Open) | The knob cannot be safely flipped, and the snag is the only thing that knows. |
| AUD-10 | Research code must never be imported by live code | RESEARCH-001 §9 (HARD) | **Implemented and verified** | `src/research/` isolated; `requirements-research.txt` separate | `tests/unit/test_hl_research_isolation.py` | RESEARCH-001 §9 | **Working control.** This is the model the other HARD rules should follow. |
| AUD-11 | Funding must accrue identically live and in the harness | Snag #68; story 256 | **Implemented and verified** | One owner `src/features/funding.py`; two named constants | Parity test feeds both engines one schedule; mutation-verified (4 red) | Snag #68 (Resolved) | **Exemplary closure.** Includes an explicit "deferred with reason" clause for row-anchored accrual. |
| AUD-12 | Time stop must be one owner, in bars of the strategy's clock | Snag #67; story 255 | **Implemented and verified** | `src/exits/time_stop.py`; legacy keys REFUSE at config load | `test_hl_time_stop_site_coherence.py` pins all 5 sites; both one-legged mutants verified red | Snag #67 (Resolved) | **Exemplary closure.** Per-strategy override explicitly deferred *into the story that will first need it*. |
| AUD-13 | V-Reversal must implement all 5 DoopieCash APA confirmations | North-Star M1; Snag #46 | **Partially implemented** | 3 of 5 confirmations; #2 (clean void) and #5 (HTF confluence) blocked on missing structural features | `tests/unit/test_v_reversal.py` covers what exists | **Snag #46** (Open, MEDIUM) | Documented in the module docstring, not silently dropped. **Good practice** — the dilution is visible at the call site. |
| AUD-14 | RESEARCH-001 Phase 1 (dollar/imbalance bars, H1) | RESEARCH-001 §10 | **Missing** | `grep -rl "dollar_bar\|imbalance_bar" src/` → **0 files** | none | Notion (roadmap), not a repo artefact | Phase gate "info-bar model beats time-bar model under CPCV" has never been evaluated. |
| AUD-15 | RESEARCH-001 Phase 3 (GARCH ensemble + MC ruin + VPIN gate) | RESEARCH-001 §10 | **Partially implemented** | MC ruin exists (`promotion_gate.py`); GARCH/VPIN appear only in a `meta_features.py` **comment** (`:7`) | `test_monte_carlo_gate` | Notion | §5 gate is declared "fully evaluable" only after Phase 3. Two thirds of Phase 3 is unbuilt. |
| AUD-16 | North Star M4–M6 | Vision §; Notion epic | **Deferred and properly tracked** | Not started | n/a | Vision doc line 135 + Notion `needs-quant` | **Correct deferral with a recorded reason and a named blocker.** Model example. |
| AUD-17 | Contract test between FastAPI routes and frontend Zod schemas | Snag #35 | **Missing** | No `tests/contract/` directory | none | Snag #35 — **but filed in the Resolved table with resolution text reading "Open… Deferred"** | An open item is invisible to anyone reading the Open table. |
| AUD-18 | Health freshness must use Redis write-time, not `exchange_ts` | Snag #30 | **Ambiguous — requires a decision** | Not established (snag says "verify… update if needed"; no verification recorded in 4½ months) | none | Snags **#30 and #30** — the same item filed twice, both in the Resolved table, both saying "Deferred" | False staleness alarms after reconnect. Never actually investigated. |
| AUD-19 | `StreamWriter` trade deduplication | Snag #31 | **Deferred but not tracked** (as open) | `hl:dedupe:{stream}:{symbol}` exists in the key registry; StreamWriter path not established | none | Snags **#31 and #31**, both in Resolved, both "Deferred" | Low impact, but the record actively misleads. |
| AUD-20 | PaperSim 5-consecutive-reject root cause | Snag #38 | **Deferred but not tracked** | Root cause explicitly "not fully attributed" | none | Snag #38 — in the **Resolved** table, resolution text "Open" | A circuit-breaker trip whose cause was never found is still unexplained on the live paper book. |

---

## 3. Untracked deferred work

Items with no valid issue, snag, brief or backlog reference.

| # | Item | Evidence | Why it is untracked |
|---|---|---|---|
| U-01 | **The live/research stop-floor divergence (AUD-01)** | Runtime measurement: 10 bps vs 36 bps | Discovered by this audit. Not in DOC-010, not in Notion, not in any brief. |
| U-02 | **7 commits of Phase C work on 4 un-pushed local branches** | `net-edge-phase-c` +7, `net-edge-c1/c2/c3` +1 each; `git branch -r \| grep net-edge-c` → none | Notion 2026-07-31 EOD says "built on branch `net-edge-phase-c`". `origin` has never seen it. No PR. Single-disk data-loss exposure. |
| U-03 | **14 unmerged remote branches / 32 commits / 0 open PRs** | `git branch -r --no-merged master`; oldest `origin/claude/outstanding-issues-review-YqvKD` 2026-05-28 | Eight are `hl-ai-r1/r2-*` strategy experiments from 2026-06-19. Nothing records whether they were rejected, superseded, or forgotten. |
| U-04 | **SPEC-009 V1, V2, V4, V5 `[VERIFY]` items** | `grep` for V1–V5/S14 across DOC-004/009/010 → 0 hits | The spec declared them blocking. No artefact carries their state. |
| U-05 | **31 unresolved `§10 Open Questions` rows** across 14 specs | Counted per file; status column reads `Open` | The §10 tables exist but nothing links them to issues, tests or a decision date. Most are Polymarket-parked — but **parked is not a recorded state**, and none say so. |
| U-06 | **A diagnosed fix + its test were created and destroyed during this audit** | At 11:0x a working-tree change to `hl_risk_agent.py` (`_COST_FLOOR_KEYS`) plus `tests/unit/test_hl_stop_floor_live_research_parity.py` existed; minutes later `git status` was clean and the test file was gone | A concurrent session on the same working directory discarded it. No commit, no stash, no branch, no note. This is the audited failure mode occurring *during the audit*. See `project_multi_session_worktree_collision`. |
| U-07 | **`make typecheck` is not in CI** | `.github/workflows/ci.yml` runs `make lint` + `make test` only | Snag #39 (Resolved) closed the gate by wiring it into `/finish`, a *local, agent-invoked* step. A human merging by hand, or a cloud agent, bypasses it. |

---

## 4. False-completion findings

Requirements that read as complete but are not supported by evidence.

**F-01 · The 2026-06-14 cost-floor fix never reached the live path.**
`DOC-004:1077` states: *"the `min_atr_pct` ~10 bps floor sat below the ~12 bps round-trip cost, so
`min_stop_distance` now floors at `max(min_atr_pct, 3 × round_trip_bps)` = 36 bps… set to 3.0 only in
the live risk dicts."* The value **is** 3.0 in `DEFAULT_HL_RISK_CONFIG`. It never reaches the stop
engine, because `HLRiskAgent._stop_config_for_signal` sources its dict from YAML `exits.stop_engine`,
which does not declare the key, and the engine's default is `0.0` (disabled). Measured on clean master:

```
keys handed to the stop engine:
  ['atr_key','k_atr_range','k_atr_trend','k_atr_volatile',
   'min_atr_pct','structure_anchor','structure_buffer_pct','structure_level']
  'min_stop_cost_mult'          present? False
  'edge_vs_cost_round_trip_bps' present? False
live floor     : 50.0  = 10.0 bps
research floor : 180.0 = 36.0 bps
```

The DOC-004 entry, the snag list, the parity catalogue and the config default all say the fix shipped.
The running system says otherwise. **The status quo is that every net-edge number compared between live
and harness since 2026-06-14 is comparing two differently-sized systems.**

**F-02 · "`make test-all` — full suite (CI)" is false; CI has never run the e2e suite.**
`CLAUDE.md` §Testing says `make test-all` is the CI target. `.github/workflows/ci.yml` runs `make test`
= `pytest tests/unit/ tests/integration/`. `tests/e2e/` is collected by **no** gate:

- not `make test` (path excluded)
- not `make test-hl` (`tests/unit/` only)
- not `make test-slow` (`-m "slow"`; only 5 of 23 e2e files carry the marker, and **0 of the 13
  `test_scenario_*` files** do)

Measured now: `pytest tests/e2e/ -q` → **6 failed, 33 passed, 7 skipped, 9 xfailed**. Five failures are
`assert 401 == 200` in `test_dashboard.py` (auth was added; the tests were not updated). One is
`test_executor_writes_trade_log_paper_mode` failing on `ev_below_buffer`. All six are invisible to every
gate the project believes in. This is the same class as Snag #62 (`-k "test_hl"` deselecting 1695 tests)
and Snag #66 (worktree glob pollution) — **third occurrence of "the green we trusted was scoped
narrower than we thought."**

**F-03 · Work marked "built" in the tracker has no path to production.**
Notion's 2026-07-31 EOD records Phase C stories 257/258/259 as built. Those 7 commits sit on local
branches never pushed to `origin`, with no PR. The repo's own `CLAUDE.md` warns about exactly this
("PR #53… every surface said shipped while `origin/master` did not have the code") — the warning is
correct and was not enough.

**F-04 · SPEC-009 shipped through its own blocking gate.**
§S14.1: *"These must be resolved before implementation begins (Story 01 research phase)."* Eight stories
merged; the epic is recorded COMPLETE. Zero of the five items have a recorded resolution. V4's
`[VERIFY]` comment is still in the shipped code, on a constant that gates a **blocking** live-trade
guard (`hl_perps_guard.py:39`).

**F-05 · The snag-list ID namespace collides, so citations are ambiguous.**
IDs 28–40 each appear **twice** in `DOC-010`, with unrelated content. `CLAUDE.md` cites "Snag #39" to
mean the `tsc` typecheck gate — which is `#39` in the *Resolved* table; `#39` in the *Open* table is the
unified-agents architecture item. Additionally:

- **5 open items are filed in the Resolved table** (#30 ×2, #31 ×2, #35, #38, and one `—` operator row),
  their resolution column literally reading "Open" or "Deferred".
- **1 resolved item sits in the Open table** (#51 — "FIX SHIPPED… DEPLOYED to VPS").

A reader of the Open table sees 13 items. The true open count in that file is **17**.

---

## 5. Missing test coverage

| Required behaviour | Coverage state | Evidence |
|---|---|---|
| Live risk agent delivers the **complete** stop config to the stop engine | **None** | `test_hl_stop_engine.py` tests the engine given a config; `test_backtest_config_parity.py` tests two builders against each other. Neither tests the call site. This is the hole F-01 came through. |
| The 9 registered known-bugs (partial fill, orphan re-entry, stale odds PnL, risk stale verdict N+1, pipeline crash TTL, LLM fallback dilution, executor halt on missing `risk:portfolio`) | **Written, never executed by any gate** | `pytest tests/e2e/` is in no Makefile target that CI or the verification contract invokes |
| Dashboard API routes under auth | **Red** | 5 × `assert 401 == 200` in `tests/e2e/test_dashboard.py` |
| Executor writes `trade:log` in paper mode | **Red** | `tests/e2e/test_full_pipeline.py:73` — `ev_below_buffer` rejects both cycles |
| SPEC-009 V1/V2 (Turtle-N vs Wilder ATR; Chandelier parameterisation) | **None** | k-values are used; nothing pins them to the cited sources |
| Snag #42 anomaly window across restart | **None** | Restart behaviour is the failure mode; nothing exercises it |
| Frontend↔backend response-shape contract | **None** | Snag #35 / AUD-17; drift has already reached production twice |
| `make typecheck` on merge | **Not gated in CI** | U-07 |

---

## 6. Specification changes and contradictions

| # | Contradiction | Which side is right |
|---|---|---|
| C-1 | `CLAUDE.md` §Testing: "`make test-all` — full suite (CI)" vs `ci.yml` running `make test` | **The CI file.** `CLAUDE.md` is wrong. |
| C-2 | `DOC-004:1077` claims a 36 bps live floor; the running system floors at 10 bps | **The system.** DOC-004 records an intent that was never realised. |
| C-3 | SPEC-009 §S13 nominal `min_completeness_fields = 7` vs shipped `5` | **The code, and it is documented** (DOC-004 [2026-06-09], Snag #36): the HL context builder fills at most 5 of 9, so 7 would block every real signal. This is a *good* accepted deviation — recorded with its reason. The spec text was never updated to match. |
| C-4 | ~~PF ≥ 1.5 vs 1.3~~ — **checked and clean.** RESEARCH-001 §5:115 and §8:177 both say **1.5**, and §8 records the change explicitly ("raised from 1.3, 2026-06-26"). `CLAUDE.md` agrees. | **No drift.** Listed only because the older 1.3 still circulates outside the repo; the repo itself is unambiguous and dated. This is what a good spec amendment looks like. |
| C-5 | SPEC-009 §S14.1 "must be resolved before implementation begins" vs the epic shipping complete | The requirement was **silently waived**. Either the precondition was wrong or the ship was premature — no record says which. |
| C-6 | `.claude/briefs/` is the requirement artefact (72 briefs, acceptance criteria, exit bars) and is **gitignored** (`.gitignore:69`) | Deliberate ("session tooling"), but it means **no requirement in this project is reviewable in a PR or diffable against the code**. 0 of 72 briefs carry a Status field. |

---

## 7. Proposed backlog

Issue-ready drafts. Nothing was created externally.

### B-1 · Live stop path drops the cost floor — 10 bps live vs 36 bps research `P0`
- **Requirement:** AUD-01 (SPEC-009 S3; DOC-004 [2026-06-14])
- **Current:** `HLRiskAgent._stop_config_for_signal` builds the stop dict from YAML `exits.stop_engine` only. `min_stop_cost_mult` / `edge_vs_cost_round_trip_bps` are absent; `stop_engine` fails open to `0.0`.
- **Expected:** the stop engine receives the same resolved floor live and in research.
- **Evidence:** runtime measurement (§4 F-01); `stop_engine.py:49`; `schema.py:358`; `config_adapter.py:236,259`.
- **Impact:** every live trade sized off a 3.6×-tighter stop than the harness assumed. Invalidates live-vs-backtest net-R comparison since 2026-06-14 — the keystone measurement.
- **Acceptance:** (1) one owner resolves the live stop config, YAML-overridable; (2) a test asserting the dict **the agent actually passes** contains every `SAME_AS_LIVE` key at live's value — parametrized over all call sites, not just this one; (3) mutation-verified: removing the injection reddens it; (4) re-state which prior net-R conclusions are affected.
- **Depends on:** nothing. **Do this first.**
- **Note:** a fix + test for this existed in the working tree during the audit and was destroyed by a concurrent session (U-06). Recover it from that session before rewriting.

### B-2 · Generalise the parity contract from builders to call sites `P0`
- **Requirement:** AUD-02 (RESEARCH-001 §9)
- **Current:** `test_backtest_config_parity.py` compares `build_hl_runtime_defaults()` against the research config. It cannot see a consumer that narrows the dict.
- **Expected:** parity is asserted on the config **delivered to each pure function**.
- **Acceptance:** enumerate the live seams (`stop_engine_config`, `sizing_config`, `target_planner_config`, …); for each, assert the delivered dict carries every `SAME_AS_LIVE` key; a new seam that drops keys fails by default.
- **Impact:** B-1 is one instance. This closes the class.
- **Depends on:** B-1.

### B-3 · Put `tests/e2e/` behind a real gate `P0`
- **Requirement:** F-02
- **Current:** no target runs it; it is red (6 failures, 9 xfail).
- **Expected:** CI runs it; a `strict=True` xfail that starts passing fails the build loudly.
- **Acceptance:** (1) add an e2e job to `ci.yml`; (2) fix or explicitly re-baseline the 6 failures (the 5 auth ones are stale tests, not product bugs — say so); (3) `CLAUDE.md` §Verification corrected to name the target CI actually runs; (4) add `make typecheck` to CI (U-07).
- **Impact:** third occurrence of scoped-green (Snags #62, #66). Fixing the *class* is the point.

### B-4 · Reconcile SPEC-009 §S14.1 `[VERIFY]` items `P1`
- **Requirement:** AUD-04 / F-04
- **Acceptance:** each of V1–V5 reaches one of: resolved (with source + the value it pins), waived (with a recorded decision), or deferred to a tracked item. V3 → point at story 256. V4's inline `[VERIFY]` either disappears or names its tracking item. V5 folds into the live-adapter epic.
- **Impact:** V4 gates a blocking live-trade guard on an unverified constant.

### B-5 · Repair the snag-list as a register `P1`
- **Requirement:** F-05
- **Acceptance:** (1) unique IDs — renumber the collided 28–40 with a `LEGACY-` prefix rather than rewriting history; (2) move the 5 mis-filed open items to Open and #51 to Resolved; (3) a `Status` column with a closed vocabulary (`open / deferred / accepted-deviation / resolved / obsolete`); (4) a lint script asserting ID uniqueness and that no Resolved row's text contains "Open" or "Deferred"; (5) fix the `CLAUDE.md` "Snag #39" citation.
- **Impact:** the register is the repo's best asset and is currently unciteable.

### B-6 · Land or kill the 14 unmerged branches and 4 un-pushed Phase C branches `P1`
- **Requirement:** U-02, U-03 / F-03
- **Acceptance:** every branch reaches merged, PR-open, or deleted-with-a-recorded-reason. Phase C pushed to `origin` **today** (data-loss exposure). A weekly check that reports branches >14 days behind `master` with no PR.

### B-7 · Give `.claude/briefs/` a reviewable home `P2`
- **Requirement:** C-6
- **Current:** gitignored; 0 of 72 carry a status.
- **Expected:** requirements are versioned, diffable, and reviewable alongside the code that claims to satisfy them.
- **Acceptance:** decide between (a) un-ignore `.claude/briefs/`, or (b) promote the durable half into `specs/` (see §9). Either way each brief gains front-matter: `id`, `status`, `implementation`, `verification`, `deferred`.

### B-8 · Resolve or park the 31 spec `§10 Open Questions` `P2`
- **Requirement:** U-05
- **Acceptance:** every row reaches `Resolved` (with the answer), `Parked — Polymarket` (with a date and the ADR that parked the track), or a tracked item. Parked must be a *recorded state*, not an absence.

### B-9 · Auto-append the experiment registry from `run_backtest.py` `P2`
- **Requirement:** AUD-08 / Snag #61
- **Acceptance:** every harness invocation logs its trial **before** reading the result; `N` becomes a measured fact. Existing 16 entries annotated as full-sample stand-ins.

### B-10 · Close Snag #42 (anomaly window) before live `P2`
- **Requirement:** AUD-07 — durable per-symbol median; measure **filled**, not approved, sizes. Test must exercise restart.

---

## 8. Closure recommendation

**Must be resolved before this milestone can credibly be called complete:**

- **B-1** — a live/research divergence on the fee floor makes the keystone question unanswerable. Everything downstream of "does any strategy clear 12 bps net?" is contingent on it.
- **B-2** — without it, B-1 recurs at the next seam.
- **B-3** — a red suite that no gate runs is not a suite.
- **B-6 (Phase C push)** — un-pushed work is one disk failure from gone. Minutes of effort.

**Acceptable as tracked deferrals** (they have reasons, and the reasons hold): B-4 V5, B-7, B-8, B-9, B-10, Snags #44/#45/#46/#52/#53/#63/#64, North Star M4–M6, RESEARCH-001 Phases 1 & 3.

**Require a human decision, not an engineering fix:**

1. **Is the 36 bps floor still the intended policy?** It was derived on a 1m book that C1 retires. On a 1d/15m book the right floor may differ. B-1 must not blindly "turn on 36 bps" — it must make live and research **agree on a chosen number**.
2. **PF ≥ 1.5 or ≥ 1.3?** (C-4) A promotion threshold with two remembered values needs one owner.
3. **Was SPEC-009's `[VERIFY]` precondition wrong, or was the ship premature?** (C-5) The answer determines whether S14.1 gets closed or the epic gets reopened.
4. **Do briefs become versioned requirements, or does something else become the requirement artefact?** (§9)

---

## 9. How to stop this recurring

### 9.1 Diagnosis, stated precisely

The problem is **not** insufficient rigour. The `DOC-010` entries in this repo are better-evidenced than
most commercial defect databases. The problem is that **every closure control here is advisory and
human-invoked, while every enforcement control is scoped narrower than believed**:

| Control | Where it lives | Why it did not catch these |
|---|---|---|
| Snag list | `DOC-010` | Advisory. Read at session start by convention. No ID uniqueness, no status vocabulary, no CI check. |
| Briefs + acceptance criteria | `.claude/briefs/` | **Gitignored.** Cannot be reviewed in a PR or diffed against code. |
| Verification contract | `CLAUDE.md` | Names a CI target CI does not run (C-1). |
| CI | `ci.yml` | `lint` + `make test`. No e2e, no typecheck, no spec-closure step. |
| Parity contract | `test_backtest_config_parity.py` | Compares builders, not delivered configs (B-2). |
| Roadmap | Notion | Tracks *planned* work. Discovered/deferred work never lands there. |

Note the pattern: **the tracker holds what was planned; the snag list holds what was discovered; neither
holds what was promised-and-not-delivered.** That third category is the debt, and it has no home.

### 9.2 How much deferred-work debt is there

Counted from evidence, not estimated:

| Category | Count | Tracked? |
|---|---|---|
| Open snags in the Open table (13 rows, of which #51 is actually resolved) | 12 | Yes (DOC-010) |
| Open items mis-filed in the Resolved table | 5 | Nominally — invisible in practice |
| Registered known-bugs as `strict` xfail | 9 | Yes — but run by no gate |
| Unresolved spec `§10 Open Questions` | 31 | Register exists; no linkage, no owner, no date |
| SPEC-009 `[VERIFY]` items with no recorded resolution | 5 | **No** |
| SPEC-009 explicit deferrals (S4.4 vol-targeting → v2; S12 Polymarket) | 2 | In-spec only |
| RESEARCH-001 phases not started / partial | 2 of 5 | Notion |
| North Star milestones not decomposed | 3 (M4–M6) | Yes, with a named blocker — **exemplary** |
| Unmerged branches / commits with no PR | 14 branches / 32 commits | **No** |
| Un-pushed local Phase C branches | 4 branches / 7 commits | Notion says "built" — misleading |
| Live-vs-research config divergences found by this audit | 1 (critical) | **No** |
| Code markers (`TODO`/`FIXME`/`HACK`) in `src/` | **0** | n/a |

**88 discrete deferred items.** Of those, **59 are genuinely tracked** (12 open snags + 9 xfail + 31
`§10` rows + 2 in-spec deferrals + 2 RESEARCH phases + 3 North Star milestones) and **29 are effectively
invisible** (5 mis-filed snags + 5 `[VERIFY]` items + 14 unmerged branches + 4 un-pushed branches + the
1 divergence this audit found). Invisible here means: in a table nobody reads as a register, in a spec
section with no consumer, in a branch with no PR, or nowhere at all.

**The zero is the most informative number in that table.** There are no `TODO`s in `src/`. A
marker-scanning hook — the obvious first instinct — would find **nothing** and report a clean repo. The
debt in this project is not in code comments. It is in the gap between what a document says shipped and
what the running system does. That is why the fix has to be *evidence-based*, not *marker-based*.

### 9.3 What to change, in priority order

**Tier 1 — deterministic, cheap, catches the actual failures (do these regardless of tooling choice):**

1. **Make CI the enforcement point, not `/finish`.** Add `tests/e2e/` and `make typecheck` to `ci.yml`.
   Local hooks are bypassable with `--no-verify`; a cloud agent or a hand-merge skips `/finish` entirely.
   Fixes F-02 and U-07.
2. **A `scripts/check-spec-closure.sh`** run in CI, doing only what a script can do *deterministically*:
   - snag IDs are unique; no Resolved row's text contains "Open"/"Deferred"; every row has a status from
     the closed vocabulary;
   - every `[VERIFY]` / `DEFERRED` / `TODO` marker in `src/` or `Docs/` carries an issue or snag reference;
   - every `strict=True` xfail names a tracked item;
   - every branch >14 days old has an open PR or a recorded reason.

   Do **not** have it ask a model "is this complete?" — that is a second unverified opinion, not a control.
3. **A PR template** (`.github/pull_request_template.md`) — there is none today. Requirement IDs
   addressed · acceptance tests added · known partial implementations · deferred items + links · spec
   changes · evidence the criteria pass. Make it a required check, not a courtesy.
4. **Generalise the parity contract to call sites (B-2).** This is the single highest-leverage *test*
   change in the repo: it converts "the #1 production risk" from a documented worry into a red build.

**Tier 2 — give requirements stable identity:**

The repo is 80% of the way there and does not know it. SPEC-009 already uses `S1…S14` section IDs.
Every SPEC/STRAT already has a `§9 Spec Mapping` and a `§7 Acceptance Criteria`. What is missing is
(a) **IDs on individual requirements**, not just sections, and (b) **evidence attached to each ID**:

```yaml
id: HL-STOP-003
statement: >
  No protective stop may sit tighter than min_stop_cost_mult × the round-trip cost,
  identically on the live and research paths.
status: implemented          # implemented | partial | deferred | waived | obsolete
implementation:
  - src/exits/stop_engine.py::min_stop_distance
  - src/agents/hl_risk_agent.py::_stop_config_for_signal
verification:
  - tests/unit/test_hl_stop_engine.py::test_cost_floor
  - tests/unit/test_hl_stop_floor_live_research_parity.py
deferred_issue: null
```

The YAML shape is irrelevant. The rule is: **`status: implemented` requires `verification:` to be
non-empty and to point at something that runs in CI.** F-01 is exactly a requirement that would have
been `implemented` with an empty `verification:` for the live path.

**Tier 3 — adopt Spec Kit, scoped:**

Spec Kit v0.15.1 is installed but this repo is not initialized. Its `/speckit.converge` (assess the
codebase against spec/plan/tasks and append the remainder as tasks) and `/speckit.taskstoissues` map
directly onto this failure mode. Two caveats before adopting it:

- **Do not retrofit `specs/` over the whole repo.** Ten SPECs, five STRATs, a RESEARCH spec, a Vision doc
  and 72 briefs already exist. Re-authoring them into Spec Kit's `spec.md`/`plan.md`/`tasks.md` would be
  weeks of work whose main product is a second source of truth.
- **Adopt it forward-only, on the next feature.** Run `specify init --here --ai claude` on a branch, then
  drive **Phase C / Net-Edge Reset** through `/speckit.specify → plan → tasks → implement → converge →
  taskstoissues`. That gives one honest side-by-side comparison against the brief workflow before
  committing to it. If `converge` earns its keep on a feature this size, expand. If it does not, keep
  Tier 1 + Tier 2, which deliver most of the value at a fraction of the cost.

**On the briefs (C-6, B-7).** The briefs are genuinely good requirement documents — C1's "State of the
world (verified — do not re-derive)" section is better practice than most specs. Gitignoring them is the
single change that costs the most: it is why no reviewer can check code against its acceptance criteria.
Either un-ignore them, or let Spec Kit's `specs/` become their versioned home. That decision is yours,
and it is the one that most determines whether this recurs.

---

## 10. What was *not* audited

- Polymarket agent internals beyond spec-level sampling (track is PARKED).
- Frontend beyond the type-check gate and the two contract-drift snags.
- Live VPS state (this audit is repository-only; `/vps` covers that surface).
- The 72 briefs individually — sampled, not enumerated, because they are ungitignored-and-unstatused,
  making per-brief closure unrecoverable from the repo. That unrecoverability is itself finding C-6.
