# Epic — Mechanism Edges: forced-flow strategies + the OI/basis substrate

> **What this brief adds.** A set of *mechanism-grounded* perp edges — entries positioned at a real
> forced-flow event with an identifiable losing counterparty — plus the shared feature substrate
> (`oi_delta`, `basis`) they all depend on. It is **additive** to the HTF re-basing epic
> (`hl-htf-rebasing-epic.md`): that epic attacks the keystone inequality from the *hold-length* side
> (longer hold → bigger gross move); this epic attacks it from the *mechanism* side (a forced
> counterparty → bigger AND more persistent gross move) and from the *cost* side (maker execution)
> and the *breadth* side (cross-sectional book). It is an epic: one keystone substrate phase, then
> independently-shippable strategy phases each behind its own honest-cost GO gate. Promote each phase
> to its own `/implement` brief as it comes up.

## Provenance

Distilled 2026-06-29 from two sources, deliberately opposed so the synthesis is load-bearing:

- **Kris Longmore, "More of the Disease, Faster" (Robot Wealth / Edge Alchemy).** The one question:
  *"who is losing money on the other side of this trade, and why will they keep doing it?"* Edge is a
  structural inefficiency with a constrained, non-economic, or forced counterparty — not a chart
  pattern. The critique that lands on this bot: our reversion setups are *mechanical price-level fades*
  with no named counterparty, which is why their gross edge is too thin to clear fees.
- **Robert Carver, systematicmoney.org / *Advanced Futures Trading Strategies*.** Edge lives in robust
  rules + risk discipline + **breadth** (many uncorrelated instruments, the diversification
  multiplier), not in any single clever signal; the "speed limit" (turnover × cost must stay a small
  fraction of expected return) governs everything. We have already implemented two canonical Carver
  edges — trend (`hl_ewmac`) and carry (`hl_funding_carry`) — and stopped. Breadth is untouched.

**The synthesis (the lane).** Carver is the *backbone* (slow trend + carry across many perps,
vol-sized, allocator-diversified — reliable Sharpe, the lane our data already validates via the EWMAC
GO). Longmore is the *filter* (only take reversion trades that sit on a forced-flow signature). The
two map exactly onto the two pushes already in the roadmap (HTF re-basing = Carver slow-down;
meta-label veto = Longmore filter) and tell us the missing ingredient both share: **open-interest
dynamics**, which we ingest and never use for a decision.

---

## Why (context) — read first

The keystone is one inequality, and every phase here is labelled by which side of it it attacks:

```
net edge per trade  =  gross move captured  −  round-trip cost (~12 bps: 5 taker + ~7 slippage)
```

`RESEARCH-001-Track-B-Baselines.md` BL-0 (2026-06-27) quantifies the problem: **every firing strategy
is net-negative after the 12 bps floor.** The least-bad, `hl_range_reversion`, captures `gross_r =
+0.158` but pays `cost_r = 0.205` → `net_r(exp) = −0.0471` at 46.2% win. Fees, not direction, are the
killer. The HTF epic's thesis is correct — a longer hold is the cheapest source of a bigger gross
move — and `hl_ewmac` GO @ 1d (BTC bear proxy +$236 / Sharpe +0.79; ETH OOS +$287 / Sharpe +0.98) is
the proof. But hold-length is not the *only* lever:

- **The mechanism lever (signal side, this epic's core).** A fade at a mechanical quartile level has
  no forced seller behind it, so its gross move is a weak statistical tendency. A fade at a
  *liquidation cascade* sits in front of an exchange engine dumping a position at any price — the
  overshoot is tens-to-hundreds of bps. Same hold, far fatter gross. The mechanism is the cheapest
  route over the floor that **isn't** just stretching the horizon.
- **The cost lever (under-attacked).** The 12 bps floor is ~5 bps taker + ~7 bps slippage. Reversion
  fades are natural *liquidity provision* — you rest against the move — so they are ideal **maker**
  candidates. Cutting the taker leg to a maker rebate flips the least-bad reversion setups positive
  with **no new edge**. (See `hl-structural-r-phase4-maker-fee-ab.md` — this epic gives it a strategy
  rationale and a priority.)
- **The breadth lever (untouched).** The live universe is **BTC + ETH** (`config/hyperliquid.yaml`) —
  two ~0.8-correlated majors. Carver's Sharpe comes from running the *same* rules across many
  uncorrelated instruments. A cross-sectional book over 10–20 HL perps is the highest-EV structural
  change we have not made, and it unlocks a *market-neutral* edge class (cross-sectional carry /
  momentum) that is far more fee-efficient per unit of Sharpe than directional scalping.

---

## The precise findings (VERIFIED against code 2026-06-29 — confirm, do not re-derive)

- **Open interest is ingested, registered, displayed — and consumed by no trading decision.**
  - Ingested: `src/venues/hyperliquid/normalize.py:144` (`open_interest=float(ctx["openInterest"])`
    off the `activeAssetCtx` event) → `OI` domain event (`src/domain/events.py:68`) →
    `OnlineFeatureEngine._on_oi` (`src/features/online.py:324`) writes `open_interest` into the macro
    snapshot. Registered in `src/features/registry.py:38`. Surfaced to the dashboard at
    `src/dashboard_api/services/hl/snapshot_views.py:106`.
  - **No strategy, regime classifier, or risk gate reads it for a decision.** The only non-display
    consumer is the *research* feature builder (`src/research/feature_builder.py:48,156`), and even
    there the meta-labeler **deliberately excludes it** (see below).
  - **There is no OI rate-of-change feature anywhere** (`grep oi_delta|oi_change|oi_roc` → empty). OI
    *level* is nearly useless; OI *delta* is the liquidation / forced-flow signature. This is the gap.
- **`oracle_px` is read only as a price fallback; the basis (`mark_px − oracle_px`) is computed
  nowhere.** Every `oracle_px` consumer (`hl_executor_agent.py`, `hl_risk_agent.py`,
  `hl_ta_agent.py:351`, `terminal.py`) uses it as a `mark_px or oracle_px or …` price proxy. The
  perp-vs-index dislocation is never turned into a feature or a signal. (`grep basis|premium|
  mark_minus_oracle` → empty.)
- **The meta-labeler is price-derivable by design (this is principled — engage, do not override).**
  `src/research/meta_features.py:7-10`: the secondary model may only use OHLCV-computable features
  *because the §6 GARCH robustness ensemble synthesizes price paths, not L2/trade microstructure or
  macro.* Microstructure (`l2_imbalance`/`ofi`/`spread`/`depth`) and macro (`funding_rate`/
  `open_interest`) are **deliberately excluded** so the synthetic-ensemble validation stays valid. ⇒
  Mechanism features cannot simply be bolted onto the current meta-labeler; their natural home is the
  **primary entry logic**, validated on **Track-A** archive replay (which carries OI/funding/L2). See
  "Open design question" below.
- **No cross-sectional / relative-strength book exists** (`grep cross_sectional|rank.*funding|
  long_short` → empty). The architecture is one flat snapshot per symbol; the allocator diversifies
  across *strategies on the same symbol*, not across instruments.
- **The enabling seams are already shipped (build on them, do not redo).** Per the HTF epic: the
  per-interval snapshot `hl:features:{symbol}:{interval}:latest`, `StrategyMeta.bar_interval`, the
  `timeframe_params` per-interval × per-setup overlay, the interval-aware ATR stop floor
  (`16e4ffc`), the `require_microstructure_gates` toggle for OHLC backtests, the `PipelineBacktester`
  with honest 12 bps cost, and the `@register(_META)` plugin pattern. Adding a mechanism strategy is a
  plugin + a feature computer, **zero kernel change**.

---

## Phase 0 — Substrate: `oi_delta` + `basis` features — **KEYSTONE, do first**

**Goal.** Surface the two missing primitives every mechanism strategy needs, as generic snapshot keys
computed once in the feature engine, with the live/research parity contract intact. Nothing in
Phases 1–4 can fire without this.

**Approach (WHAT — implementer owns code).**
- **`oi_delta` family.** In the OI handler (`OnlineFeatureEngine._on_oi`), maintain streaming
  open-interest change over a short and a medium window, surfaced as scale-free keys:
  `oi_delta_pct` (fractional OI change over the last *N* OI updates), `oi_roc` (per-minute rate), and
  a normalized `oi_flush_z` (current `oi_delta_pct` vs its own rolling mean/σ, so "sharp drop" is
  regime-relative not an absolute constant). OI is in *base-asset units* (`events.py:68`) — normalize
  to fractional change, never raw. Pure functions in a new `src/features/open_interest.py` mirroring
  `src/features/microstructure.py` (stateless math) + the rolling state in the engine.
- **`basis` family.** Compute `basis_bps = (mark_px − oracle_px) / oracle_px × 10_000` on every macro
  update, plus `basis_z` (rolling-normalized) so dislocation is regime-relative. Pure fn alongside the
  microstructure helpers. Fail-safe: any `None`/zero-denominator → `None`, never raise.
- **Surface generically.** Add the new keys to the snapshot in `OnlineFeatureEngine.get_snapshot` and
  to both the 1m and per-interval (`_write_htf_snapshot`) payloads, and to `src/features/registry.py`,
  so strategies read `oi_flush_z` / `basis_bps` identically at any `bar_interval`.
- **Backtest parity — the dependency to confirm first.** Track-B OHLC carries **no OI and no
  funding** (BL-0 already notes `hl_funding_carry`/`hl_ewmac` emit 0 on OHLC). So mechanism strategies
  are inherently **Track-A** (`--source archive`). **Verify the HL event archive actually captures
  `activeAssetCtx`/OI and funding events**, and that `PipelineBacktester` replays them through the OI
  handler so `oi_delta`/`basis` are populated in replay. If the archive does not capture OI, extending
  capture is a Phase-0 prerequisite — flag and fix it here, because every GO verdict downstream
  depends on it.

**TDD (co-located `tests/unit/`).**
- `oi_delta_pct` is fractional and sign-correct on a synthetic OI sequence (rise → positive, flush →
  negative); `oi_flush_z` is ~0 on flat OI and strongly negative on an injected flush.
- `basis_bps` matches a hand-computed `(mark−oracle)/oracle` and is `None` when either price is absent.
- Snapshot regression: the 1m `:latest` payload is byte-identical for symbols with no OI events
  (failure-safe — new keys default `None`); per-interval snapshot carries the new keys.
- Replay test: a recorded archive slice with OI events populates `oi_delta`/`basis` in the backtester.

**Exit criteria.** `oi_delta_*` and `basis_*` present in live + per-interval + research snapshots,
parity-tested, and populated in Track-A replay. No strategy consumes them yet (Phase 0 only makes them
*available*). Live 1m path byte-identical for the existing book.

---

## Phase 1 — Candidate A: Liquidation-flush fade — **highest conviction**

**Mechanism (counterparty).** A liquidated leveraged trader is the *maximally forced* seller: the
exchange's liquidation engine market-dumps their position at any available price. Clustered
liquidations cascade, price overshoots far past fair value, then snaps back once the forced flow
exhausts. It persists because leverage is structural on perps and the cascade mechanic is built into
the venue — the losing side is not choosing to sell, they are being closed out. This is the
text-book Longmore edge: a non-economic counterparty who will keep showing up.

**Maps to.** Have: `range_pct`, `atr` (spike), `l2_imbalance`, `ofi`, `depth_*`. **Need (Phase 0):**
`oi_flush_z` — a sharp OI **drop** concurrent with a price spike is the liquidation fingerprint
(positions are being *closed*, so OI falls as price gaps). This is what separates a real flush from an
ordinary move and from a *trend* on rising OI (new positions opening — do **not** fade that).

**Signal model (WHAT).** This is a *conditioning* of the existing reversion logic, not a new fade
geometry. On the bound HTF bar (and/or an L2-triggered fast path): detect (1) a price excursion beyond
the structural extreme (`range_pct` past 0/1 or a ≥k·ATR bar), (2) **concurrent OI flush**
(`oi_flush_z ≤ −threshold`), (3) exhaustion confirmation (`l2_imbalance`/`ofi` flipping back toward
the reversion side, depth rebuilding). Fade toward `range_mid`/VWAP with an interval-aware ATR stop
beyond the flush extreme. Absent the OI flush ⇒ **no signal** (this is the whole point — it must not
degrade into the un-conditioned `range_reversion` that already loses to fees).

**Cost-clearing gate (honest).** Cascades overshoot tens-to-hundreds of bps, so captured gross per
trade is structurally large — the best shot in this epic at clearing 12 bps. **But** entries are rare,
and you are trading *into* a fast, thin market: slippage is the risk, and maker posting (Phase 5) is
double-edged here (a resting bid can be run over by the cascade). Treat execution realism as a
first-class part of the GO test, not an afterthought.

**Validation.** Track-A archive replay only (needs OI/L2). Honest-cost multi-regime GO per the
`bf8a361` template: positive net **dollars** after 12 bps, plausible Sharpe (<~3 — reject flattery),
not net-negative in the reachable bear proxy. The relevant "regime" is the *flush population* — slice
the archive to OI-flush events and confirm the fade beats cost specifically there. Promotion gate
(RESEARCH-001 §5): DSR-implied Sharpe >1 @95% · PF ≥1.5 net of 12 bps · MC ruin ≤1%.

**TDD.** Fires only when OI-flush + excursion + exhaustion co-occur; silent on a same-magnitude move
with *rising* OI (trend, not liquidation); stop sits beyond the flush extreme; emits 0 on an OHLC feed
(no OI) — failure-safe.

**Registration.** New plugin `family="reversion"`, `bar_interval="1m"`, **registered-but-dormant** —
not in any live `strategies_enabled` / `allocator_regime_rules` until a recorded Track-A GO, exactly
like `hl_ewmac`/`hl_funding_carry`.

---

## Phase 2 — Candidate C: OI-confirmed trend (EWMAC overlay) — **cheap, pairs with Phase 0**

**Mechanism (counterparty).** A trend on **rising** OI is fresh money taking the trend side — and,
symmetrically, fresh losers on the wrong side who will be *forced to cover* (the squeeze fuel that
makes the trend persist). A trend on **falling** OI is short-covering / position-unwind that fizzles:
no new fuel, the move is just existing positions closing. EWMAC is price-only and cannot tell these
apart.

**Maps to.** Have: `hl_ewmac` (GO @ 1d). **Need (Phase 0):** `oi_roc` / `oi_delta_pct` as a trend
*quality* filter.

**Signal model (WHAT).** An overlay on the existing EWMAC forecast, not a new strategy: when the
vol-scaled forecast clears threshold, require OI to be *confirming* (rising in a long trend / a
non-collapsing OI base) before emitting; gate out or down-weight forecasts on collapsing OI. Implement
as an additional `ConditionStatus` leaf + a confidence haircut, leaving EWMAC's core untouched.

**Cost-clearing gate (honest).** This does **not** fatten gross per trade — it raises win-rate by
vetoing low-quality trend entries, lifting EWMAC's net by removing losers. Marginal but nearly free
once Phase 0 lands.

**Validation.** Re-run the EWMAC B1 GO harness (64/256, 1d, BTC bear proxy + ETH OOS) **with and
without** the OI filter; the overlay is justified only if net dollars and DSR improve out-of-sample.
If it does not beat plain EWMAC, drop it — do not ship complexity for its own sake.

**TDD.** Identical EWMAC signals when OI is flat/confirming; suppressed long entry on collapsing OI;
no change on an OHLC feed (OI absent → overlay is a no-op, EWMAC unchanged).

---

## Phase 3 — Candidate B: Funding-extreme crowding fade

**Mechanism (counterparty).** Extreme funding marks a *crowded, over-leveraged directional book*
paying through the nose to hold. The crowd is the constrained counterparty: stretched, paying to
stay, and vulnerable to a violent unwind the other way. Distinct from `hl_funding_carry` — that
**accrues** the funding (carry family, holds the paid side for the cash flow); this is a **price**
bet on the squeeze/unwind (reversion family, sized for a price move, shorter hold). They can agree on
direction (both short into positive funding) but differ in entry trigger and exit, so they are
separate sleeves — note the overlap honestly so the allocator does not double-count the bet.

**Maps to.** Have: `funding_rate`, `predicted_funding_rate` (B2 feed). **Need (Phase 0):**
`oi_delta`/level to confirm the crowd is real (extreme funding **and** elevated/rising OI = genuine
crowding; extreme funding on thin OI is noise).

**Signal model (WHAT).** When `|funding|` (or predicted funding) is in its top tail **and** OI
confirms crowding **and** price is stretched (distance-in-ATR from VWAP/EMA, `range_pct` near an
extreme), fade the crowded side toward the mean with an ATR stop. Cost-clearing gate first: only fire
when the expected snapback distance plausibly exceeds the 12 bps round trip.

**Cost-clearing gate (honest).** Funding extremes are infrequent; the snapback can be large (squeezes
are violent). Medium frequency, medium-large gross. Decent shot, fewer trades than A.

**Validation.** Track-A replay (needs funding + OI). Slice to the extreme-funding population; confirm
the fade beats cost there. Same GO + promotion gate as A.

**Registration.** `family="reversion"`, dormant-until-GO.

---

## Phase 4 — Candidate E: Basis dislocation — **timing filter, not a standalone**

**Mechanism (counterparty).** Aggressive takers shove the perp `mark` off the index `oracle`; arbs
and the funding tether pull it back. The dislocation is real but small and snaps in seconds on a
liquid venue.

**Maps to.** Have: `mark_px`, `oracle_px`. **Need (Phase 0):** `basis_bps` / `basis_z`.

**Honest verdict.** As a standalone taker strategy the basis is almost certainly **too thin to clear
12 bps** on BTC/ETH — do not build it as its own plugin first. Its value is as a **confirmation gate**
for Phases 1 and 3: a fade is higher-conviction when the basis confirms the perp is dislocated from
fair value (you are fading the takers who pushed mark away from oracle). Wire `basis_z` as an optional
`ConditionStatus` leaf on A/B and measure whether it lifts their net before considering it standalone.

**Exit criteria.** `basis_z` available as an A/B entry-confirmation leaf with a measured net-of-cost
contribution. Standalone basis strategy only if a future higher-volatility or less-liquid symbol set
shows dislocations that clear cost.

---

## Phase 5 — Maker-side execution (the cost lever) — **runs in parallel, no new edge needed**

**Goal.** Attack the *other* half of the inequality. The 12 bps floor is ~5 bps taker + ~7 bps
slippage; posting maker (resting limit, rebate/lower fee) can cut the fee leg dramatically and flip
already-built-but-net-negative reversion setups positive **without finding any new edge.**

**Why it pairs with this epic.** Reversion fades (existing `range_reversion`/`mean_reversion`, and new
A/B) are natural liquidity provision — you *want* to be the resting bid the move comes to. The
exception is Phase 1's cascade fade, where a resting order can be run over; maker vs taker must be
decided per-strategy by the A/B, not globally.

**Approach (WHAT).** Extend the executor's order intent with a maker/taker policy per setup; model
maker fills honestly in `PipelineBacktester` (post-only fill probability + adverse-selection cost, not
a free rebate); A/B maker vs taker on the reversion sleeve over Track-A archive. This is the existing
`hl-structural-r-phase4-maker-fee-ab.md` — this epic raises its priority and scopes it to the
reversion + mechanism sleeves.

**Exit criteria.** A recorded maker-vs-taker net-of-cost A/B per reversion setup; maker policy bound
where it wins, taker retained where post-only fill risk dominates (Phase 1).

---

## Phase 6 — Candidate D: Cross-sectional carry / momentum book (breadth — Carver's engine)

> The biggest structural EV in this epic, and the most infrastructure. Its own sub-epic; sequenced
> last because it depends on multi-symbol plumbing the bot does not have, **not** because it is
> lowest-value. If a cross-sectional book is already parked somewhere, this is the argument to un-park
> it.

**Mechanism (counterparty).** Cross-sectional carry harvests the funding paid by the *crowded longs in
the hottest perps* — long the top-quartile-paid names, short the bottom — as a **market-neutral**
book. Cross-sectional momentum is the same shape on trend. The counterparty is the crowd chasing the
hot names; the structure is that crowding is dispersed across the universe, so ranking and going
neutral harvests it while cancelling crypto beta.

**Why it is the highest-EV structural move.** Carver's Sharpe is the *diversification multiplier* — N
uncorrelated instruments, not a cleverer signal. We run **2** correlated majors. The cost-clearing
logic is different from every other phase: not a fat gross per trade, but **low turnover × many small
uncorrelated edges = high Sharpe at low fee drag**, plus removal of directional beta. This is the
literal AFTS thesis and we have left it entirely on the table.

**Maps to.** Have: per-symbol `funding_rate`, EWMAC forecast, vol-sizing. **Need:** (1) expand the HL
universe beyond BTC/ETH (10–20 liquid perps) in `config/hyperliquid.yaml` + the data pipeline; (2) a
cross-sectional ranking layer that reads all symbols' snapshots and forms a long/short book; (3)
portfolio construction (rank → weights → vol-target → diversification multiplier) above the
per-symbol strategy layer; (4) the allocator extended to govern a cross-sectional sleeve. This is a
new layer, not a plugin.

**Cost-clearing gate (honest).** Rebalance slowly (the speed limit — turnover is the enemy);
fee-efficiency comes from low turnover and breadth, not per-trade gross. Validate the *book* Sharpe
net of cost, not individual legs.

**Sequencing.** Own sub-epic: universe expansion → multi-symbol feature parity → ranking/portfolio
layer → harness extension for cross-sectional backtest → paper soak. Gate each step.

---

## Open design question — a mechanism-aware meta-labeler (decide, do not assume)

The meta-labeler is **price-derivable by design** (`meta_features.py:7-10`) so the §6 GARCH ensemble
can validate it on synthetic price paths. Mechanism features (`oi_delta`, `funding`, `basis`, L2) are
deliberately excluded. Two honest options — this is a research-leadership call, flagged not pre-decided:

1. **Keep the meta-labeler price-only; put mechanism in the primary entry logic (recommended
   default).** Phases 1–4 gate the *primary* signal on mechanism features and validate on Track-A
   archive replay (which has OI/funding/L2) under CPCV — no conflict with the price-only ensemble. The
   meta-label veto then operates on top, price-only, as today. Cleanest; preserves the validation
   methodology intact.
2. **Build a Track-A mechanism-aware meta-labeler (bigger).** A second meta-labeler that *may* use
   OI/funding/basis, validated **without** the price-only GARCH ensemble — relying on CPCV + Track-A
   archive replay alone, or on a microstructure-aware synthetic ensemble (synthesize OI/funding paths,
   materially harder). Only worth it if Option 1's primary-logic gating proves insufficient and the
   mechanism signal is strong enough to justify a parallel validation track.

**Recommendation:** ship Option 1 with Phases 1–4; revisit Option 2 only if a mechanism edge is real
on Track-A but the price-only veto keeps killing it. Do not silently widen `META_FEATURE_NAMES` — that
breaks the ensemble's validity contract.

---

## Sequencing & gates

```
Phase 0 (oi_delta + basis substrate) ──► Phase 1 (A: liquidation fade)  ─┐
        KEYSTONE                     ├─► Phase 2 (C: OI-trend overlay)   ├─► Track-A GO gate ─► paper soak ─► allocator
                                     ├─► Phase 3 (B: funding crowding)   │
                                     └─► Phase 4 (E: basis filter on A/B)┘

Phase 5 (maker execution) ── runs in parallel from the start (cost side, independent of Phase 0)
Phase 6 (D: cross-sectional book) ── own sub-epic, after 0–5 prove the per-symbol mechanism edges
```

Each arrow is a gate: do not deploy a phase until its **Track-A honest-cost multi-regime GO** is
recorded (DSR-implied Sharpe >1 @95% · PF ≥1.5 net of 12 bps · MC ruin ≤1%) and logged in `DOC-004`.
A phase is allowed to NO-GO — record the verdict + evidence and prune the candidate, exactly as
`hl_trend_continuation` was paused (`ec173e7`).

## Cross-cutting rules (every phase)

- **HL-isolated.** No `contracts` import, no Polymarket/shared `config.risk.*` change. Regression-guard
  Polymarket + the live 1m book on every phase.
- **Both config homes.** Any HL risk/strategy knob → `src/risk/hl_default_risk_config.py` **and**
  `scripts/run_hl.py` (must not drift). `timeframe_params` rows ride the strategy config. New universe
  symbols → `config/hyperliquid.yaml`.
- **Mechanism strategies are Track-A.** OHLC (Track-B) has no OI/funding/L2, so these strategies emit
  0 there (failure-safe, expected). Their GO evidence comes from `--source archive` replay only.
- **Research isolation (RESEARCH-001 §9).** `src/research/` is never imported by live code; the shared
  `src/features/*` parity contract holds — the new `oi_delta`/`basis` computers are pure feature fns
  called identically by the live engine and the research builder. Do **not** widen
  `META_FEATURE_NAMES` (see Open design question).
- **Dormant-until-GO.** Every new strategy registers with `bar_interval="1m"` and is **not** in any
  live `strategies_enabled` / `allocator_regime_rules` until a recorded GO + winning interval — the
  `hl_ewmac` / `hl_funding_carry` precedent.
- **Honest cost = 12 bps round trip** in every backtest; all backtest trades `variant=bt_*`, never
  mixed with `variant='live'`. **Failure-safe:** any absent feature → the existing path; no new way to
  bypass risk/breakers.
- **Validation gate language and `make test` discipline** per `hl-htf-rebasing-epic.md` and CLAUDE.md
  §Verification — `make test-hl` + `make lint` per loop, `make test` before any `/finish`, retries 0,
  stop on red.

## References

- **Source ideas:** Longmore, "More of the Disease, Faster"
  (`edgealchemy.robotwealth.com/p/more-of-the-disease-faster`); Carver, systematicmoney.org +
  *Advanced Futures Trading Strategies* (`pysystemtrade`, qoppac.blogspot.com).
- **Companion epic:** `.claude/briefs/hl-htf-rebasing-epic.md` (hold-length lever; EWMAC + funding
  carry already built here). **Cost lever:** `.claude/briefs/hl-structural-r-phase4-maker-fee-ab.md`.
- **Keystone evidence:** `Docs/Research_Specs/RESEARCH-001-Track-B-Baselines.md` (BL-0/BL-1);
  `Docs/Research_Specs/RESEARCH-001-meta-labeling-research-factory.md` (promotion gate, parity, §6
  ensemble, §9 isolation).
- **Key files:** `src/features/online.py` (OI handler `_on_oi`, snapshot + per-interval writers — add
  `oi_delta`/`basis`); `src/features/microstructure.py` (pure-fn style to mirror in new
  `open_interest.py`); `src/features/registry.py` (feature-name registry); `src/domain/events.py:57-71`
  (OI/funding/mark/oracle shapes); `src/venues/hyperliquid/normalize.py:144` (OI ingest — confirm
  archive capture); `src/research/meta_features.py:7-10` (the price-only exclusion — do not override);
  `src/strategy/base.py` (`BaseStrategy.on_bar`, `Signal`, `ConditionStatus`, `imbalance_confirms`);
  `src/strategy/plugins/ewmac.py` + `funding_carry.py` (the dormant-until-GO + cost-clearing-gate
  pattern to copy); `src/backtest/pipeline_backtester.py` + `scripts/run_backtest.py` (Track-A replay +
  funding/OI extension); `config/hyperliquid.yaml` (universe — BTC/ETH today).
- **Memory:** `project_doopiecash_structural_features`, `project_backtest_harness_epic`,
  `project_north_star_ai_allocator`.

---

## Provenance note (for the daily log / Dave)

This brief is the distillation step Longmore says the machine can't do for you — the mechanism
hypotheses (who is forced, why they persist) are named by hand; the LLM's role here is the engineering
substrate and the harness wiring, and the *verification* (does each edge clear 12 bps on Track-A) is
owned by the harness, not by this document. No edge is claimed proven; every phase is a hypothesis
with a written GO gate.
