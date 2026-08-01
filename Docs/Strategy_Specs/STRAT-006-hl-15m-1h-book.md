# STRAT-006: HL 15m/1h Middle Book — Design Spec

**Status:** DRAFT — awaiting Dave's sign-off. C4 (implementation) is Blocked-By this sign-off.
**Story:** Net-Edge Reset Phase C, story 259 (C3). **Date:** 2026-07-31.
**Track:** Hyperliquid only. This is a design spec — WHAT, not HOW. No file paths, class names,
or signatures appear below; C4's implementer owns those.

## Why the middle book exists

The live HL book today runs two clocks: 1m (parked/pruned setups) and 1d (`hl_range_reversion`,
`hl_ewmac` — the only two active setups). Both clocks are structurally wrong for reaching a
verdict quickly:

1. **1m is arithmetically dead.** At a ~12 bps honest round-trip cost, a 1m ATR-scaled stop sits
   far too tight — `fee_in_R` routinely exceeds 0.5–0.6, meaning fees alone eat more than half a
   unit of risk before the trade has a chance to work. This is why the 1m book was pruned.
2. **1d cannot reach a verdict in any reasonable soak.** The live roster's daily cadence produces
   ~1.75 trades/day book-wide — a DSR-power floor at that cadence needs hundreds of trades
   (`research/sample_sufficiency.py`: 1d ≈ 332 trades), which takes the better part of a year to
   accumulate live. Sample size, not directional skill, is the blocker.

The 15m/1h middle book exists to sit between those two failure modes: a bar interval wide enough
that a fee-honest stop (60–200 bps) is a *normal* stop rather than a squeeze, but frequent enough
that a verdict is reachable in weeks, not years.

Two constraints gate everything below:

- **Stop floor 60–200 bps.** At `edge_vs_cost_round_trip_bps = 12.0` (the live honest round-trip
  cost), a 60 bps stop is `fee_in_R = 12/60 = 0.20` — the worst-case ceiling this book will run
  at. See the Fee Arithmetic block below; both candidate specs restate the identical arithmetic.
- **Combined frequency ≥5 trades/day**, estimated from real HL bar history (not reasoned about) —
  see the Frequency section below.

## Fee arithmetic (canonical — both candidate specs restate this identically)

```
min_stop_bps        = 60                      # the floor this book must clear
fee_in_R(stop_bps)  = 12.0 / stop_bps          # 12.0 = edge_vs_cost_round_trip_bps
fee_in_R(60)        = 12.0 / 60  = 0.20        # worst case ceiling
fee_in_R(200)       = 12.0 / 200 = 0.06        # best case within the stated range

assert stop_bps >= 60 implies fee_in_R <= 0.20
```

This must agree with C1's guard: `fee_floor_stop_mult (5.0) × edge_vs_cost_round_trip_bps (12.0)
= 60 bps`. **It does agree** — both arrive at the same 60 bps floor from the same 12.0 bps cost
input. Nothing in this design changes `edge_vs_cost_round_trip_bps`; it only requires that both
candidates' stops respect the floor it implies.

## `stop_params_by_interval` — floor must be raised (out of scope to change here)

Today's live table (`risk/hl_default_risk_config.py`):

| Interval | Today's `min_atr_pct` floor | In bps | Clears 60 bps floor? |
|---|---:|---:|:---:|
| 15m | 0.0020 | 20 bps | **NO** |
| 1h  | 0.0050 | 50 bps | **NO** |

**Both are below the 60 bps floor this book requires and both must be raised to `min_atr_pct >=
0.0065` (65 bps — see the margin note below) before either candidate can go live.** This spec
states the requirement; it does NOT change the config — that is explicitly C4's job (Out of scope
section, and the brief's "Files to modify" carve-out). Shipping this book with the config
unchanged would silently let the risk agent's ATR floor undercut the fee-floor guard on the
tightest bars.

**Why 0.0065 and not 0.0060 (the bare minimum).** Two different numbers live here and must not be
conflated: **60 bps is what the C1 guard REQUIRES**, and **65 bps is the config floor this spec
asks C4 to SET** in order to clear that requirement with margin. The guard compares with a strict
`<` (`strategy/fee_floor.py`), so a floor of exactly 0.0060 clears `fee_floor_stop_mult (5.0) x
edge_vs_cost_round_trip_bps (12.0) = 60 bps` by **exactly 0.0 bps**. Any upward revision of the
honest round-trip cost — 12.0 → 12.5 bps, well inside the range a venue fee or spread change
could produce — lifts the requirement to 62.5 bps and turns `make test-hl` RED for every 15m/1h
setup at once, with no warning beforehand. 0.0065 keeps `fee_in_R = 12/65 = 0.185` inside the
≤ 0.20 ceiling while absorbing a cost revision up to 13.0 bps. Sizing a config knob to land
exactly on a test threshold is a latent red build, not a tight design.

## How the candidates divide the regime space

The book is two candidates, deliberately covering **different regimes** so they are not one bet
wearing two names:

| Candidate | Spec | Regime | Interval(s) | Side | Family (`allocator/families.py`) |
|---|---|---|---|---|---|
| 1 | [STRAT-007](STRAT-007-hl-sr-range-reversion-15m-1h.md) | RANGE | 15m + 1h | LONG + SHORT | `reversion` |
| 2 | [STRAT-008](STRAT-008-hl-trend-pullback-continuation-1h.md) | TRENDING | 1h only | LONG + SHORT | `momentum` (proposed) |

**Regime clock coherence.** Both candidates read the SAME live regime feed as the rest of the
book: `regime_adx_key = "adx_15m"` (`strategy/hl_default_regime_config.py`) — this is true
regardless of a candidate's OWN bar interval (a 1h-clocked strategy still gates on the 15m-derived
ADX regime label, exactly as today's 1d-clocked `hl_range_reversion`/`hl_ewmac` do). Neither
candidate introduces a third clock. This keeps the three-clock lesson
(`project_hl_volatile_gate_counterfactual`: a 1m VOLATILE gate overriding a 15m/1h setup was
tested and kept — the counterfactual added net-of-fee losers) intact: both candidates stay
vetoed under `volatile_regime_mode="veto"` exactly like the live book today. Neither spec asks
for a VOLATILE carve-out.

**Allocator family correlation — flagged, not hidden:**

- STRAT-007 (Range Reversion 15m/1h) shares the `reversion` family with the existing 1d
  `hl_range_reversion`. **This is intentional** — it is literally the same structural fade logic
  rebased to a faster clock, so the correlation is real and the shared `allocator_max_family_heat_R`
  cap (2.0 R) is the correct throttle. Practical effect: a concurrent 1d + 15m/1h range-reversion
  fire on the same symbol now shares one 2.0 R budget instead of each having its own — Dave should
  be aware this halves the effective per-instance capacity of the reversion family versus today.
- STRAT-008 (Trend Pullback 1h) is proposed as its OWN `momentum` family — reviving the tag
  vacated by `hl_trend_continuation` (PAUSED) and `hl_breakout` (DORMANT), neither of which is in
  `allocator_regime_rules` today, so no double-counting occurs at sign-off time. **Residual risk to
  flag explicitly:** STRAT-008 and the live `hl_ewmac` (family `trend`) are BOTH directional
  trend bets on the same underlying, just at different time horizons (1h pullback-continuation vs
  1d systematic EWMAC crossover) and in different families — so the allocator will NOT cap them
  together even though they can co-fire in the same direction during a strong trend. This is a
  genuine open question for Dave's sign-off, not a settled design decision: an alternative is
  folding STRAT-008 into the `trend` family alongside `hl_ewmac` so they DO share a heat cap. This
  spec recommends the separate `momentum` tag (the two setups differ enough in horizon and entry
  logic that treating them as fully correlated seems too conservative) but does not treat the
  question as closed.

**Concurrency ceiling — and the roster-count correction.** `allocator_max_concurrent_strategies
= 4`; the live roster is 2 (`hl_range_reversion`, `hl_ewmac`).

An earlier draft of this spec said "adding both new candidates brings the roster to exactly 4."
**That is wrong whenever STRAT-007 runs on both of its clocks.** `StrategyMeta.bar_interval` is a
single value validated against `KNOWN_BAR_INTERVALS` (`strategy/meta.py`) — one registered setup
declares exactly ONE interval. STRAT-007 at 15m *and* 1h is therefore **two** registered
setup_ids, not one, so the full book is:

| Deployment | New setup_ids | Total roster |
|---|---:|---:|
| STRAT-007 at one clock + STRAT-008 | 2 | 4 |
| STRAT-007 at both clocks + STRAT-008 | 3 | **5** |

Five is not a hard breach: the knob gates **concurrently-open distinct setups**, not roster size
(`hl_risk_agent._check_heat` → "a NEW distinct setup is rejected once the book already holds
`allocator_max_concurrent_strategies` distinct setups"). The practical effect is that under load
the fifth setup to signal is simply rejected — silently, from the strategy author's point of
view. This spec does NOT change the knob (out of scope); it is flagged so the interval decision
below is made with the concurrency cost visible.

## Combined frequency — estimated from real HL bar history

Full method, exact commands, and raw output:
[`data/research/reports/2026-07-31-15m-1h-frequency-estimate.md`](../../data/research/reports/2026-07-31-15m-1h-frequency-estimate.md).
Reproduce via `scripts/estimate_setup_frequency.py` (real HL bars via `src/backtest/hl_source.py`
— not `yahoo_source`, not synthetic).

| Candidate | Interval(s) | Symbols | Gate passes/day (upper bound) |
|---|---|---|---:|
| STRAT-007 Range Reversion | 15m | BTC+ETH | 12.054 |
| STRAT-007 Range Reversion | 1h  | BTC+ETH | 2.039 |
| STRAT-008 Trend Pullback | 1h | BTC+ETH | 3.045 |

**These are gate-pass upper bounds, not trade counts, and they are NOT additive across a
deployment you have not chosen yet.** The book total depends entirely on the STRAT-007 interval
decision above. Applying the report's own ~30% `l2_imbalance` confirmation haircut to each
option:

| Deployment | Roster | Raw/day | At ~30% confirm | ≥5/day AC |
|---|---:|---:|---:|---|
| STRAT-007 **both** clocks + STRAT-008 | 5 | 17.14 | **5.14** | scrapes the floor |
| STRAT-007 **15m only** + STRAT-008 | 4 | 15.10 | **4.53** | **FAILS** |
| STRAT-007 **1h only** + STRAT-008 | 4 | 5.08 | **1.53** | **FAILS badly** |

**So the ≥5/day AC is met only on the raw upper bound, and only the both-clocks deployment
survives a realistic confirmation haircut — at 5.14/day, i.e. at the floor, not above it.** The
earlier "MET (17.14), comfortably above the floor" reading was too generous: it summed a
deployment (STRAT-007 on two clocks) that the concurrency note above had simultaneously assumed
away. This is the single most important thing to settle at sign-off — it decides whether the
middle book clears its own reason for existing.

The gate proxies omit the live `l2_imbalance` confirmation and the live `adx_15m` regime feed
(neither is available from OHLC-only history), so every raw number is an UPPER BOUND, never a
lower one. **Frequency is not edge** — a candidate that only clears 5/day by loosening its
gate has bought frequency with selectivity, which is how the 1m book died. Neither candidate here
was loosened to hit the floor; both restate the SAME numeric gate thresholds the live 1d
`hl_range_reversion` and the standing regime classifier already use.

## Trap-review — book-level

The four traps named in the brief are addressed per-candidate in STRAT-007 §Trap Review and
STRAT-008 §Trap Review. At the book level:

- **(c) compression/coil detector allocator-gated into the wrong regime** — neither candidate is a
  compression detector. STRAT-007 gates on a structural range-extreme percentile (a RANGE-native
  condition, verified against RANGE-labeled bars by construction of the regime filter it shares
  with the live `hl_range_reversion`). STRAT-008 gates on ADX trend strength + EMA slope (a
  TRENDING-native condition). Neither uses an ATR-compression proxy, which is precisely the
  `hl_breakout` failure mode (compression fires in RANGING more than TRENDING; see
  `risk/hl_default_risk_config.py`'s WI-5 comment: ~24-27% of ALL bars, ~30% in RANGING vs
  ~18-20% in the TRENDING regime it was permitted in).
- **(d) a real short leg** — both candidates are symmetric LONG/SHORT by construction (range fade
  works both directions at both extremes; trend pullback-continuation mirrors long/short around
  its EMA structure). See each spec's Trap Review for the mechanical detail.

## Notes / limitations

- This is gate-pass frequency, not an edge claim. E1 (story 264) owns the edge verdict, gated on
  the Phase D harness repair.
- `stop_params_by_interval` is not changed here (C4's job) — see the floor table above.
- `allocator_max_concurrent_strategies` is not changed here — see the concurrency note above.
- No strategy implementation code accompanies this spec. C4 is Blocked-By Dave's sign-off on
  STRAT-006/007/008.
