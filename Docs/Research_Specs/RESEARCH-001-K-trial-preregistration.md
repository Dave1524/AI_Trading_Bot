# RESEARCH-001 — Pre-Registered Trial Budget (K) for DSR Honesty

**Status:** STUB — awaiting quant mark-up. **Date opened:** 2026-06-26.
**Binds to:** RESEARCH-001 §7 (experiment registry) and §8 (locked parameter ledger).

> **Purpose.** The Deflated Sharpe Ratio deflates the observed Sharpe by `SR₀` — the expected maximum
> Sharpe achievable by chance after `K` trials. We must **declare `K` before running**, and restrict it to
> *theory-justified* configurations rather than exhaustive sweeps. On a thin HTF sample, an unbounded `K`
> pushes `SR₀` so high the DSR hurdle becomes unreachable regardless of real edge (the Sisyphus trap). This
> document is the pre-registration that keeps `SR₀` honest and reachable. **No config counts toward a verdict
> unless it is logged in the experiment registry (§7), and no config is logged unless it is declared here.**

## Rules (quant-ratified framing — confirm or amend)

1. **`K` = the count of distinct configs evaluated against the promotion gate**, summed across all surviving
   strategies and timeframes. `K` enters the DSR `SR₀` term directly.
2. **Only Tier 0 survivors get a trial budget.** Pairs killed by the Tier 0 cost screen
   (`research-tier0-htf-sanity-screen.md`) are recorded in the registry with **0 trials** — they do not
   inflate `K`. KEEP / MARGINAL / STAKING-DEPENDENT survivors each get a declared budget below.
3. **Locked-ledger params contribute 0 to `K`.** Everything fixed in §8 (CPCV S=16/k=8, embargo 1.1×,
   VPIN τ=0.8, dollar-bar threshold, p_min=0.55, etc.) is a constant, not a trial dimension.
4. **`K` is declared per strategy as:** `(timeframes tried) × ∏(levels of each declared tunable param)`.
   Keep declared tunables to the *theoretically defensible* minimum — every extra level multiplies `SR₀`.

## Per-strategy trial declaration — QUANT TO COMPLETE

For each Tier 0 survivor, fill the table. Mark each parameter **FIXED** (theory/ledger — 0 trials) or
**DECLARED** (a small enumerated set — list the exact levels). The `K` column is the product.

### `hl_trend_continuation`  _(survivor? from Tier 0 — TBD)_

| Parameter | FIXED / DECLARED | Levels (if declared) | Rationale (theory prior) |
|---|---|---|---|
| Timeframe | DECLARED | _e.g. {1h, 4h}_ — **TODO** | which survived Tier 0 at 16 bps |
| Entry threshold / EMA pair | **TODO** | **TODO** | **TODO — quant** |
| Stop model | FIXED? | — | §8 `compute_stop_plan` |
| TP / vertical barrier | FIXED? | — | §8 `compute_target_plan` / `time_stop_bars` |
| **Strategy K subtotal** | | **= TODO** | |

### `hl_range_reversion` · `hl_v_reversal` · `hl_ewmac`  _(existing 1d GO — re-tested lower on ladder)_

| Strategy | Timeframes declared | Other declared tunables (levels) | Strategy K subtotal |
|---|---|---|---|
| `hl_range_reversion` | **TODO** | **TODO** | **TODO** |
| `hl_v_reversal` | **TODO** | **TODO** | **TODO** |
| `hl_ewmac` | **TODO** | **TODO** | **TODO** |

## Total declared K

> **K_total = Σ (per-strategy subtotals) = TODO**
>
> Quant: confirm that at this `K_total` and the realistic OOS trade count `N` (from Tier 0 / archive), the
> resulting `SR₀` leaves the **DSR > 1 @ 95%** hurdle **reachable** for a genuinely-edged strategy. If not,
> reduce declared tunables (lower `K`) rather than weaken the hurdle. Record the `SR₀` you compute here.

## Open questions back to the quant (carried from this session)

1. **Data-maturity fork** (HL L2 archive ≈ months, not years): is the synthetic GARCH ensemble (§6, 2,000
   paths) promotion-admissible on its own, or strictly a robustness overlay on a too-short real sample? If
   the real `N` can't reach the §8 min of 3,000 trades, what is the interim stance — advisory-only while
   accumulating, or MC-bridged promotion?
2. **PF vs N:** with PF now ratified at **1.5**, does a few-month L2 sample push the *effective* bar higher
   still, or is 1.5 the line regardless of `N`?
3. **VPIN on a short/low-volume HL sample:** confirm bucket size `1/50 daily volume` and τ=0.8 are estimable
   without degenerate buckets on the alts; if not, restrict the toxicity gate to BTC/ETH for now.
