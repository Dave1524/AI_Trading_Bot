# Brief — HL Terminal Phase 3 (Full-Stack Wiring)

> **Gate of:** `fable-hl-terminal-redesign.md` §7 Phase 3. Phase 1 IA (`fable-hl-terminal-phase1-ia.md`)
> and Phase 2 Figma comps (`fable-hl-terminal-phase2-state.json`, file `AI_Trading_BotV2` /
> `RuwlHM52uFY7T2lRklPopz`) are **approved**. This brief is the implementation plan for making the
> comps real.
>
> **Model:** safety-critical executor/risk wiring on Fable/Opus; mechanical fan-out (schema mirroring,
> test scaffolding, frontend dumb-components, docs) may go to **Sonnet** sub-agents.
>
> **How to use:** ship the three slices **in sequence**, each TDD (red→green→refactor) behind
> `make test-hl` (+ `npm run test:ui` for frontend). **STOP for review at the end of each slice.**
> Restart `scripts/run_hl.py` after any executor change for it to take effect.

---

## 0. What this is

Three independent, individually-shippable slices that surface the SPEC-009 exit-engine state the comps
display and route manual actions through the risk/executor path. Paper mode only, HL track only, no risk
bypass, failure → HALT.

- **A — READ PATH** ("publish, don't re-derive"): executor publishes the managed fields; the view
  builder reads them. Foundation for the PriceLadder / R-frame / EngineStateChip.
- **B — EXIT EVENTS / DECISION VOCABULARY**: emit `kind:"exit"` events + chart markers per closed
  trade; ship the typed `EventKind`/`ReasonCode` registry. Brief already written.
- **C — WRITE PATH**: `hl:manual_intent:{symbol}` stream, executor as single writer, ack/reject to UI,
  partial-close as a new executor capability, and rewire the mis-wired Close button.

### Recommended sequence: **B → A → C**

| | Why here |
|---|---|
| **B first** | Smallest diff; brief already written + now re-verified; ships the durable `domain/decision_vocabulary.py` contract that **C reuses** (`exit.manual` is a reserved code). Exercises the full snapshot→model+Zod→panel plumbing as a low-risk dress rehearsal. Independent of A and C. |
| **A second** | Foundation for the whole position-management UI, but it's "publish + read" with **no new executor decision logic** — lowest risk of A/C. C wants A's fields visible to verify its actions land. |
| **C last** | Biggest; safety-critical; genuinely new capability (partial close, intent transport, risk validation of intents). Benefits from A+B already live for verification. |

A↔B order is interchangeable (both independent); C must be last. Proceeding on **B → A → C** unless
redirected at the gate.

---

## 1. Verified ground truth (re-read 2026-06-10) — trust these, don't re-discover

Status tags: **HAVE** (flows to UI) · **REDIS** (in Redis, UI ignores) · **MEMORY** (executor process
memory, never published) · **NEW** (capability that doesn't exist).

### Executor — `src/agents/hl_executor_agent.py`
- `_OpenPosition` dataclass (lines 64–84) already carries **everything the ladder needs**: `stop_loss_px`,
  `target_px`, `lifecycle` (`TradeLifecycle`), `filled_ts`, `atr_at_entry`, `r_distance`, `trade_id`,
  `peak_mark_px`, `stop_order_id`, `tp_order_id`, `stop_verified_ts`. **MEMORY.**
- `_publish_state` (926–944) writes **only** `{side, size, entry_px, stop_px}` per symbol to
  `hl:executor:positions`. So **`stop_px` IS published** (= `pos.stop_loss_px`); everything else on
  `_OpenPosition` is dropped. **REDIS** (stop) + **MEMORY** (rest).
- `_update_trade_log_exit(trade_id, exit_reason, flatten_reason)` (840–856) writes **only**
  `lifecycle_state / exit_reason / flatten_reason` — **no `exit_ts`, no `exit_px`, no `realized_r`**, and
  the signature doesn't even receive the exit price. Callers: `_close_position` (742, has `exit_px`),
  `_close_existing_for_reversal` (444, has `fill_px`).
- Exit reasons actually written: `stop_hit`, `breakeven_stop`, `target_hit`, `time_stop`,
  `reversal_signal`, `flatten` (+ `flatten_reason` ∈ `stop_unavailable / stop_place_error /
  stop_verify_failed / apply_fill_error`). `breakeven_stop` is **distinct since 118bfd0**
  (`is_breakeven = lifecycle == TRAILING`, line 627). A **trail** exit is stored **as** `breakeven_stop`
  (any stop hit while TRAILING) → `exit.trail_stop` is a **reserved** code, not emitted.
- `_close_position` (728–742) realizes PnL, journals close, `record_flatten` (breaker-safe), deletes the
  whole position. **No partial path.** `record_flatten` (741) never trips the breaker (SPEC-009 S9.3).
- `run_cycle` (229–247) order: `_consume_and_execute` → `_manage_active_trades` → `_publish_state` →
  `_sample_open_trades` → `_session_drawdown_guard`. **Kill switch halts new entries but the stop watcher
  keeps protecting open positions** (240–244) — the executor is the only consumer that runs during a halt.
- `_unrealized_r(pos, px)` (655–658) already computes the signed R-multiple at a price — reuse it for
  `realized_r` at close (gross R from `r_distance`).
- `self._journal` (`TradeJournal`) samples MAE/MFE every cycle (`_sample_open_trades`, 901). `_open_trade_ids[symbol] → trade_id`.

### Trade journal — `src/exits/trade_journal.py`
- `JournalEntry.mae_R` / `.mfe_R` (48–60) are live properties; entries live in `TradeJournal._open` (private).
  **No public accessor to peek an open entry** — Slice A adds one (`peek(trade_id) -> JournalEntry | None`).
- **R-denominator mismatch (note for A):** journal `r_unit = entry_px × risk_pct` (approximation, 120),
  **different** from `_OpenPosition.r_distance = |entry − stop|` (the real stop-based R). The ladder/hero R
  must use `r_distance`; MAE/MFE R uses the journal's `r_unit`. Don't mix them in the UI (§4 decision).

### View builders — `src/dashboard_api/services/hl/snapshot_views.py`
- `current_position` (19–56) reads **only** `entry_px / size / side` from the record; **ignores `stop_px`**
  and hardcodes `leverage = 1.0`. Returns the 11-field wire dict (= today's `HLPositionState`).
- `event_log` (91–148) emits `signal` (from signals) · `fill` (trades[:8]) · `order` (manual_orders[:8]) ·
  `system` (halt). **No exits.** Pure function — receives the **projected `trades` list**, not raw hashes.
- `chart_markers` (151–178) emits entry-fill markers (trades) + manual-order markers. **No exit markers.**

### Trade-log projection — `src/dashboard_api/services/hl/fills.py`
- **`scan_trade_logs` (125–165) is the single source of the `trades` list** feeding `event_log` /
  `chart_markers`. It projects only `tradeId, symbol, side, size, fillPrice, slippageBps, setupId,
  confidence, timestamp` — it **drops** `exit_reason / lifecycle_state / exit_ts / exit_px / realized_r /
  flatten_reason`. **CORRECTION to the Slice-1 brief** (which lists only `snapshot_views.py`): the exit
  projection has nothing to read unless `scan_trade_logs` also carries the exit fields. It already reads the
  full hash (`ops.hash_get(key)`, 138), so this is a cheap additive change in the same single SCAN.

### Models / schema (lockstep pairs)
- `HLPositionState` — Pydantic `src/dashboard_api/models/hl_account_models.py:19` + Zod
  `frontend/schemas/hyperliquid.ts:101` (`hlPositionStateSchema`). 11 fields, no managed fields.
- `HLEventLogEntry` — Pydantic `hl_terminal_models.py:69` (`kind: Literal["signal","fill","order","system"]`)
  + Zod `hyperliquid.ts:137`. No `exit` kind, no `reasonCode`.
- Snapshot flows through **both** `/hl/bootstrap` and `/hl/stream` via `terminal.build_snapshot`
  (`terminal.py:134`) — new fields reach both transports automatically.

### Manual orders / routes — the mis-wired Close
- `manual_orders.py` owns a **process-local** `_MANUAL_ORDERS` dict (24) the executor never sees.
- **There is no close-position endpoint.** The frontend `createHLOrder` (`frontend/api/hyperliquid.ts:33`)
  POSTs `/hl/orders` → `manual_orders.create_order` (routes `hyperliquid.py:143`). The Close button issues an
  opposite-side market order into the fake book → UI says "closed" while `hl:executor:positions` is untouched.
- `reset-halt` (231) is the one existing action that already writes real Redis state — the pattern to mirror.

### Risk — `src/agents/hl_risk_agent.py` / `src/risk/hl_limits.py`
- `HLRiskAgent.run_cycle` **early-returns while the kill switch is active** (150–151) and its loop is
  entry-signal-shaped (consumes `hl:signals`, publishes `hl:risk_approved`). It is the **wrong** consumer for
  manual intents: it sleeps during a halt, when risk-reducing intents (close/tighten) must still work.
- `HLRiskLimits(config: dict)` (hl_limits.py:35) — **pass a dict, not kwargs**. Stateless gate methods
  (`check_daily_loss`, `check_position_size`, `check_exposure`, `check_perps_guards`, heat) return
  `RiskDecision(approved, reason)`, **never raise**. The executor holds `self._risk_config` (a dict) and can
  construct an `HLRiskLimits` directly.

### Lifecycle — `src/execution/lifecycle.py`
- `TradeLifecycle.PARTIAL_EXIT` exists (35) but is **never entered** and is **non-terminal**. Breakeven/trail
  guards key off `lifecycle == TRAILING` (executor 646, 691). **Do not overload `lifecycle = PARTIAL_EXIT`** for
  a partial close — it would re-arm the breakeven move and disturb the trail. Represent a partial close as a
  **size reduction** that preserves the trail/active sub-state (§5 decision).
- `_OpenPosition` (executor) is **separate** from `ActiveTrade` (lifecycle.py). Only `_OpenPosition` is
  published — Slice A touches only `_publish_state`.

### Redis keys — `src/redis_layer/keys.py`
- HL helpers exist (`hl_executor_positions` 267, `hl_risk_approved` 248, `hl_trade_log` 272, `hl_risk_feedback`
  253, `hl_executor_paused` 282…). **No `hl_manual_intent`** — Slice C adds it (+ ack) via the registry
  convention (never build keys by hand).

---

## 2. Cross-cutting constraints (apply to every slice)

- **Track boundary:** HL only. **No `src/contracts/` imports** (that's Polymarket). `domain.decision_vocabulary`
  must not import `contracts/`. Use `from domain import …`, `Side.LONG/SHORT` (no BUY/SELL).
- **Safety:** never bypass risk/breakers; manual actions are **PAPER only**; failure → **HALT**; manual actions
  request (never mutate position state behind the engine). `exchange_ts` is `int` ms.
- **Tests:** `make test-hl` (never raw pytest), backend tests in `tests/unit/`; frontend co-located via
  `npm run test:ui`; `make lint` for fast checks. TDD red→green.
- **Code standards:** SRP files (~150–200 line ceiling), one concept per file, smart/dumb component split, reuse
  `frontend/components/ui/` + `StatTile` primitives, icon libraries (no inline SVG), no emojis, schema-first
  (Zod → `z.infer`), Pydantic + Zod **in lockstep**.
- **Restart `scripts/run_hl.py`** after executor changes (A, C).

---

## 3. SLICE B — Exit events / decision vocabulary  *(ship first)*

**Brief already written + re-verified:** `.claude/briefs/hl-decision-vocabulary-slice1-exits.md`. Implement it
as written, with the corrections below folded in. The verified source strings, the `breakeven_stop`-since-118bfd0
distinction, the `exit.trail_stop`/`exit.manual`/`exit.invalidation` reserved codes, and the "no exit_ts/exit_px
on the hash" facts in that brief all still hold (§1 above).

### Corrections to fold into the Slice-1 brief
1. **AC6 also requires `fills.py`.** Extend `scan_trade_logs` (`fills.py:151`) so each `trade` dict additionally
   carries `exitReason` (from `exit_reason`), `lifecycleState` (from `lifecycle_state`), `exitTs` (from `exit_ts`,
   the field B's AC4 adds), `exitPx` (from `exit_px`), `realizedR` (from `realized_r`), `flattenReason`. Then
   `event_log` / `chart_markers` read these off the trade dict (they never see raw hashes). Add `fills.py` to the
   brief's "Files to modify"; add a `scan_trade_logs` projection test to `tests/unit/`.
2. **`realized_r` at close** = `_unrealized_r(pos, exit_px)` (reuse the existing helper) when `r_distance > 0`,
   else `"0"`. Thread `exit_px` into `_update_trade_log_exit` (new param) from both call sites.

### Acceptance (unchanged from the Slice-1 brief, summarized)
- Create `src/domain/decision_vocabulary.py`: `EventKind` (`signal/entry/exit/protect/reject/suppress/order/system`),
  `ReasonCode`, `REASONS` table (`{kind, level, title}`, level derived from the table only), and
  `reason_code_for_exit(str) -> ReasonCode | None` (unknown → None, never raises). Full taxonomy as the durable
  contract; exit codes faithful + complete.
- Executor `_update_trade_log_exit` additionally merges `exit_ts` (epoch **ms** int), `exit_px`, `realized_r`
  (gross, at close) — additive.
- `HLEventLogEntry` (`hl_terminal_models.py:69`) + Zod mirror: grow `kind` to the full union; add
  `reasonCode: str | None = None`. Entry fills become `kind="entry"` / `reasonCode="entry.signal_fill"` (the old
  `fill` kind is replaced in the same change — schema + panel + tests move together).
- `event_log` emits one `kind="exit"` per trade with non-empty `exitReason`: id `exit-{tradeId}`,
  `timestamp=exitTs` (fallback fill ts), level/title from the table, `detail = "{±realizedR}R · {size} @ {exitPx}"`
  (+ `flattenReason` when present), `status=lifecycleState`, `reasonCode` set. `chart_markers` emits one exit
  marker per closed trade at `exitTs/exitPx`.
- `EventLogPanel` renders the new kinds (entry/exit chips, humanised titles, raw code in `title` tooltip).

### Tests
`tests/unit/test_decision_vocabulary.py` (registry completeness + level derivation + parametrized exit mapping +
unknown→None) · `tests/unit/test_hl_event_log_exits.py` (closed-hash → exit event; ts fallback; executor merge of
exit_ts/exit_px/realized_r on close via fakeredis) · `scan_trade_logs` exit-field projection test · one
`build_snapshot`-level test proving the field flows through bootstrap/SSE · `EventLogPanel.test.tsx`.

### Done when
`make test-hl` + `npm run test:ui` + `make lint` green; a `target_hit` close (e.g. the historical +0.216R) shows as
an exit row **and** a chart marker.

---

## 4. SLICE A — Read path ("publish, don't re-derive")  *(ship second)*

**Goal:** the executor publishes the managed fields; `current_position` READS them and derives only display
distances. The PriceLadder, R-hero, EngineStateChip, and lifecycle frame become real.

### A.1 — Executor publishes the full per-position record
Extend `_publish_state` (`hl_executor_agent.py:926`) to write, per symbol, additive to today's `{side, size,
entry_px, stop_px}`:

| Published key | Source | Notes |
|---|---|---|
| `target_px` | `pos.target_px` | 0.0 = no TP (stop-only trade) |
| `r_distance` | `pos.r_distance` | the **canonical R unit** (real stop distance) |
| `lifecycle` | `pos.lifecycle.value` | UI derives "trailing active" / "BE locked" from this + stop vs entry |
| `opened_at_ms` | `int(pos.filled_ts * 1000)` | UI computes time-in-trade (ticks between snapshots) |
| `peak_mark_px` | `pos.peak_mark_px` | trail anchor |
| `trade_id` | `pos.trade_id` | join key to `hl:trade_log` for setup/confidence |
| `atr_at_entry` | `pos.atr_at_entry` | stop-basis context (optional, popover) |
| `mae_r` / `mfe_r` | `journal.peek(pos.trade_id)` | see A.2; **journal R-unit ≠ r_distance** (caveat) |
| `regime_at_entry` | **NEW** capture at fill | see A.3 |
| `time_stop_sec` | `self._time_stop_sec` | UI derives time-stop countdown |

Keep `_publish_state` failure-safe (it already swallows). Stay within the file's SRP — if the payload build grows,
extract a small `_position_payload(pos)` helper.

### A.2 — Journal accessor for live MAE/MFE
Add `TradeJournal.peek(trade_id) -> JournalEntry | None` (returns the open entry, or None). `_publish_state` reads
`mae_R`/`mfe_R` off it. **Caveat (carry into the UI):** these use the journal's approximate `r_unit = entry×risk%`,
not `r_distance`. **Recommendation:** publish `mae_r`/`mfe_r` recomputed against `r_distance` in the publish step
(cheap: `excursion / r_distance`) so the whole card speaks one R; fall back to the journal value only when
`r_distance == 0`. (Decision §7.)

### A.3 — Regime-at-entry capture (the one NEW bit)
Capture the regime label at fill (`_read_regime(sym)` already exists, used at close) into a new
`_OpenPosition.regime_at_entry: str = ""` set in `_build_open_position` (448). Publish it. This is the only new
data capture in Slice A; everything else is publish-existing.

### A.4 — View builder reads + derives (no re-derivation of engine decisions)
Extend `current_position` (`snapshot_views.py:19`) to read the new keys and add wire fields. Deriving display
distances from published values is allowed ("don't re-derive" = don't recompute the engine's *decisions*):

- `stopPx`, `targetPx`, `rDistance`, `lifecycle`, `openedAtMs`, `peakMarkPx`, `tradeId`, `regimeAtEntry`,
  `maeR`, `mfeR`, `timeStopSec`.
- Derived: `initialRiskUsd = rDistance × size`; `rMultiple = unrealizedPnlUsd / initialRiskUsd` (guard div0);
  `stopDistancePct` / `stopDistanceR`; `targetDistancePct` / `targetDistanceR`; `trailActive = lifecycle == "TRAILING"`.
- `setupId` / `confidence`: **JOIN** via `trade_id` → the `hl:trade_log` hash (or denormalize into the publish in
  A.1). Confidence is the known 0.65 stub — display honestly (separate fix).
- `liqPx`: render **"—"** (gate-resolved: meaningless at 1× paper until leverage is modeled). Do not compute.

### A.5 — Models + schema in lockstep
Grow `HLPositionState` (Pydantic `hl_account_models.py:19`) + `hlPositionStateSchema` (Zod `hyperliquid.ts:101`)
with the new fields, all **optional/nullable** (a flat or legacy snapshot must still validate). Update the
exported `HLPositionState` type consumers.

### A.6 — Frontend (build the approved comps as React)
Build the Phase-2 components as dumb components wired to the position from the snapshot store
(`frontend/stores/hyperliquid`): **PriceLadder** + **LadderRung** (Target/Mark/Entry/Stop/Liq), the **uPnL-in-R
hero**, **EngineStateChip** (Protected/Trailing/BE-locked from `lifecycle`), the risk/lifecycle frame (1R$, MAE/MFE,
time-in-trade, time-stop countdown, setup/regime/confidence). Smart container reads the store; dumb components take
props. Reuse `ui/` primitives + `StatTile`. Chart price-lines (entry/stop/target via lightweight-charts
`createPriceLine`) can ride here or fold into the chart panel work.

### Tests
`tests/unit/test_hl_executor_publish_state.py` (publish includes the new fields; fail-safe on missing journal entry)
· `tests/unit/test_hl_position_view.py` (`current_position` reads fields + derivations correct; flat → None;
legacy record without new keys still yields a valid position) · `TradeJournal.peek` unit test ·
`build_snapshot` test proving fields reach bootstrap+SSE · frontend `PriceLadder.test.tsx` (rung ordering,
side-aware distances) + container test.

### Done when
`make test-hl` + `npm run test:ui` green; with a live paper position the operator reads entry/stop/target/R/lifecycle
off the ladder; liq shows "—"; restart `run_hl.py` loads the new publish.

---

## 5. SLICE C — Write path (intent stream + partial close + rewire Close)  *(ship last)*

**Goal:** manual actions become engine-real requests. Co-pilot semantics on an intent stream; the executor is the
**single writer** and acks/rejects; partial close is a new capability; the Close button is rewired off the fake book.

### C.1 — Transport: `hl:manual_intent:{symbol}` + ack (settled design, one flag for the gate)
- Add `hl_manual_intent(symbol)` (+ `hl_manual_intent_ack(symbol)`) to `redis_layer/keys.py` via the registry.
- The API writes an intent (one entry per action); the **executor consumes it at the top of its cycle, before
  `_manage_active_trades`** (between `_consume_and_execute` and `_manage_active_trades` in `run_cycle`), applies it,
  and writes an **ack** (`applied` / `rejected` + reason) the UI renders as a ToastAck. The executor stays the only
  writer of position state.
- **Validation through the risk layer, not around it:** the executor constructs `HLRiskLimits(self._risk_config)`
  (dict!) and an intent validator that enforces: well-formedness (symbol has an open position; `pct ∈ (0,1]`);
  **risk-reducing-only while halted** (close/partial/tighten accepted, widen rejected — mirrors the stop watcher
  that keeps protecting during a halt); and the `manual_stop_widen_allowed` knob (default **false** = tighten-only),
  enforced before any stop mutation. Closes/partials/tightens reduce risk by construction and need no gate approval.
- **Why not literally route through `HLRiskAgent`:** it early-returns while the kill switch is active
  (`hl_risk_agent.py:150`), so a literal risk-agent hop **cannot** process a close-during-halt — the single most
  important manual action. The executor is the only agent that runs during a halt. **This is the one place the
  redesign brief's wording ("route through HLRiskAgent") diverges from the gate-resolved IA §4 ("executor = single
  writer/consumer").** Recommendation: executor-consumes-and-validates-inline via `HLRiskLimits`. Confirm at the gate.

### C.2 — Action semantics (co-pilot + ratchet, per IA §4)
| Action | Mechanism | Notes |
|---|---|---|
| **Close 100%** | route to `_close_position(sym, mark, "manual_close", "")` | breaker-safe (`record_flatten`); emits `exit.manual` (Slice B reserved code) |
| **Close X%** (% selector) | **NEW** `partial_close(sym, pct)` primitive | one generic primitive; strategy splits (DoopieCash 30/30/40) are later sugar |
| **Stop → breakeven** | set `pos.stop_loss_px = entry ± 0.1·ATR`; `_replace_stop` | pure plan mutation; engine keeps managing from the new value |
| **Adjust stop** | mutate `pos.stop_loss_px` (tighten-only default) | merge rule: effective stop = tightest of (manual, trail, protective) — the ratchet already only tightens, so no race |
| **Adjust / clear target** | mutate `pos.target_px` (0 = trail-only) | engine enforces as before |
| **Reset halt** | existing endpoint | keep |

### C.3 — Partial close (the genuinely new executor capability)
`partial_close(sym, pct)`: reduce `pos.size` by `pct`, realize PnL on the closed fraction (`_realize_pnl`
proportionally), journal a partial exit, write a partial exit fact to the trade log (Slice B vocabulary:
`exit.manual` / a partial variant), and **keep the remainder under management**.
- **Do NOT set `lifecycle = PARTIAL_EXIT`** — it would re-arm the breakeven move (guard is `lifecycle != TRAILING`)
  and disturb the trail. Preserve the current sub-state (ACTIVE/TRAILING); if a PARTIAL_EXIT label is wanted for the
  log, derive it cosmetically without changing the management guards. (Decision §7.)
- Re-publish the reduced size on the next `_publish_state` (Slice A) so the card reflects it.

### C.4 — Rewire the Close button (root fix)
- Backend: a thin intent endpoint (e.g. `POST /hl/positions/{symbol}/close`, `…/close-partial`, `…/stop`,
  `…/target`) that writes the intent + returns the ack handle — **not** `manual_orders.create_order`.
- Frontend: replace the opposite-side `createHLOrder` Close handler with the intent call; render the ToastAck.
- Optional (IA §4 bonus, can be a follow-up): reroute manual *entries* through the same intent stream and delete
  the process-local `_MANUAL_ORDERS` book entirely. Flag if in scope.

### C.5 — Models + schema
New request/response models (intent payload, ack) Pydantic + Zod in lockstep; new API client fns in
`frontend/api/hyperliquid.ts`. Build the **ClosePctSelector** + **ActionRow** comps (dumb; emit intents via the
smart container).

### Tests
`tests/unit/test_hl_manual_intent.py` (executor consumes intent → applies → acks; rejected when malformed; widen
rejected with `manual_stop_widen_allowed=false`; risk-reducing accepted while kill switch active) ·
`tests/unit/test_hl_partial_close.py` (size reduced, PnL realized on the fraction, remainder still managed,
breakeven/trail sub-state preserved, partial exit fact written) · intent-validation unit tests (HLRiskLimits-backed)
· route tests (intent written, ack shape) · frontend `ClosePctSelector.test.tsx` + container intent-dispatch test.

### Done when
`make test-hl` + `npm run test:ui` + `/e2e` green; with a live paper position the operator can close a chosen %,
move stop → BE, and adjust exits in ≤2 clicks each, paper-safe, each with an ack — without fighting the engine;
Close no longer touches the fake order book; restart `run_hl.py` loads the executor changes.

---

## 6. Open decisions for the gate (Dave)

1. **Slice sequence** — recommend **B → A → C** (§1). Proceed unless you prefer A → B → C.
2. **Intent transport (C.1)** — recommend **executor consumes `hl:manual_intent` and validates inline via
   `HLRiskLimits`**, because the risk agent sleeps during a halt and couldn't process a close-during-halt. This is
   the one spot the redesign brief's "route through HLRiskAgent" wording diverges from the gate-resolved IA §4. OK to
   proceed on executor-as-consumer?
3. **Partial-close representation (C.3)** — recommend size-reduction that **preserves the trail/active sub-state**,
   not `lifecycle = PARTIAL_EXIT` (which would re-arm breakeven). Agree?
4. **MAE/MFE R unit (A.2)** — recommend recomputing MAE/MFE against `r_distance` at publish so the card speaks one R;
   else publish the journal's approximate R with a caveat. Preference?

(Recommendations 3–4 are implementation calls I'll take as defaults unless you redirect; 1–2 are the real forks.)

## 7. Definition of done (overall)

Each slice ships green behind `make test-hl` (+ `npm run test:ui`), with a STOP-for-review gate. End state (Phase 3
DoD from the redesign brief): with a live paper position the operator reads entry/stop/target/liq/R off a price
ladder, closes a chosen %, moves the stop to breakeven, and adjusts exits — all ≤2 clicks, paper-safe, without
fighting the autonomous engine; exits and reasons are visible in the dock; flat-state noise is collapsed. Update
`Docs/DOC-009-Lessons_Learned.md` + `Docs/DOC-010-Snag_List.md` at the end; archive this brief.
