# STRAT-008: Trend Pullback-Continuation — 1h

**Status:** DRAFT — awaiting Dave's sign-off. Part of the book at
[STRAT-006](STRAT-006-hl-15m-1h-book.md). **Story:** Net-Edge Reset Phase C, story 259 (C3).
**Track:** Hyperliquid only. WHAT, not HOW — no file paths, class names, or signatures below.

## What this is

A structure-aware trend-continuation sleeve at 1h, deliberately designed to avoid the two failure
modes that sank the parked `hl_trend_continuation`: it is NOT a fresh-breakout chase (it requires
a pullback first), and it is NOT long-only. `hl_trend_continuation`'s own re-test at 15m/1h (see
DOC-004 [2026-06-20] "Go/No-Go verdict: NO-GO") was net-positive in the bull window it was tested
in (15m BTC +$2212 Sharpe 4.16, 15m ETH +$2361 Sharpe 4.73, net-of-12bps) but FAILED the
regime-robustness bar: Sharpe 4-5 at 15m / 12-17 at 1h is well above the plausible <~3 band
(directional flattery from a one-sided bull sample), and the only reachable bear proxy (1d ETH
2022) was net-negative. That candidate was long-only and entered on raw momentum with no pullback
anchor — bought tops. This candidate is a different entry model, not a re-test of the same one.

## Entry condition (WHAT)

1. **Regime:** TRENDING only, read from the live `regime_adx_key` (`adx_15m`) — the same regime
   feed the whole book reads, regardless of this candidate's own 1h clock.
2. **Trend direction:** a fast/slow moving-average relationship establishes the trend direction
   (fast above slow = uptrend eligible for LONG; fast below slow = downtrend eligible for SHORT).
3. **Pullback anchor (the structural fix):** price must have pulled back TO (or through) the fast
   moving average within a short recent lookback window, THEN closed back beyond it in the trend
   direction on the current bar. This is the entry's structural anchor — it requires a pullback
   AND a reclaim, not a fresh high/low breakout. A bar that simply continues without ever
   returning to the fast average does NOT qualify, by design — that is exactly the "bought the
   top" shape this candidate exists to avoid.
4. **Direction confirmation:** the live order-book imbalance must confirm the entry direction
   before entry (strictly beyond a minimum threshold), same fail-safe contract as the rest of the
   book — missing data blocks entry, never defaults to permissive.
5. **Volatility lockout:** the standing mandatory volatility lockout, checked first, unchanged.

LONG and SHORT use mirrored logic around the fast moving average — see Trap Review (d).

## Stop construction (WHAT)

ATR-scaled stop, interval-aware floor applied (this candidate does not need a structural-level
stop hint the way the reversion candidate does — its structural anchor is on the ENTRY side, not
the stop side). The interval-aware ATR floor governs at 60 bps minimum once the config change
below lands (out of scope here — C4's job).

## TP ladder + runner policy (WHAT)

**Runner-heavy, NOT a fast-bank ladder.** This is the direct guard against the skew-book finding
(tighter TPs LOWER gross for a trend candidate): a trend-continuation entry's edge comes from
capturing the tail of a sustained move, which a fast-bank ladder chokes before it develops. The
live book's existing `trend` shape (a small first bank, most of the position left running,
management-profile convention 30/30/40 or similarly runner-weighted) is the correct template —
**do NOT spec a 40/40/20 fast-bank ladder onto this candidate.** The runner rides a trailing exit
once the priced rungs are filled, same convention as the live book's runner-trail policy.

## Regime gates (WHAT)

- Reads `regime_adx_key` (`adx_15m`) — same clock as the whole book (see STRAT-006).
- Valid regime: TRENDING only. No VOLATILE carve-out (the standing veto stays in force).
- Mandatory volatility lockout, checked first, unchanged.

## Symbols

BTC, ETH — the only two live-configured HL symbols.

## Fee arithmetic block

```
min_stop_bps        = 60
fee_in_R(stop_bps)  = 12.0 / stop_bps          # 12.0 = edge_vs_cost_round_trip_bps
fee_in_R(60)        = 0.20
fee_in_R(200)       = 0.06

assert stop_bps >= 60 implies fee_in_R <= 0.20
```

Agrees with C1's guard: `fee_floor_stop_mult (5.0) × edge_vs_cost_round_trip_bps (12.0) = 60 bps`.

## `stop_params_by_interval` floor this candidate requires

| Interval | Today's floor | Required floor | Raised? |
|---|---:|---:|:---:|
| 1h | 50 bps (`min_atr_pct=0.0050`) | **65 bps** (`min_atr_pct>=0.0065`) | **NOT YET — C4's job** |

**Why 0.0065 and not 0.0060 (the bare minimum).** The C1 guard compares with a strict `<` (`strategy/fee_floor.py`), so a floor of exactly 0.0060 clears `fee_floor_stop_mult (5.0) x edge_vs_cost_round_trip_bps (12.0) = 60 bps` by **exactly 0.0 bps**. Any upward revision of the honest round-trip cost — 12.0 -> 12.5 bps, well inside the range a venue fee or spread change could produce — lifts the requirement to 62.5 bps and turns `make test-hl` RED for every 15m/1h setup at once, with no warning beforehand. 0.0065 (65 bps) keeps `fee_in_R = 12/65 = 0.185` inside the <= 0.20 ceiling while absorbing a cost revision up to 13.0 bps. Sizing a config knob to land exactly on a test threshold is a latent red build, not a tight design.


This candidate's only interval is below the floor today. This spec states the requirement; it
does not change the config (out of scope). (This candidate is 1h-only — see "Why 1h, not 15m"
below — so the 15m row does not apply to it.)

## Why 1h, not 15m

Unlike the reversion candidate, this candidate is proposed at 1h ONLY, not 15m+1h. A
pullback-then-reclaim structure needs enough bar-to-bar signal-to-noise for "pulled back to the
fast average" to mean something; at 15m the fast-average distance is thin enough that ordinary
1m-scale noise would satisfy the pullback condition on nearly every bar, degrading the structural
anchor back toward the thing this candidate exists to avoid (an almost-always-true gate is not
meaningfully different from no gate). 1h gives the moving-average relationship room to mean
something. This is a design choice for Dave's sign-off, not a hard constraint — C4 could revisit
a 15m variant later with its own frequency/quality read if the 1h version proves out.

## Expected frequency

**3.045 trades/day** (1h, BTC+ETH combined), estimated from real HL bar history
(`scripts/estimate_setup_frequency.py --candidate trend_pullback`). Full method and raw output:
[`data/research/reports/2026-07-31-15m-1h-frequency-estimate.md`](../../data/research/reports/2026-07-31-15m-1h-frequency-estimate.md).
This is a gate-pass upper bound (the estimator omits the live `l2_imbalance` confirmation gate
above — see the report's Limitations section); it is not an edge claim.

## Trap review

- **(a) No structure-blind trend-chasing.** This is the trap this candidate exists to fix. The
  pullback-then-reclaim anchor (Entry condition §3) is a direct structural requirement, not an
  incidental filter — a bar that continues without ever pulling back to the fast average cannot
  pass. `hl_trend_continuation`'s failure was long-only raw-momentum chasing (bought tops); this
  candidate requires a pullback AND is bidirectional (see (d)).
- **(b) Runner policy consistent with the skew-book finding.** Directly addressed in the TP
  ladder section above: a runner-heavy ladder (NOT 40/40/20 fast-bank) is specified precisely
  because this IS a trend candidate, where the finding applies.
- **(c) Not a compression/coil detector allocator-gated into the wrong regime.** This candidate
  gates on ADX trend strength + moving-average slope, read only when the regime classifier has
  already labeled TRENDING via `adx_15m` — not an ATR-compression proxy, so it cannot inherit
  `hl_breakout`'s regime-mismatch failure (compression firing more in RANGING than in the
  TRENDING regime it was permitted in). The entry condition and the regime label it is gated on
  describe the same structural property (a sustained directional move), so there is no
  regime-mismatch seam here either.
- **(d) A real short leg.** Symmetric by construction: LONG requires an uptrend + pullback-to +
  reclaim-above the fast average; SHORT requires a downtrend + pullback-to + reclaim-below the
  fast average — mirrored logic, not a LONG-only strategy with a SHORT bolted on as an
  afterthought. This directly answers the "structural book lacked a short leg until EWMAC" gap
  the brief names — this candidate has one from the start.

## Allocator family (proposed, open question — see STRAT-006)

`momentum` (proposed) — revives the tag vacated by PAUSED `hl_trend_continuation` and DORMANT
`hl_breakout`. Flagged residual correlation with the live `trend`-family `hl_ewmac` (both
directional trend bets, different horizons) is an open question for Dave's sign-off — see
STRAT-006 "Allocator family correlation" for the full discussion and the alternative (folding
this candidate into the `trend` family instead).
