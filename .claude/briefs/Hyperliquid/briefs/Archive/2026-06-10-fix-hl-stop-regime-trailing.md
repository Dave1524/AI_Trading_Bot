# Fix HL stop/regime bug cluster — regime mislabel, sub-noise stops, dead trailing

Three independent bugs on the Hyperliquid exit/stop path, found in the 2026-06-10
`/monitor` pass and root-caused against live Redis + source. All paper-mode; none is
live-bleeding except Bug 3 (currently a stop on every trend gets the wrong multiplier)
and Bug 1 (open winners give back profit). Fix together — same subsystem, one test pass.

HL track only: `domain/` types, no `contracts` imports. Side enum is `Side.LONG` /
`Side.SHORT`. Run `make test-hl` + `make test-unit` green; this is TDD — write the red
test first for each.

The three are independent and can land in any order; they're numbered below by blast
radius (regime widest first). Do all three in one pass — shared test run.

---

## Bug 1 — Regime classifier mislabels every trend as RANGE

### Problem
Live: BTC at **ADX 75** and ETH at **ADX 44** both publish `regime="RANGE"` with
`confidence` pinned to the 0.3 floor (`hl:regime:current:{symbol}`). ADX > 50 is a
strong trend by Wilder's definition — these should be TRENDING.

### Root cause (verified)
`src/strategy/regimes.py:55-83` — `is_trend()` requires `adx > adx_trend_min` **AND** a
strictly rising 15-minute EMA slope (`ema20_15m > prev`). But `_prev_ema20_15m` is
overwritten on **every** call (line 71), while `ema20_15m` only changes when a 15m bar
closes — once per ~15 classifier cycles (classifier runs every 60s). On 14 of every 15
ticks the slope is exactly 0, so `ema20_15m > prev` is `False`, and classification
falls through to the RANGE default regardless of ADX. The first call also always
returns `False` (`prev is None`).

This is **not cosmetic** — regime now has live consumers (correcting the older
"publish-only" note): `src/agents/hl_risk_agent.py:217→445→449` feeds it into
`compute_stop_plan`, and `src/exits/stop_engine.py:138-143` selects the ATR stop
multiplier from it (`TRENDING→k=2.5` wider, `RANGE→k=1.5` tighter). So a mislabeled
trend gets the **tight** k=1.5 stop — the system chokes its winners exactly when they
need room. The executor reads it too (`hl_executor_agent.py:826,851`). The same
`RegimeFilter` instance also gates each strategy's entry logic, so the bug suppresses
`trend_continuation` and over-fires `mean_reversion` during real trends.

### Expected behavior
- Trend detection depends on ADX alone, not on an intra-15m-bar EMA slope that can't
  rise between bar closes. `is_trend` ⇒ `adx_1m > adx_trend_min`. `is_range` stays
  `adx_1m < adx_range_max` (unchanged). ADX in the 20–25 dead zone falls to RANGE
  (conservative — acceptable, do not add a third zone).
- Drop the now-dead `_prev_ema20_15m` state.
- A strong trend (ADX 75, flat EMA) ⇒ TRENDING, and the RANGE confidence-floor formula
  (`regime_classifier.py`, the `max(0.3, 1 - adx/adx_range_max)` clamp) is then only
  reached for genuine low-ADX, so the 0.3-floor symptom disappears on its own.
- Behavioral shift to expect & sanity-check: during trends, `trend_continuation` fires
  more and `mean_reversion` less. Confirm strategy gating still reads sensibly.

### Test scenarios (red first)
- ADX 75 + **flat** `ema20_15m` across two consecutive calls ⇒ TRENDING (this is the
  real-world steady-state the current suite never pins).
- ADX 10 ⇒ RANGE. ADX 22 (dead zone) ⇒ RANGE.
- ADX `None` (warmup) ⇒ not trend, not range.
- Existing `tests/unit/test_hl_regime_classifier.py` cases that assumed the rising-EMA
  requirement: update to the ADX-only contract.

---

## Bug 2 — Trailing stop never advances past breakeven (open profit unprotected)

### Problem
Live: the open **BTC LONG** (entry 61541, stop 61546 = breakeven+5pt) sat with price
~61654 — **~108 pts of open profit unprotected** above a breakeven stop. A retrace to
entry exits at scratch on a trade that already reached 1R+. Lifecycle reads `TRAILING`
but the stop does not trail.

### Root cause (verified)
`src/exits/chandelier.py` provides `chandelier_level(highest_high, atr, k=3.0, side)`
(stateless, ratchet) and a `ChandelierTrail` class — but **neither is imported or
called** in `hl_executor_agent.py` (only re-exported in `exits/__init__.py:9`).
`_manage_one` (`hl_executor_agent.py:576-588`) runs `_maybe_move_breakeven` once, which
flips lifecycle to `TRAILING` and then early-returns forever on the
`lifecycle == TRAILING` guard (line 633). So `TRAILING` actually means "parked at
breakeven." SPEC-009 S3.3 mandates a per-cycle Chandelier recompute that's missing from
the Story 06 implementation.

### Expected behavior
- Add a `_maybe_advance_trail(pos, mark)` step in `_manage_one`, after
  `_maybe_move_breakeven`, active only when `lifecycle == TRAILING`.
- Track the favorable extreme since entry on `_OpenPosition` (add `peak_mark_px`,
  updated each cycle: max(peak, mark) for LONG, min for SHORT; seed at entry_px).
- Each cycle compute `chandelier_level(peak_mark_px, atr, k_trail, side)` using the
  current ATR from the feature snapshot (same `atr_key` the stop engine reads;
  failure-safe: missing ATR ⇒ no advance). Reuse the stateless `chandelier_level`
  (the executor manages on mark, not on a bar window — don't wire the rolling
  `ChandelierTrail`).
- **Ratchet only**: advance the stop only when the new level is more favorable than
  the current `stop_loss_px` (higher for LONG, lower for SHORT). Never widen, never
  cross to the wrong side of entry-as-loss. On advance, call `_replace_stop(pos)` and
  `_update_trade_log_lifecycle(pos)` (mirrors the breakeven path).
- `k_trail` (default 3.0) already exists in the target-planner config — reuse it.

### Test scenarios (red first)
- LONG in TRAILING, price ratchets up over cycles ⇒ `stop_loss_px` advances upward,
  never decreases when price pulls back.
- SHORT mirror.
- New trail level less favorable than current stop ⇒ stop unchanged (no widen).
- ATR missing in features ⇒ no advance, no crash.
- Breakeven → TRAILING handoff intact; a later stop cross in TRAILING still exits and
  is labelled `breakeven_stop` (existing `_on_stop_hit` logic at line ~605 unchanged).

---

## Bug 3 — Stops placed inside the noise band on warmup ATR

### Problem
Live: trend_continuation stops landed **0.46 pt** from entry on ETH (~0.028%, inside
the spread) and **0.50 pt** on BTC. Three of eight closed trades exited `stop_hit`.
Sub-noise stops get hit by tick/spread before the trade can develop.

### Root cause (verified)
`src/exits/stop_engine.py:111-118` — `_read_atr()` accepts any `atr > 0` with no floor.
After a pipeline restart `atr_1m` is still warming up (~0.18 pt), so `entry − k·atr`
lands a fraction of a point away. Even fully warmed, live `atr_1m=0.63` is far more
granular than `atr_5m=3.67` / `atr_15m=6.75` for ETH — `atr_1m` is too fine for a 1m
scalp stop. Compounds with Bug 1 (RANGE mislabel → k=1.5 makes them tighter still).

### Expected behavior
- Floor the stop distance at a minimum fraction of entry price so it can never land
  inside the noise band. Add a `min_atr_pct` knob (default ~0.0010 = 10 bps of entry);
  in `_build_plan`, the effective ATR distance is `max(k·atr, entry_px·min_atr_pct)`.
  Keep the `atr is None`/`atr<=0` ⇒ no-plan behavior (warmup still yields no trade).
- The floor is the robust fix (works regardless of which ATR is configured). Separately
  note in the brief output: switching `atr_key` to `atr_5m` in `config/defaults.yaml`
  is a config-only option the operator may prefer; do not change the default in this
  change unless tests show the floor alone is insufficient.

### Test scenarios (red first)
- Warmup-ish ATR (e.g. entry 1640, atr 0.18, k 2.5) ⇒ stop distance floored to
  `entry·min_atr_pct` (here 1.64 pt), not 0.46 pt.
- Normal ATR where `k·atr > floor` ⇒ distance unchanged (floor inert).
- `atr=0` / `atr=None` ⇒ still no plan.
- LONG stop below entry, SHORT stop above entry at the floored distance (no sign flip).

---

## Files to modify
- `src/strategy/regimes.py` — Bug 1 (`is_trend`, drop `_prev_ema20_15m`).
- `tests/unit/test_hl_regime_classifier.py` (+ any `regimes`/`RegimeFilter` test) — Bug 1.
- `src/agents/hl_executor_agent.py` — Bug 2 (`_OpenPosition.peak_mark_px`,
  `_maybe_advance_trail`, wire into `_manage_one`, update peak each cycle).
- `src/exits/stop_engine.py` — Bug 3 (`min_atr_pct` floor in the ATR-distance calc).
- `config/defaults.yaml` — Bug 3 (`min_atr_pct` under the stop-engine config; confirm
  `k_trail` is reachable by the executor for Bug 2).
- Co-located/parallel tests for the executor trail and stop-engine floor.

Reuse (no change expected): `src/exits/chandelier.py` (`chandelier_level`).

## Out of scope
- Confidence stub (every signal = fixed 0.65, `scripts/run_hl.py:60` + the three
  strategy files): known STRAT-002 MVP gap, separate brief.
- Polymarket `capital_usd=1.0` vs $1000 paper-capital mismatch (`risk_agent.py:46`):
  latent, moot while no signals fire, separate.

## Constraints
- No `contracts` imports in HL files. Risk gates / circuit breakers / `hl:kill_switch`
  untouched. `compute_stop_plan` stays failure-safe (returns None, never raises).
- Keep functions small and single-purpose (peak-update, level-compute, ratchet-decision
  as separate steps).

## Verification
- `make test-hl` + `make test-unit` green.
- Restart `python scripts/run_hl.py` so the regime classifier reloads (Bug 1 only takes
  effect on restart).
- Re-check live: `redis-cli get hl:regime:current:BTC` should read TRENDING when ADX is
  high; watch an open winner's `stop_loss_px` advance in `hl:executor:positions`.
