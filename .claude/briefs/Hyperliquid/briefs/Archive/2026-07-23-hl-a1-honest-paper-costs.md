# Brief: A1 — Charge honest costs in paper fills (12 bps RT + modeled slippage)
**Spec:** N/A (Notion story 251, feature "Net-Edge Reset" Phase A)  **Date:** 2026-07-23
**Track:** HL  → gate = `make test-hl` then `make test`
**Slug:** hl-a1-honest-paper-costs
**Isolation:** branch

## Goal (1–3 sentences)
Make the paper executor charge the same honest cost the backtest harness already charges — `2.5 bps fee + 3.5 bps slippage per leg = ~12 bps round trip` — so live-paper and harness stop disagreeing by design. Today paper charges the fee (2.5/leg, correct) but **zero slippage** because it fills against a synthetic infinite-depth book pinned at `mid` (`_synthetic_l2_from_features`), making the book look ~2.4× cheaper than reality. **Out of scope:** A2 (journal net columns / backfill), A3 (allocator net tilt), A4 (dashboard/EOD). This story only makes the *fill-level* costs honest and provably consistent with the harness.

## Context — the cost model as it stands (verified 2026-07-23)
- **Fee owner (canonical):** `TAKER_FEE_BPS_PER_LEG = 2.5` in `src/exits/target_planner.py:72`. It is the `setdefault` for `taker_fee_entry_bps`/`taker_fee_exit_bps` in `hl_runtime_defaults.py:114-115`. **Duplicated literals** that must collapse to this owner: `_paper_fee_usd` hardcodes `2.5` fallback (`hl_executor_agent.py:1619`); backtester `_DEFAULT_TAKER_FEE_BPS = 2.5` (`pipeline_backtester.py:74`).
- **Slippage — the actual defect:** three different per-leg values float in the tree:
  - `0.0` — what paper fills actually charge. `_synthetic_l2_from_features` (`hl_executor_agent.py:174-182`) builds `{"asks":[[mid,1e9]],"bids":[[mid,1e9]]}`, so PaperSim's IOC sweep fills entirely at `mid` → `slippage_bps = 0` on every entry; trigger exits fire at `trigger_px` → `slippage_bps = 0` too.
  - `3.5` — the **honest** per-leg slippage the harness charges: `_HONEST_SLIPPAGE_BPS_PER_LEG = 3.5` (`backtest/config_adapter.py:42`); archive preset comment `pipeline_backtester.py:76` "2.5 fee + 3.5 slip per leg = 12 bps round trip".
  - `5.0` — a **conservative pre-trade EV-screen buffer**, a *different concept*: `_DEFAULT_SLIPPAGE_BPS_LEG = 5.0` (`target_planner.py:66`), `entry_slippage_bps: 5.0`/`exit_slippage_bps: 5.0` in `defaults.yaml:310-311`. Consumed only by `target_planner.py:356-357` for the net-expectancy screen — **leave this alone** (it screens whether to trade; it is not the realized fill cost).
- **`hl_fills` schema already has the columns** (`fee_usd`, `slippage_bps`, `gross_pnl_usd`, `net_pnl_usd`, `funding_usd`, `accounting_source`) — no migration needed. `slippage_bps` is currently written but always `0.0`.
- **Harness fill accounting** (`pipeline_backtester.py:208-210, 477-479, 668-670`) reads config keys `taker_fee_bps` + `slippage_bps` (per leg) and subtracts `fee + slippage` on entry and on every close. This is the parity target.

## Design decision (why explicit slippage, not a spread-widened book)
Model paper slippage as an **explicit per-leg bps cost**, sourced from ONE owner, applied wherever the fee is applied (entry + every exit tranche + stop + runner close) and recorded to `slippage_bps` on the fill row. Rationale:
- **Parity is exact.** The harness charges a flat per-leg `slippage_bps`; mirroring that mechanism guarantees the parity test compares like-for-like and both resolve to 12 bps RT. Widening the synthetic book's spread would only inject slippage on the entry IOC sweep, never on trigger-fired exits, and would be an *approximate*, path-dependent number that can't cleanly equal the harness constant.
- **"Ideally derived from the live L2 book"** (story Scope) is honored without double-counting: the model is `slip_bps = half_spread_bps(features) + fixed_impact_bps` when a live `spread_bps` is present in the feature snapshot, and **falls back to the shared honest default (3.5/leg) when it is not**. The parity test pins the *no-spread default* to the harness constant, so parity holds and live spread only ever makes paper *more* honest (never cheaper than the gate basis).
- Do NOT also charge the book-sweep slippage — that would double count. The synthetic book stays (fill feasibility/size) but the recorded/charged slippage comes from the explicit model.

## Single-owner plan (collapse the duplication — CLAUDE.md "one concept, every site")
Add to `src/exits/target_planner.py` next to `TAKER_FEE_BPS_PER_LEG`:
- `HONEST_SLIPPAGE_BPS_PER_LEG = 3.5` (promote from `config_adapter._HONEST_SLIPPAGE_BPS_PER_LEG`).
- Optional `FIXED_IMPACT_BPS_PER_LEG` (default 0.0 for now; the 3.5 default already includes impact — keep the knob but do not invent a second number).
Then make every site import these instead of redeclaring:
- `config_adapter.py:42` → `from exits.target_planner import HONEST_SLIPPAGE_BPS_PER_LEG` (re-export or alias; keep `_HONEST_SLIPPAGE_BPS_PER_LEG` name pointing at it if other modules import it — grep first).
- `pipeline_backtester.py:74` `_DEFAULT_TAKER_FEE_BPS` → `TAKER_FEE_BPS_PER_LEG`; `_DEFAULT_SLIPPAGE_BPS` stays `0.0` (Track-B OHLC back-compat) — the archive/honest preset supplies 3.5 via config, unchanged.
- `_paper_fee_usd` (`hl_executor_agent.py:1619`) → fallback = `TAKER_FEE_BPS_PER_LEG`, never a literal `2.5`.

## Acceptance criteria (verbatim from story 251)
- [ ] Paper fills debit fees at the config rate; no hardcoded fee constants remain anywhere (grep proves one owner).
- [ ] Every paper fill records a slippage value; fills at exactly mark price with zero slippage no longer occur.
- [ ] Parametrized unit test covers the fee calc across all leg types (entry, TP1/TP2, stop, runner close).
- [ ] Harness and paper engine provably read the same cost config (a parity test compares them).
- [ ] `make test-hl` green, clean working tree.

## Verification checklist (for human + /review)
- [ ] **AC1 fee one-owner** → `test_hl_paper_costs.py::test_no_stray_fee_literals` (grep-style assert over `src/` that the only `2.5` fee origin is `TAKER_FEE_BPS_PER_LEG`) + `_paper_fee_usd` reads the constant.
- [ ] **AC2 non-zero slippage** → `test_hl_paper_costs.py::test_every_leg_records_slippage` (entry + each exit leg has `slippage_bps > 0`); regression: `_synthetic_l2` fill no longer yields 0.
- [ ] **AC3 fee across legs** → `test_hl_paper_costs.py::test_fee_per_leg[entry|tp1|tp2|stop|runner]` (`it.each`-style parametrize).
- [ ] **AC4 parity** → `test_hl_paper_costs.py::test_paper_harness_cost_parity` — paper modeled RT cost (fee+slip, no-spread default) == harness RT cost (`taker_fee_bps`+`slippage_bps` archive preset) == 12.0 bps.
- [ ] **AC5** → `make test-hl` green, then `make test` (cross-track), clean tree.
- [ ] Track boundary: all edits are HL/shared (`exits/`, `agents/hl_*`, `backtest/`, `config/`) — no `contracts` import into HL; no `venues.hyperliquid` into Polymarket. OK.

## Files to modify
- `src/exits/target_planner.py` — add `HONEST_SLIPPAGE_BPS_PER_LEG` (and optional `FIXED_IMPACT_BPS_PER_LEG`) next to `TAKER_FEE_BPS_PER_LEG`.
- `src/agents/hl_executor_agent.py` — `_paper_fee_usd` fallback → constant; add `_paper_slippage_bps(features)` + `_paper_slippage_usd(size, px, features)`; apply slippage debit on entry (`_write_trade_log`) and every exit leg (`_paper_close_accounting`, `_fill_tranche` net) ; record non-zero `slippage_bps` on entry + exit fill rows.
- `src/backtest/config_adapter.py` — import the promoted slippage constant instead of `_HONEST_SLIPPAGE_BPS_PER_LEG = 3.5` literal (keep alias if other modules import the private name — grep).
- `src/backtest/pipeline_backtester.py` — `_DEFAULT_TAKER_FEE_BPS` → `TAKER_FEE_BPS_PER_LEG` import (value identical; DRY only).
- `config/defaults.yaml` — leave `taker_fee_*`/`entry_slippage_bps` (screen) as-is; if a distinct fill-slippage key is added, document it in the cost-model comment block (~309).

## Files to create
- `tests/unit/test_hl_paper_costs.py` — AC1–AC4 tests (parametrized fee-per-leg, non-zero slippage per leg, fee one-owner grep, paper↔harness parity).

## Files to delete
- None.

## New interfaces
- `exits/target_planner.py`: `HONEST_SLIPPAGE_BPS_PER_LEG: float = 3.5` (+ optional `FIXED_IMPACT_BPS_PER_LEG: float = 0.0`).
- `HLExecutorAgent._paper_slippage_bps(features: dict) -> float` — half-spread(from `spread_bps`) + fixed impact, else `HONEST_SLIPPAGE_BPS_PER_LEG`.
- `HLExecutorAgent._paper_slippage_usd(size: float, px: float, features: dict) -> float`.

## Test plan
1. **Fee per leg (parametrized):** entry / tp1 / tp2 / stop / runner-close each debit `size*px*TAKER_FEE_BPS_PER_LEG/1e4`.
2. **Slippage present:** open+close a paper trade through the executor with a mid-only feature snapshot (no `spread_bps`) → entry and every exit leg record `slippage_bps == HONEST_SLIPPAGE_BPS_PER_LEG` (>0). With a `spread_bps` in features → slippage = half-spread + impact (>= default only when spread wide; document floor vs default).
3. **One owner:** assert no fee literal `2.5` remains as an independent origin (grep `src/` excluding the single constant + config yaml + `[VERIFY]` comment).
4. **Parity:** resolve paper's modeled RT cost and the harness archive-preset RT cost from config and assert both == 12.0 bps.
5. Regressions: existing `test_hl_paper_sim.py`, `test_backtest_slippage.py`, `test_cost_model*.py`, `test_hl_executor_*` stay green (slippage now non-zero — update any test that asserted 0 slippage as the *expected* honest value, not by weakening).

## Do not touch
- `target_planner.py` net-expectancy **screen** slippage (`entry_slippage_bps`/`exit_slippage_bps` = 5.0) — different concept (pre-trade EV buffer), out of scope.
- Backtester Track-B OHLC `_DEFAULT_SLIPPAGE_BPS = 0.0` back-compat default.
- `src/research/` label/gate LOCKED cost (`DEFAULT_ROUND_TRIP_BPS = 12.0`, `COST_BPS = 12.0`) — leave locked; parity test compares against the *backtester/config* cost, not the research gate constant.
- Any A2/A3/A4 surface (journal columns, allocator, dashboard, EOD).

## Pre-conditions / notes
- Live HL VPS is **paper mode** — this changes *measured* net going forward (the point); no live-capital framing.
- Clean tree before trusting the gate; `make test-hl` collects the backtest/exit suites (Snag #62 fixed). Also run `make test` for cross-track (config/exits are shared with Polymarket).
- Exit-leg slippage on a TP limit could arguably be 0 (maker) — for A1 keep it uniform per-leg (matches harness) and note the maker nuance as a B-phase follow-up rather than special-casing now.
