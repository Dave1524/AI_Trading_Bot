# HL shadow-exit A/B — live ratchet+splits vs legacy-trail control

> Status: ready for /implement (fresh session; Sonnet-suitable — clear spec, mechanical build)
> Depends on: North Star M0 (merged `f0a6b96`) — TPSplitPolicy + management profiles + ratchet
> Goal: paired, live-paper evidence that the M0 exit policy beats the legacy engine

## Why

M0 changed the live exit policy for all three HL strategies (scale-out ladder +
manual ratchet replaces single-TP + MFE-breakeven + Chandelier trail). We want to
CONFIRM it's better, not assume. Exits are deterministic given the entry and the
price path, so the strongest experiment is a **paired counterfactual**: every real
paper entry is ALSO bookkept under the legacy policy against the same mark stream.
Pairing removes between-trade variance — ~200 pairs give a read an unpaired
randomized split would need 4× longer to reach (live flow ≈ 50 closed trades/day).
This is also a deliberate down-payment on M5 champion/challenger machinery.

## What

A shadow bookkeeper: for every live entry the executor opens a **virtual control
position** managed under the legacy exit policy; its counterfactual exit is recorded
to the journal under a variant tag; a report script computes pre-registered paired
statistics. Bookkeeping ONLY — the shadow never places orders, never touches live
position state, realized PnL, circuit breakers, or the stop-hit monitor.

## Design (locked)

**Pure sim + thin hooks.** The mechanics live in a pure class (suggested
`src/exits/shadow_exit.py` — no Redis, no agent imports), driven by the executor:
on entry fill → open a shadow (full entry size, same entry px, same initial stop,
same r-basis); each manage cycle → feed it the mark + live `atr_1m`; it returns a
completed outcome when its virtual exit triggers. `HLExecutorAgent` persists the
outcome. Executor diff stays small; mechanics are unit-testable in isolation.

**Control policy = exactly the pre-M0 engine** (parity is the correctness bar —
mirror `hl_executor_agent.py` legacy semantics, pin with tests):
- single full-size TP at the plan's first rung (`exit_rules.targets[0]` — by
  construction identical to the live arm's TP1);
- MFE-breakeven at `breakeven_at_r` with the 0.1·ATR(entry) buffer, then Chandelier
  trail (`k_trail` × live `atr_1m` off the favorable extreme, tighten-only);
- same initial stop, same `time_stop_sec`;
- trigger semantics identical to PaperSim's (LONG: tp fires at mark ≥ trigger,
  sl at mark ≤ trigger; SHORT mirrored; fill AT the trigger price, no slippage) —
  do not import PaperSim, replicate the comparisons and pin parity in tests;
- exit_reason taxonomy: legacy values (`target_hit`/`breakeven_stop`/`stop_hit`/
  `time_stop`/`reversal_signal`/`manual_close`/`flatten`).

**Shadow lifetime is independent of the live position.** The live ratchet arm may
exit while the shadow trail would still hold (or vice versa). Open shadows keep
being driven each cycle — including for symbols with NO live position — until they
exit on their own policy. (Suggested: a `_manage_shadow_exits()` step in
`run_cycle` after `_manage_active_trades`; ≤1 extra feature read per symbol/cycle.)

**Divergence rule.** Only POLICY exits (stop/target/trail/time/ratchet) may differ
between arms. Non-policy closes apply to BOTH at the same price: a reversal fill
closes the shadow at that fill px (`reversal_signal`); manual CLOSE and protective
flattens likewise. A manual PARTIAL_CLOSE or manual stop/target edit does NOT touch
the shadow — instead mark the pair `intervened` (operator overrides poison the
comparison; the report excludes intervened pairs from the primary metric).

**Restart survival.** Shadows must survive restarts or every restart censors
long-running control holds (systematic bias). Publish open-shadow state to a new
Redis key (suggested `hl:executor:shadow_exits`, JSON dict per symbol) and
rehydrate on `_initialize`, mirroring M0.3's position rehydration (same
`rehydrate_positions` knob). New key MUST be registered in `KEY_REGISTRY`
(`src/redis_layer/keys.py`) and added to CLAUDE.md's key schema list.

**Recording.** Reuse `hl_trade_journal` with an additive `variant` column via
`HL_JOURNAL_MIGRATIONS` (`src/storage/schema.py` — migration list exists, currently
empty; old rows must keep reading as live). Live close writes its row as today
(variant default/`live`); shadow close writes a second row with the SAME trade_id,
`variant='shadow_trail'`, its own exit px/ts/reason and its own MAE/MFE (the sim
tracks its running excursions from the marks it's fed — needed for capture-ratio
metrics on both arms). Also record `n_exits` per variant row (live = tranche fills
+ final; shadow = 1) and an `intervened` flag — both needed by the report.
`ClosedTrade` (`src/exits/trade_journal.py`) grows the fields with defaults so all
existing call sites stand.

**Config.** `shadow_exits_enabled: True` (default on — the experiment is passive).
Knob goes in BOTH risk-config dicts (`src/risk/hl_default_risk_config.py` AND
`scripts/run_hl.py` `_DEFAULT_RISK_CONFIG`) — known dual-dict gotcha. Shadow reads
its trail parameters from the executor's existing config reads (`breakeven_at_r`,
`k_trail`, `time_stop_sec`) — no new tuning knobs. Single control arm in V1; the
sim takes the policy as a parameter so more arms are a config change later.

**Fail-safe.** Every shadow hook wrapped: an error logs and skips — it must never
crash a cycle, block an exit, or leave the live path degraded. Shadow PnL must
NEVER touch `_realized_pnl_usd` / `hl:executor:realized_pnl`.

## Report (pre-registered — write these into the script's docstring)

`scripts/report_shadow_ab.py`, reads the journal, joins variants on trade_id,
excludes intervened pairs and pairs missing either row:
- **Primary:** mean paired Δ gross R (live − shadow) with bootstrap 95% CI
  (stdlib `random`, 10k resamples) + sign test (stdlib `math` binomial) — no new
  dependencies (scipy is NOT a project dep).
- **Cost-adjusted Δ:** the live arm pays more exit legs (fees+slippage per leg ×
  `n_exits` asymmetry). Apply the configured per-leg costs
  (`taker_fee_exit_bps` + `exit_slippage_bps` from `hyperliquid.exits.
  target_planner`) converted into the journal's R basis; report raw AND adjusted.
- **Secondaries:** win rate per arm; MFE capture ratio (realized_R / mfe_R) per
  arm; exit-reason mix per arm; per-regime breakdown (`regime` column).
- **Read gate:** print a loud "N < 200 pairs — do not conclude" banner below
  threshold. No metric changes after data collection starts.

## Out of scope (V1)

Dashboard/terminal rendering of shadow state; multi-arm shadows (30/30/40, 5x20);
Polymarket; any live-order path; persisting shadow MAE/MFE across restarts
(restart resets shadow excursions — same accepted limitation as M0.3 journal
rehydrate; the `intervened`-style censoring note belongs in the report docstring).

## Test scenarios (tests/unit/test_hl_shadow_exit*.py; model fixtures on
test_hl_executor_tranches.py / test_hl_stop_ratchet.py — fakeredis, round numbers)

- Pure sim parity: golden scenarios reproducing the legacy engine — BE arms at
  +1R with 0.1·ATR buffer; Chandelier ratchets off the peak and never widens;
  rung-0 stop; target full-close at TP1; time stop; SHORT mirrors.
- Integration: entry opens a shadow alongside the live position; live TP1+TP2
  ratchet sequence leaves the shadow running; shadow later exits on its own trail
  and writes a second journal row (same trade_id, variant, own exit px/reason,
  n_exits=1) while the live row records its tranche count; realized PnL excludes
  shadow PnL.
- Divergence cases: live exits first / shadow exits first — both arms complete;
  reversal closes both at the reversal px; manual close closes both; manual
  partial marks the pair intervened and leaves the shadow untouched.
- Restart: open shadow survives a fresh executor on the same Redis (publishes +
  rehydrates); disabled knob → no shadows, no key writes.
- Migration: variant column added; pre-existing rows read back unchanged.
- Report: synthetic journal rows → exact paired Δ / CI bounds sanity / sign test /
  intervened exclusion / N-gate banner; cost adjustment shifts Δ by the expected
  per-leg amount.

## Grounding facts for the implementer

- Run `make test-hl` (never raw pytest; Makefile sets PYTHONPATH=src). `make lint`.
- Live arm context: positions carry `tp_targets_px`/`tp_fractions`/`tranches_filled`/
  `stop_style` on `_OpenPosition`; ratchet semantics in `_maybe_ratchet_stop` /
  `_stop_exit_reason`; legacy trail semantics in `_maybe_move_breakeven` /
  `_maybe_advance_trail` / `_breakeven_stop_px` (these define control-arm parity).
- The journal write path is `_close_journal_entry` → `journal_repo.insert_journal_entry`;
  journal R-basis is `r_unit` (entry×risk_pct), NOT stop-distance — both arms share
  it per trade, so paired Δ is basis-consistent.
- `Side.LONG`/`Side.SHORT` only (no BUY/SELL). All `exchange_ts` int ms.
- Do NOT restart run_hl.py from the implement session; data collection begins when
  the operator next restarts the stack.
