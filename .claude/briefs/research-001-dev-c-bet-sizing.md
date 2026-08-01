# Brief: RESEARCH-001 DEV-C — continuous bet sizing g(P) (LOCKED Normal-CDF form, S4)
**Spec:** RESEARCH-001 §4 (Sizing), §8 (LOCKED params)  **Track:** HL — research-only (`src/research/`)  **Date:** 2026-07-05
**Notion:** N/A
**Isolation:** branch  **Slug:** research-001-dev-c-bet-sizing

> **Build-ahead gate note (roadmap):** DEV-C is sequenced BEHIND a positive Track-A H2 read
> (roadmap: "Do NOT start before Track-A confirms"). This brief is written ahead of that gate on
> purpose so DEV-C can start the moment Track-A confirms. Everything here is research-only
> (`src/research/`, `variant=bt_*`): nothing touches the live book, no `strategies_enabled` /
> risk-config change, and no output of this code is promoted until Track-A returns a positive H2
> read AND the §5 promotion gate passes (RESEARCH-001 §9/§10).

## Problem

The meta-label gate today is all-or-nothing: `veto_report` in `src/research/meta_label_eval.py`
takes a trade at full size iff OOS `p > DEFAULT_P_MIN` (0.55) and skips it otherwise
(`meta_label_eval.py:133`). §4/§8 lock a **continuous** sizing curve instead — the model's
probability should scale exposure, not just gate it: a p=0.90 signal deserves more size than a
p=0.56 signal. No `size = f(P)` function exists anywhere in `src/research/` or `src/backtest/`
(verified 2026-07-05; the modules' git history contains no sizing work).

**LOCKED form (§8 — do not re-derive):** `m = x · (2·Z[z] − 1)` with `z = (p − ½)/√(p(1−p))`,
`Z` = standard Normal CDF, `x` = primary side ±1 (direction is never the model's job), and the
veto floor `p_min = 0.55`: any `p ≤ 0.55` → size 0.

## Expected behaviour (acceptance criteria)

1. A **pure function** in a new research-only module maps a probability `p ∈ [0, 1]` (the shape
   `MetaLabeler.predict_proba` returns) to a size multiplier magnitude in `[0, 1]` per the LOCKED
   form. Deterministic, no I/O, no state.
2. **Veto floor:** `p ≤ 0.55` → exactly `0.0`. Above the floor the multiplier is the Normal-CDF
   curve value (the floor truncates; it does not rescale the curve).
3. **Monotonic:** non-decreasing in `p` over `[0, 1]`; `p = 0.5` → 0 on the underlying curve;
   `p → 1` → magnitude → 1 (the `z → +∞` boundary returns 1.0, no overflow/error; `p = 0` likewise
   safe → 0).
4. **Symmetry of the underlying curve:** magnitude at `0.5 + d` equals magnitude at `0.5 − d`
   (pre-floor) — the locked z-transform is symmetric; the floor is what makes the deployed shape
   one-sided.
5. **Sized H2 evaluation:** the eval layer gains a sized counterpart of `veto_report` so H2 can be
   read under continuous sizing: **expectancy per unit of exposure** = `Σ(mᵢ·net_rᵢ) / Σ(mᵢ)` over
   evaluable rows. Binary veto is the `m ∈ {0, 1}` special case of the same metric, so the two are
   directly comparable in one report (baseline / binary-veto / sized, plus lifts). Rows with
   `p = None` (unevaluable under CPCV) are excluded, same as today.
6. **Stdlib only:** Normal CDF via `statistics.NormalDist` (existing precedent:
   `src/research/deflated_sharpe.py`). No scipy, no new entry in `requirements-research.txt`.
7. **Isolation preserved:** module lives in `src/research/`, imports no `contracts`, is imported by
   no live code — `tests/unit/test_hl_research_isolation.py` stays green untouched.

## Test scenarios

- Floor: `p ∈ {0.0, 0.30, 0.55}` → `0.0` exactly.
- Monotonicity: over an increasing grid of `p` (e.g. 0.56 → 0.99), multipliers are non-decreasing.
- Curve symmetry pre-floor: magnitude(0.5+d) == magnitude(0.5−d) for several `d`.
- Boundaries: `p=0.5` → 0 on the curve; `p=1.0` → 1.0; `p=0.0` → 0.0; no exception at either pole.
- Sized-vs-binary lift: a synthetic separable set (reuse the OOS-separation pattern from
  `tests/unit/test_hl_research_meta_label_eval.py`) where `p` is graded and correlates with
  `net_r` → sized expectancy-per-unit-exposure **> binary-veto expectancy > baseline** — i.e.
  continuous sizing lifts net-of-fee expectancy above the binary veto (the DEV-C claim).
- Determinism: identical inputs → identical report (matches the existing CPCV determinism tests).
- Test file named `test_hl_research_*` so `make test-hl` collects it.

## SOLID mapping

| Principle | How satisfied | Key file |
|---|---|---|
| S — SRP | sizing curve = one pure module; sized report = eval-layer concern | new sizing module / `meta_label_eval.py` |
| O — OCP | the sized report takes the sizing fn as an input — a future g(P) variant plugs in without editing the report | eval layer |
| L/I/D | pure functions over floats/`LabeledRow`; no SDKs, no Protocols needed at this scale | — |

## Files to modify
- `src/research/meta_label_eval.py` — sized report alongside `veto_report` (shared row/proba filtering).
- `src/research/evaluate_meta_label.py` — CLI prints the sized comparison in the H2 summary (thin wrapper stays thin).

## Files to create
- `src/research/bet_sizing.py` — the LOCKED g(P) pure function (one concept per file).
- `tests/unit/test_hl_research_bet_sizing.py` — scenarios above (curve + floor).
- (sized-report tests may live in `tests/unit/test_hl_research_meta_label_eval.py` next to the veto tests.)

## New interfaces
- `bet_size(p: float, *, p_min: float = 0.55) -> float` (magnitude in [0,1]; caller applies side `x`) — exact name/shape implementer's call, but the LOCKED constants stay named and single-sourced (reuse `DEFAULT_P_MIN`, don't duplicate 0.55).

## Verification
- verify: `make test-hl`
- extra-gates: `make lint`
- harness: **N/A as a code brief** — this ships evaluation machinery, not a strategy. The
  net-of-fee edge verdict it produces is read on the Track-A dataset via
  `python -m research.evaluate_meta_label` when Track-A lands; no live enablement follows from this
  brief under any result (see gate note).
- retries: 0 — stop on first red.

## Do not touch
- `src/agents/`, `src/executor/`, `src/risk/`, `scripts/run_hl.py`, `strategies_enabled`, any live
  sizing path (`src/risk/hl_sizing.py`). No `contracts` import. No new deps in `requirements.txt`
  OR `requirements-research.txt`. Do not alter `DEFAULT_P_MIN` or any LOCKED §8 constant.

## Pre-conditions / notes
- `MetaLabeler.predict_proba(X) -> list[float]` (`src/research/meta_labeler.py:49`) and
  `cpcv_oos_proba(...) -> list[float | None]` (`meta_label_eval.py:42`) are the probability
  sources; `LabeledRow.net_r` (`label_row.py:32`) is already net of the 12 bps
  (`DEFAULT_ROUND_TRIP_BPS`, `labeling.py:34`) — no cost plumbing needed here.
- The binary veto stays: `veto_report` remains the H2-spike reference read; sized is additive.
- S4's live half ("size = base_risk × g(P)" applied to real orders) is explicitly OUT of scope —
  that is post-promotion DEV work behind the §5 gate.
