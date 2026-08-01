# Brief: HL decision vocabulary — Slice 1 (exit events)

**Spec:** decision-vocabulary design (Phase-1 gate exchange, 2026-06-10; see
`fable-hl-terminal-phase1-ia.md` §6) **Date:** 2026-06-10 **Track:** Hyperliquid

## Problem

The terminal event log shows **no exits** — closes exist only as `exit_reason` strings on
`hl:trade_log:{id}` hashes, never as events. More broadly, agents emit decision *strings*
(exit reasons, reject reasons, churn-skip reasons) with no shared vocabulary, so the UI
cannot render *why* anything happened. The fix is a typed event kind + canonical reason
code registry (`domain.code` convention), emitted by agents and rendered by the log. This
slice ships the vocabulary as the durable contract and the cheapest visible win: **exit
events**, projected from data that already exists. No new infra.

## Verified source-string ground truth (mapping must be faithful to these)

- Executor `exit_reason` values actually written today (`src/agents/hl_executor_agent.py`):
  `stop_hit`, `breakeven_stop`, `target_hit`, `time_stop`, `reversal_signal`, `flatten`
  (+ `flatten_reason` ∈ stop_unavailable / stop_place_error / stop_verify_failed /
  apply_fill_error).
- `breakeven_stop` is a **distinct** code since `118bfd0` (profit-protective exit, not a
  loss) — it was missing from the original design table and MUST be in the registry.
- A Chandelier-trail exit is currently *stored as* `breakeven_stop` (any stop hit while
  TRAILING — `_on_stop_hit`). `exit.trail_stop` is therefore a **reserved** code; Slice 1
  maps stored strings faithfully and does not guess.
- `ExitReasonCode` lives in `src/contracts/enums.py` (Polymarket). HL must not import it —
  `exit.invalidation` / `exit.manual` are **reserved** codes (manual arrives with the
  Phase-3 intent path).
- The trade-log hash carries **no exit timestamp or exit price** (`_update_trade_log_exit`
  writes lifecycle/exit_reason/flatten_reason only) — honest event rows need both.

## Acceptance criteria

1. **Canonical vocabulary module** `src/domain/decision_vocabulary.py` (pure; no Redis, no
   `contracts` import): `EventKind` enum (`signal, entry, exit, protect, reject, suppress,
   order, system`), `ReasonCode` enum, and a `REASONS` table mapping every code →
   `{kind, level, title}`. **Level is derived from the table only** — call sites never
   hand-set it.
2. Registry contains the full design taxonomy (reject/suppress/protect/system/entry codes
   included as the durable contract even though their emitters ship in Slices 2–3), and
   the exit slice is complete and faithful:
   `exit.target_hit` (success) · `exit.stop_hit` (warn) · `exit.breakeven_stop` (info) ·
   `exit.time_stop` (info) · `exit.reversal` (info) · `exit.flatten` (error) ·
   `exit.trail_stop` (warn, reserved) · `exit.manual` (info, reserved) ·
   `exit.invalidation` (warn, reserved).
3. Mapping helper `reason_code_for_exit(exit_reason: str) -> ReasonCode | None`:
   `stop_hit→exit.stop_hit`, `breakeven_stop→exit.breakeven_stop`,
   `target_hit→exit.target_hit`, `time_stop→exit.time_stop`,
   `reversal_signal→exit.reversal`, `flatten→exit.flatten`; unknown → `None`
   (event omitted; never raises).
4. **Executor writes exit facts**: `_update_trade_log_exit` additionally merges
   `exit_ts` (epoch **ms**, int), `exit_px`, and `realized_r` (gross, computed at close
   from `pos.r_distance` — the executor has both at that moment; `"0"` when r_distance is
   unknown) onto the trade-log hash. Additive fields; the hash's `stop_loss_px` is the
   *live* (possibly trailed) stop, so realized R cannot be reconstructed later — it must
   be written at close.
5. **Wire model + schema in lockstep** (additive): `HLEventLogEntry`
   (`src/dashboard_api/models/hl_terminal_models.py:69`) — `kind` literals grow to the
   full union; new `reasonCode: str | None = None`. Zod mirror in
   `frontend/schemas/hyperliquid.ts`. Entry fills are emitted as `kind="entry"` with
   `reasonCode="entry.signal_fill"` (the old `fill` kind is replaced in the same PR —
   schema + panel + tests move together).
6. **Exit projection**: `snapshot_views.event_log()` emits one `kind="exit"` event per
   scanned trade-log hash that has a non-empty `exit_reason` — id `exit-{trade_id}`,
   `timestamp=exit_ts` (fallback: fill timestamp), level/title from the table,
   `detail = "{±realized_r}R · {size} @ {exit_px}"` plus the `flatten_reason` when
   present, `status=lifecycle_state`, `reasonCode` set. This closes "the log shows no
   exits" (the original report: a +0.216R `target_hit` close was invisible).
6b. **Chart markers**: `chart_markers()` emits one marker per closed trade at
   `exit_ts`/`exit_px` (label from the exit code's title) so exits show on the chart
   beside the existing entry-fill markers.
7. `lifecycle_state` populates the existing nullable `status` field on entry and exit
   events (where in its life the position is, beside why it moved).
8. `EventLogPanel` renders the new kinds (entry/exit chips, humanised titles from the
   table; raw code in a `title` tooltip per the existing humanise convention).
9. `make test-hl` and `npm run test:ui` green; `make lint` clean.

## Files to modify

- `src/agents/hl_executor_agent.py` — AC 4 (`exit_ts`/`exit_px` additive write in
  `_update_trade_log_exit`; pass exit price through from `_close_position`).
- `src/dashboard_api/models/hl_terminal_models.py` — AC 5.
- `src/dashboard_api/services/hl/snapshot_views.py` — AC 6, 7 (projection lives beside the
  other pure view builders; import the vocabulary from `domain`).
- `frontend/schemas/hyperliquid.ts` — AC 5 (kind union + `reasonCode`).
- `frontend/components/hyperliquid/EventLogPanel.tsx` (+ co-located test) — AC 8.

## Files to create

- `src/domain/decision_vocabulary.py` — AC 1–3 (one concept: the vocabulary).
- `tests/unit/test_decision_vocabulary.py` — registry completeness (every code has meta;
  level derivation), exit mapping (parametrized), unknown-string → None.
- `tests/unit/test_hl_event_log_exits.py` — projection: closed-trade hash → exit event
  (level/title/reasonCode/status/detail correct; ts fallback); executor merge of
  exit_ts/exit_px on close (fakeredis).

## Test plan

TDD red→green per AC. Backend in `tests/unit/` (parallel tree, repo convention), frontend
co-located. Use `fakeredis` fixtures; drive `event_log()` directly with shaped trade dicts
plus one `build_snapshot`-level test to prove the field flows through bootstrap/SSE
unchanged (both share `terminal.build_snapshot`).

## Out of scope (follow-on slices — do not add silently)

- **Slice 2 — reject events**: project `hl:risk:feedback:{symbol}` → `reject.*`. NOTE for
  the implementer: feedback `reason` strings are a **mix** of agent-level
  (`daily_loss`, `position_size`, `position_size_anomaly`, `exposure`, `pre_trade_block`,
  `stale_signal`, `executor_paused`) and gate-level pass-throughs
  (`liquidation_too_close`, `liquidation_unknown`, `portfolio_heat_exceeded`,
  `sector_heat_exceeded`, `features_unavailable`, `gate_error`) — the mapping table needs
  aliases for both sets.
- **Slice 3 — suppress/protect events + history**: per-decision `hl:executor:decisions`
  stream mirroring Polymarket's `executor:decisions` (`redis_layer/keys.py:180`).
  Suppression is only a counter today; the feedback hash holds only the *latest* reject.
- Decisions/Events dock-tab UI — terminal redesign Phase 3 (consumes this vocabulary).
