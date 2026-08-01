# Phase 1 — Structural stops + reachable targets (HL structural-R program)

> **Re-sequencing note (read first).** The original program ordered the post-sizing phases
> *gate → stops → targets+plugin → maker*. This is re-sequenced to **lead with the dollar
> lever**. New execution order over the canonical phases:
>
> | New phase | Content | Was (canonical) |
> |---|---|---|
> | **0 (SHIPPED)** | risk-based sizing keystone | P0 |
> | **1 (THIS BRIEF)** | structural Level-2 stops **+** reachable structural targets | P2 + the targets-half of P3 |
> | 2 (roadmap) | `hl_range_reversion` plugin | the plugin-half of P3 |
> | 3 (roadmap) | R-aware net_R gate + heat R-coherence | P1 |
> | 4 (roadmap) | maker-fee A/B | P4 |
>
> **Why merge old-P2 and old-P3-targets into one phase, and lead with it:** the two are
> mechanically inseparable. A wider structural stop with the *current arithmetic* target
> pushes the target farther out in price (RR is "earned" by stretching `min_r × stop`), and
> the diagnosis already proved the arithmetic target never fills (`target_hit ≈ 0`) — so
> stops-alone makes the bleed **worse**, not better. They must ship together. And targets are
> the only structural lever that moves *dollars* (bigger captured move per win); the net_R
> gate (old P1) bolted onto the arithmetic engine just halts trading (memory's own
> "calibration verdict"), so it follows structure, not precedes it.

## Why (context) — the lever analysis, re-evaluated under risk-based sizing

Live HL paper scalper bleeds because **gross move captured (~1.8–2.0 bps/trade) < round-trip fee
(5.0 bps taker, 0 paper slippage)** → fee = 2.44× gross → net −$2.24 over 284 fills. Root cause +
4-school brainstorm + red-team in memory `project_hl_r_structure_root_cause.md`.

Phase 0 removed the `$30` notional cap, so **R and dollars are now re-coupled**: `net_$ = net_R ×
risk_$`, and `net_R = (captured_bps − fee_bps) / stop_bps`. This retires the red-team's "wider
stops are an R-space mirage" caveat — that held *only* under the cap, which fixed the dollar fee at
~$0.013 regardless of stop width. With risk-based sizing a wider stop → smaller position → smaller
notional → smaller dollar fee, so **`fee_R = fee_bps/stop_bps` genuinely falls** (0.40 at a 12.5 bps
stop → 0.125 at 40 bps).

But the **scale-invariant disease survives Phase 0**: the *sign* of `net_$` is set by
`(captured_bps − fee_bps)`, and position scaling cannot flip it. The only thing that raises
`captured_bps` is a target that **actually fills at a real level**. So Phase 1 pulls both coupled
levers at once:
- **Structural Level-2 stops** → cut `fee_R` (wider denominator) and reduce stop-hunt wick-outs →
  higher win rate.
- **Reachable structural targets** → raise `captured_bps` (the dollar lever) by aiming at the next
  real level instead of an arithmetic multiple that price never reaches.

DoopieCash verbatim (`Docs/Reference/DoopieCash-Method.md`): stop at the **Level-2** structural point
(one step beyond the obvious level the crowd parks at), **target the next level**, scalp floor
**≥1:2**, enter near the range line.

**92% of live trades are `trend_continuation`**, which has no structural self-knowledge — so the
dollar fix must land **engine-side** (in the stop/target planners that every strategy flows through),
not only as a per-strategy hint. The hint path is the precision complement, not the main lever.

## The precise finding (VERIFIED against code — confirm, do not re-derive)

- **Structural levels already compute and publish.** `OnlineFeatureEngine.get_snapshot()`
  (`src/features/online.py:204-210`) writes `range_high`, `range_low`, `range_mid`,
  `range_key_upper`, `range_key_lower`, `range_span_bps`, `range_pct` into
  `hl:features:{symbol}:latest` (math in `src/features/range_levels.py`). **Warmup = 60 bars**
  (`range_min_bars`); all seven are `None` until then. **Naming gotcha:** the `RangeLevels`
  dataclass fields are `key_upper`/`key_lower`, but the published snapshot keys are
  **`range_key_upper`/`range_key_lower`** — read the snapshot keys.
- **`features["key_level"]` is NEVER written.** Repo-wide grep confirms the only writer is
  `pre_trade/context.py` (onto the `PreTradeContext`, not the feature snapshot). So
  `stop_engine.py:194` `features.get("key_level")` is always `None` → `_apply_structure_override`
  (`src/exits/stop_engine.py:180-203`) **is dead code** in the live path; every live stop is pure
  k×ATR.
- **The existing override is Level-*1*, backwards from DoopieCash.** When it *did* fire it preferred
  structure only when **tighter** than ATR (`stop_engine.py:201`) — exactly the obvious crowd stop
  Level-2 says to avoid.
- **Targets are pure arithmetic.** `target_planner.py:198-200`: `target = entry ± gross_r ×
  stop_distance`, `gross_r = min_r` (1.5 trending / 2.0 range, `:203-208`). No structural anchor
  anywhere. This is the "never at a real level" finding.
- **The strategy stop/target HINT mechanism is already wired end-to-end.** `Signal.stop_px:
  float|None` and `Signal.targets: list[float]` (`src/strategy/base.py:75-76`) →
  `publish_signal` → adapter parse → carried at `hl_risk_agent.py:309-312` → applied by
  `apply_stop_hint` / `apply_targets_hint` (`src/exits/trade_intent_hints.py:34-122`), called at
  `hl_risk_agent.py:704` (targets) and `:726-728` (stop). `onderbreking` and `abrupte_ontsnapping`
  **already emit a structural `stop_px`** (range/stutter level ± bps buffer) — the proven pattern.
- **A real tension to resolve:** `apply_targets_hint` rejects any hint whose first target is *closer*
  than the planner's arithmetic `net_target_1_px` (`trade_intent_hints.py:~110`). Left as-is, that
  **rejects reachable (closer) structural targets** — the trap re-entering through the floor. Phase 1
  resolves it by making the **planner's own** `net_target_1_px` structural (so "closer than
  arithmetic" stops being the comparison), keeping `min_net_r` as the real cost floor.
- **`v_reversal` computes the V trough and discards it.** `closes[trough_idx]`
  (`src/strategy/plugins/v_reversal.py:218`) is the exact structural invalidation; the emitted
  `Signal` carries no `stop_px`.
- **Config seams (HL-isolated).** `self.config.hyperliquid.stop_engine_config()`
  (`hl_risk_agent.py:718`) → `config/defaults.yaml` → `hyperliquid.exits.stop_engine`;
  `target_planner_config()` (`:699`) → `hyperliquid.exits.target_planner`. **NOT
  `config/hyperliquid.yaml`** (that feeds the venues `HLConfig` and silently drops extra keys — the
  Phase-0 mis-seam). `no_trade_zone_*` / `edge_vs_cost_*` knobs live in the HL risk **dict** (BOTH
  `src/risk/hl_default_risk_config.py` AND `scripts/run_hl.py` — must not drift).

## Goal

Anchor both the protective stop and the take-profit target to the **published range structure** so
that, for **every** strategy (chiefly `trend_continuation`):
1. The stop sits at **Level-2** — just beyond the relevant structural level (support below a long /
   resistance above a short), used when that is **wider** than bare k×ATR (so the Level-1 stop-hunt
   wick can't reach it), floored by `min_atr_pct`, bounded so the leverage/liq guard still holds.
2. The first target is the **next reachable structural level** (range_mid from an extreme; the next
   key level / opposite extreme once past mid), accepted only when it clears the `min_net_r` cost
   floor after fees+slippage+funding — never an arithmetic multiple that overshoots a real level.
3. `v_reversal` emits its **V-trough `stop_px` hint** (proving the wired hint path on the one setup
   with a precise invalidation).

**HL-isolated** — zero change to Polymarket or shared `config.risk.*`. The arithmetic path stays as
the warmup/structure-absent fallback (failure-safe).

## Approach (HL-isolated; describe WHAT — implementer owns the code)

**A. Structural Level-2 stop (engine-side — benefits the 92%).** Rework
`_apply_structure_override` in `src/exits/stop_engine.py` to read the **published range levels**
directly from `features` (`range_key_lower`/`range_low` for LONG, `range_key_upper`/`range_high`
for SHORT) — stop relying on the never-present `key_level`. Place the stop a buffer beyond the
chosen level (Level-2) and prefer it when it is **wider** than the bare ATR stop; keep the
`min_atr_pct` floor; never let structure make the stop *tighter* than ATR-min (tighter would
size *larger* via stop-derived sizing — the one direction that loosens risk). New knobs in
`hyperliquid.exits.stop_engine`: a `structure_anchor` toggle (default on), which level to use, and
the Level-2 buffer (reuse/rename `structure_buffer_pct`). When range levels are absent (warmup) →
pure ATR, unchanged.

**B. Reachable structural target (engine-side).** In `src/exits/target_planner.py`, when range
levels are present, set `net_target_1_px` to the **nearest structural level in the profit
direction** that clears `min_net_r` after `_cost_r` (the existing cost screen stays — it is the
≥1:2-vs-cost guard). Demote the arithmetic `min_r`/`min_r_range` to a **fallback** used only when no
structural level qualifies or during warmup. The existing TP-split ladder builds off the new `d₁ =
|net_target_1 − entry|` unchanged. New knobs in `hyperliquid.exits.target_planner`: a
`structure_target` toggle (default on); keep `min_net_r` as the real floor.

**C. `apply_targets_hint` coherence.** With (B) the planner target is already structural, so the
"first hint ≥ `net_target_1_px`" check stays coherent for hint-emitting strategies. Verify (B) did
not invert that comparison; adjust only if a reachable structural *hint* would now be wrongly
rejected.

**D. `v_reversal` V-trough stop hint.** Copy the `onderbreking`/`abrupte_ontsnapping` pattern: take
`closes[trough_idx]`, apply a bps buffer in the loss direction, set `stop_px=` on the returned
`Signal`. Tiny, isolated; `apply_stop_hint` already validates side + `min_atr_pct`.

## Re-cohere coupled state (do not skip)

- **Pre-trade context honesty.** Populate the `key_level` and `fta_zone` stubs in
  `build_context_from_signal` (`src/pre_trade/context.py:206-214`) from the **same range levels**
  (e.g. `key_level` = the side-relevant structural level, `fta_zone` = the no-trade-zone band
  `[range × 0.40, range × 0.60]` in price). This makes the persisted `PreTradeContext` structurally
  truthful and raises framework-gate completeness — it is the same data, computed once. Keep it
  additive (absent levels → existing stub).
- **Magnitude direction.** Structural stops are **wider** → under risk-based sizing the position is
  **smaller** (sized to the wider stop) → notional *shrinks*, so the Phase-0 exposure/position caps
  are not threatened. The breakage surface is **stop/target/context price assertions and e2e fill
  prices**, NOT the cap stack.
- **Cross-file fixtures.** Grep cross-file `_risk_config` / stop-plan / target-plan fixtures; the
  e2e chain `test_hl_unified_pipeline_e2e` lives in `tests/integration/`, so `make test-hl` /
  `make test-unit` will MISS it — **`make test` (full) is mandatory** before `/finish` (the Phase-0
  lesson).
- **Heat is out of scope here** — the heat R-unit mismatch (reads ~2R per trade) is deferred to
  Phase 3 (the gate brief decides it), as the program already noted. Phase 1 does not touch sizing
  or heat.

## Instrumentation / measurement (frame in DOLLARS, not just R)

- Extend `scripts/replay_edge_gate.py` (the Phase-0 instrument) to compute, per fill,
  `captured_bps`, `stop_bps`, and the **structural target distance** vs the arithmetic one. Replay is
  on *realized* fills, so it can show fee_R collapse and the closer-target geometry but **cannot**
  simulate the fill rate of never-taken structural exits — state that caveat in the header.
- The real proof is a **paper soak** post-deploy: track **target-hit rate** (the diagnosis's
  `target_hit ≈ 0`) and **gross bps captured/trade** before vs after. Exit bar is in dollars: does
  gross captured bps/trade move toward / above the **5.0 bps** realized round-trip fee, and does
  net_$/trade improve from the −$2.24-era baseline?
- Add a journal/log field for `stop_basis` (`atr` | `structure` | `strategy_hint`) and
  `target_basis` (`arithmetic` | `structure`) so the soak can attribute the change.

## TDD test cases (co-located per HL convention, `tests/unit/test_hl_*.py`)

- **Stop, LONG:** range levels present, `range_key_lower` below entry farther than k×ATR → stop at
  Level-2 (buffer beyond `range_key_lower`), `basis="structure"`, distance > ATR distance, ≥
  `min_atr_pct`. SHORT mirror off `range_key_upper`.
- **Stop floor:** a structural level *tighter* than ATR-min must NOT tighten the stop (stays at
  ATR/floor) — guards against sizing-up.
- **Stop warmup:** range levels `None` → pure ATR plan, unchanged (regression).
- **Target, structural:** entry near range low (`range_pct < 0.4`) → `net_target_1_px` =
  `range_mid` when it clears `min_net_r`; `target_basis="structure"`. When `range_mid` fails the cost
  floor → fall back to arithmetic `min_r` (or None if that also fails).
- **Target hint coherence:** a strategy target hint ≥ structural `net_target_1_px` is accepted; one
  inside the cost floor is rejected (planner target stands).
- **`v_reversal` stop hint:** a detected LONG V emits `stop_px` ≈ trough − buffer; `apply_stop_hint`
  replaces the ATR plan (`basis="strategy_hint"`); a trough closer than `min_atr_pct` is rejected and
  the ATR plan stands.
- **Polymarket regression:** Polymarket sizing/stops/targets byte-identical (track-boundary guard).
- **Context:** `key_level`/`fta_zone` populated from range levels when present; stub when absent.
- Run `make test-hl` + `make test-unit` (expect the new stop/target/context suites green) **then
  `make test` (full)** for the integration e2e + `make lint`.

## Safety & deploy

- **Behavior change is real but risk-reducing:** wider stops → smaller positions; closer targets →
  more (smaller) wins instead of stop/time-outs. It is **paper** — no real funds. Expect the trade
  *shape* to change (hold times, target hits, R distribution) — that is the point.
- **Failure-safe preserved:** every new branch falls back to the existing arithmetic/ATR path on
  missing structure or warmup; planners still return `None` (no trade) on their existing guards.
- **Deploy:** VPS `root@138.201.88.30`, `/root/AI_Trading_Bot`, `venv/`. Engine = systemd
  `hl-trading-bot` (**no docker rebuild**): `git pull` + `systemctl restart hl-trading-bot` (rides
  the ~30s lock-TTL backoff). Allow the ~60-bar (range) + ATR warmup before structural stops/targets
  fire — until then it runs the ATR fallback (expected, self-clearing). Only restart
  `hl-dashboard-api` if the replay/API surface changed. Do NOT touch shared `config/defaults.yaml`
  `risk.*`.

## Exit criteria

- Stops anchor to Level-2 range structure when wider than ATR; targets anchor to the next reachable
  structural level clearing `min_net_r`; both fall back cleanly on warmup/absent structure.
  `v_reversal` emits + the risk agent honors its V-trough stop. All HL-isolated; Polymarket
  unchanged. `make test-hl` / `make test-unit` / **`make test`** / `make lint` green.
- Replay reports `captured_bps` / `stop_bps` / structural-vs-arithmetic target distance and reproduces
  the dollar baseline.
- Post-deploy paper soak: `target_hit` rate rises off ~0; `stop_basis="structure"` fires on a
  non-trivial share of trades; gross bps captured/trade trends toward/over the 5.0 bps round-trip fee.
- Then **Phase 2** (`hl_range_reversion` plugin) — separate brief, promoted from its roadmap.

## References

- Program tracker + red-team + Phase-0 note: memory `project_hl_r_structure_root_cause.md`;
  workflow `wf_19e75427-b82`.
- Method: `Docs/Reference/DoopieCash-Method.md` (Level-2 stop §3.2; reachable next-level target §4.3;
  enter near range line §5.2; ≥1:2 scalp floor §2.3).
- Phase-0 template + gotchas: `.claude/briefs/hl-structural-r-phase0-risk-based-sizing.md`;
  `Docs/DOC-009-Lessons_Learned.md` 2026-06-17.
- Key files: `src/exits/stop_engine.py` (180-208), `src/exits/target_planner.py` (104-208),
  `src/exits/trade_intent_hints.py` (34-122), `src/strategy/plugins/v_reversal.py` (208-229),
  `src/strategy/plugins/{onderbreking,abrupte_ontsnapping}.py` (the stop_px pattern),
  `src/features/online.py` (204-210), `src/features/range_levels.py`, `src/pre_trade/context.py`
  (206-214), `src/agents/hl_risk_agent.py` (694-728), `config/defaults.yaml`
  (`hyperliquid.exits.stop_engine` 257-263, `target_planner` 277-295), `scripts/replay_edge_gate.py`.
</content>
</invoke>
