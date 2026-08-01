# STRAT-007: S/R Range Reversion — 15m/1h

**Status:** DRAFT — awaiting Dave's sign-off. Part of the book at
[STRAT-006](STRAT-006-hl-15m-1h-book.md). **Story:** Net-Edge Reset Phase C, story 259 (C3).
**Track:** Hyperliquid only. WHAT, not HOW — no file paths, class names, or signatures below.

## What this is

The DoopieCash structural-range-extreme fade — the SAME entry model as the live 1d
`hl_range_reversion` (the only setup with a validated net-positive read: Sharpe 2.78 BTC / 2.40
ETH OOS at 1d) — re-based to the 15m and 1h clocks. The underlying structural logic (fade a range
extreme back toward the range mid) does not depend on the bar's duration; what changes is only
whether the resulting stop distance clears the 60 bps fee floor at the faster clock. It does (see
Fee Arithmetic below), which is exactly why this candidate is proposed rather than a different
entry model.

## Entry condition (WHAT)

1. **Regime:** RANGE only, read from the live `regime_adx_key` (`adx_15m`) — the same regime feed
   the whole book reads, regardless of this candidate's own 15m/1h clock.
2. **Structural extreme:** a rolling-window structural range percentile
   (`(price − range_low) / (range_high − range_low)`, the same DoopieCash "5 levels" concept the
   live 1d setup already uses) at or beyond an asymmetric extreme:
   - LONG when the percentile is at or below the bottom 20% of the range.
   - SHORT when the percentile is at or above the top 80% of the range.
   The rolling window should scale with the interval so it still describes roughly the same
   amount of structural history the live 1d setup's window describes (C4's calibration call —
   this spec states the intent, not the exact bar count).
3. **Falling-knife confirmation:** the live order-book imbalance must confirm the fade direction
   before entry (strictly beyond a minimum threshold, in the fade's direction) — identical
   contract to the live 1d setup. Missing imbalance data blocks entry (fail-safe), never defaults
   to permissive.
4. **Volatility lockout:** the standing mandatory volatility lockout, checked first, unchanged.

## Stop construction (WHAT)

Structural stop: a small buffer beyond the range extreme in the loss direction (the same
"Level-2 beyond the extreme" convention the live 1d setup uses). The interval-aware ATR floor
governs whenever the structural buffer would sit tighter than the floor — structure can only
WIDEN the stop, never tighten it below the floor (same rule as today).

## TP ladder + runner policy (WHAT)

Target is the range mid (the structural centerline) — a reversion trade's natural target IS the
level it is fading toward, not a fixed R multiple. A reversion trade should bank profit
efficiently once price returns to fair value rather than hold for a runner: **tighter,
front-loaded TP legs are appropriate here** (this is the mirror image of the trap in STRAT-008 —
tight TPs hurt a TREND candidate's gross by choking the tail, but a REVERSION candidate has no
comparable tail to choke, because its whole thesis is mean reversion to a known level, not
continuation). A ladder shaped like the live mean-reversion/breakout profile (front-loaded,
smaller runner) is the right shape for this candidate; the live book's TREND-shaped runner-heavy
ladder (30/30/40) would be the wrong fit here.

## Regime gates (WHAT)

- Reads `regime_adx_key` (`adx_15m`) — same clock as the whole book (see STRAT-006).
- Valid regime: RANGE only. No VOLATILE carve-out (the standing veto stays in force).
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
| 15m | 20 bps (`min_atr_pct=0.0020`) | **65 bps** (`min_atr_pct>=0.0065`) | **NOT YET — C4's job** |
| 1h  | 50 bps (`min_atr_pct=0.0050`) | **65 bps** (`min_atr_pct>=0.0065`) | **NOT YET — C4's job** |

**Why 0.0065 and not 0.0060 (the bare minimum).** The C1 guard compares with a strict `<` (`strategy/fee_floor.py`), so a floor of exactly 0.0060 clears `fee_floor_stop_mult (5.0) x edge_vs_cost_round_trip_bps (12.0) = 60 bps` by **exactly 0.0 bps**. Any upward revision of the honest round-trip cost — 12.0 -> 12.5 bps, well inside the range a venue fee or spread change could produce — lifts the requirement to 62.5 bps and turns `make test-hl` RED for every 15m/1h setup at once, with no warning beforehand. 0.0065 (65 bps) keeps `fee_in_R = 12/65 = 0.185` inside the <= 0.20 ceiling while absorbing a cost revision up to 13.0 bps. Sizing a config knob to land exactly on a test threshold is a latent red build, not a tight design.


Both of this candidate's intervals are below the floor today. This spec states the requirement;
it does not change the config (out of scope).

## Expected frequency

Estimated from real HL bar history (`scripts/estimate_setup_frequency.py --candidate
range_reversion`). Full method and raw output:
[`data/research/reports/2026-07-31-15m-1h-frequency-estimate.md`](../../data/research/reports/2026-07-31-15m-1h-frequency-estimate.md).

| Clock | Gate passes/day (BTC+ETH) | At ~30% `l2_imbalance` confirm |
|---|---:|---:|
| 15m | 12.054 | 3.62 |
| 1h  | 2.039  | 0.61 |
| both (two registered setups) | 14.093 | 4.23 |

**The 14.093 figure is only available by running this candidate on BOTH clocks, which costs TWO
roster slots, not one.** `StrategyMeta.bar_interval` holds a single interval, so "STRAT-007 at
15m and 1h" is two registered setup_ids — see STRAT-006's concurrency note, where that choice
takes the book's roster from 4 to 5 against `allocator_max_concurrent_strategies = 4`. The
interval decision is therefore a sign-off question, not an implementation detail for C4: it
trades a roster slot for roughly 3× this candidate's frequency.

Every figure above is a gate-pass **upper bound** — the estimator omits the live `l2_imbalance`
confirmation gate specced above and reads ADX on this candidate's own clock rather than the live
`adx_15m` feed (see the report's Limitations). It is not an edge claim.

## Trap review

- **(a) No structure-blind trend-chasing.** N/A by construction — this is a mean-reversion
  candidate, not a trend candidate. It enters AGAINST the recent directional move (fading a
  structural extreme back to mid), the opposite failure shape from `trend_continuation`'s
  bought-the-top long-only chase. There is no "chasing" direction here to be blind about.
- **(b) Runner policy consistent with the skew-book finding.** The skew-book finding (tighter TPs
  LOWER gross) is specific to TREND candidates, where a runner captures the fat tail of a
  sustained move — see `management_profiles`: live `trend` gets a runner-heavy 30/30/40 ladder,
  `mean_reversion`/`breakout` get a fast-bank 40/40/20 ladder, and that split is intentional, not
  an oversight. This candidate is structurally a reversion trade (see TP ladder section above):
  a fast-bank-shaped ladder is the CORRECT choice here, not a violation of the finding — the
  finding says don't put a fast-bank ladder on a TREND candidate, and this isn't one.
- **(c) Not a compression/coil detector allocator-gated into the wrong regime.** This candidate
  gates on a structural range-percentile extreme, read only when the regime classifier has
  already labeled RANGE via `adx_15m` — it is not an ATR-compression proxy and cannot fire
  outside RANGE the way `hl_breakout`'s compression gate fired ~30% of the time in RANGING while
  only being allocator-permitted in TRENDING. The entry condition and the regime label it is
  gated on describe the SAME structural property (bounded, non-trending price action), so there
  is no regime-mismatch seam for this candidate to fall into.
- **(d) A real short leg.** Symmetric by construction: LONG fades the bottom 20% of the range,
  SHORT fades the top 80% — both legs use identical logic mirrored around the range mid, exactly
  like the live 1d `hl_range_reversion` (which already has both sides). Not long-only.

## Allocator family

`reversion` — shares `allocator_max_family_heat_R` (2.0 R) with the live 1d `hl_range_reversion`.
Intentional (same edge, faster clock — see STRAT-006).
