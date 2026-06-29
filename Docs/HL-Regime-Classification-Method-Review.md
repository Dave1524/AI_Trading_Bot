# HL Regime Classification — Methodology for Independent Review

**Purpose:** A self-contained, code-faithful description of how the Hyperliquid trading
bot classifies market *regime*, so a quant reviewer (e.g. NotebookLM, AFML-grounded) can
critique the **method** without access to the codebase. Everything in §1–§5 is the
*ex-ante method* (what the code does). §6 is the *ex-post observation* (what we saw live —
do not treat it as part of the method). §7 is the set of questions we want reviewed.

Source files (for traceability): `src/strategy/regimes.py`, `src/strategy/regime_classifier.py`,
`src/features/ta.py` (StreamingADX/StreamingATR), `src/features/online.py`,
`src/agents/hl_regime_classifier_agent.py`, `src/risk/hl_default_risk_config.py`,
`src/allocator/deterministic.py`.

---

## 1. What the classifier produces

A single label per symbol, recomputed **every 60 seconds**, written to
`hl:regime:current:{symbol}`. One classifier instance per symbol (BTC, ETH). The label
is one of exactly **three states**:

- `TRENDING`
- `RANGE`
- `VOLATILE`

Plus a `confidence` ∈ [0, 1] and the raw inputs (`adx`, `atr_pct`, `atr_percentile`).

The regime label is **direction-agnostic** — `TRENDING` does **not** distinguish up-trend
from down-trend. Direction is decided downstream by individual strategies.

## 2. Inputs (two independent axes + one auxiliary)

All inputs are computed on **1-minute candle closes**.

**Axis A — directional persistence: `adx_1m`**
- 14-period **Wilder ADX** (Average Directional Index), standard Wilder smoothing.
- Computed on the stream of 1-minute bars (`StreamingADX(period=14)`).
- ADX measures *trend strength / one-directionality* on a 0–100 scale; it is
  **magnitude-only** and carries no up/down sign.
- **Documented approximation ("HL-PR-06 gap"):** `adx_1m` is used as a **proxy for a
  15-minute ADX**. A true 15m ADX is *not computed*. The code comments flag this as a
  known stand-in.

**Axis B — volatility / bar magnitude: `atr_pct` (+ a percentile window)**
- 14-period **Wilder ATR** on 1-minute bars (`StreamingATR(period=14)`).
- Expressed in basis points of price: `atr_pct = atr_1m / oracle_px * 10_000`.
- A rolling window (last **100** `atr_pct` samples) yields `atr_percentile` ∈ [0, 100].
  Until the window holds **≥ 20** samples, `atr_percentile = -1` (warmup sentinel).

**Auxiliary — `spread_bps`** (top-of-book spread, basis points). Used only as a secondary
volatility-lockout trigger.

## 3. Classification rule (first match wins)

```
classify(features):
    if _is_volatile(features):   return VOLATILE
    if is_trend(features):       return TRENDING        # adx_1m > 25
    return RANGE                                         # fall-through (everything else)
```

Order matters: **VOLATILE is tested first and pre-empts the others.** TRENDING is tested
second. **RANGE is the fall-through `else`** — it is *not* an explicit test.

## 4. What qualifies each regime (exact gates + default thresholds)

### VOLATILE — tested first. Fires if **either** sub-path is true:
- **(a) Absolute lockout** (`volatility_lockout`):
  `spread_bps > 20` **OR** `atr_pct > 100` (i.e. ATR > 100 bps of price).
- **(b) Relative spike:**
  `atr_percentile ≥ 80` **AND** `atr_pct ≥ 1.8 × median(atr_pct window)`.
  (Cannot fire during warmup, when `atr_percentile = -1`.)
- Safe default: missing inputs → **not** volatile (do not lock out on missing data).

### TRENDING — tested second:
- `adx_1m > 25` (`adx_trend_min`). **ADX-only.**
- Historical note: an earlier version also required a rising 15m EMA(20) slope. It was
  **removed** because `ema20_15m` only updates on 15m bar close, so the slope read 0 on
  ~14 of every 15 one-minute ticks and mislabeled real trends as RANGE. The fix made the
  gate ADX-only.

### RANGE — fall-through:
- Reached when **not** VOLATILE **and** `adx_1m ≤ 25`.
- Note a **subtlety / latent inconsistency:** a separate `adx_range_max = 20` threshold
  exists and an `is_range()` method (`adx_1m < 20`) exists, **but the classifier does not
  call `is_range()`.** So the band `20 < adx_1m ≤ 25` (the "dead zone") is classified
  **RANGE**, even though it is above `adx_range_max`. `adx_range_max` is used only in the
  RANGE *confidence* formula (§5), not in the label decision.

### Threshold table (defaults)

| Parameter | Default | Role |
|---|---|---|
| `adx_trend_min` | 25.0 | `adx_1m >` this → TRENDING |
| `adx_range_max` | 20.0 | used only in RANGE confidence (not in the label) |
| `spread_bps_lockout` | 20.0 | spread VOLATILE trigger |
| `vol_lockout_atr_bps` | 100.0 | absolute ATR VOLATILE trigger (bps) |
| `vol_atr_percentile` | 80.0 | relative-spike percentile gate |
| `vol_rel_spike_mult` | 1.8 | relative-spike size multiple vs window median |
| `regime_atr_window` | 100 | ATR-percentile lookback (samples) |
| `regime_atr_min_samples` | 20 | min samples before percentile is valid |

## 5. Confidence (reported, not used for the label)

- **VOLATILE:** `min(1, max(atr_percentile/100, atr_pct/100))`
- **TRENDING:** `min(1, adx_1m / 50)` → **saturates at 1.0 for adx_1m ≥ 50**
- **RANGE:** `max(0.3, min(1, 1 − adx_1m/20))` → high near adx 0; floored at 0.3 (the dead
  zone 20–25 always reports the 0.3 floor)

## 6. Downstream consequence (why the label matters)

The regime label is **not** advisory — it gates capital:

1. **Allocator** (`deterministic.py`) picks a *dominant* regime across symbols and maps it
   to an **active strategy set** (`allocator_regime_rules`):
   - `TRENDING → [hl_breakout, hl_v_reversal, hl_ewmac]`
   - `RANGE → [hl_mean_reversion, hl_range_reversion]`
   - `VOLATILE → []` (empty)
   Strategies not in the active set for the current regime are **hard-vetoed** at the risk
   agent ("Allocator-inactive veto").
2. **Risk agent** *separately* hard-vetoes **all** entries while a symbol is `VOLATILE`
   (`volatile_regime_mode = "veto"`), independent of the allocator.

So: regime answers "is there a trend at all?" (and "is it too violent to trade?"); the
*active strategy set* and the per-strategy direction follow from there.

## 7. EX-POST OBSERVATION (our live data — for context, NOT part of the method to validate)

Over 2026-06-24 → 06-29 the bot took **zero trades** (last fill 2026-06-24 11:45 UTC)
while fully healthy (no halt, no kill-switch, no drawdown pause). Mechanism observed:

- The market (BTC 1H) was a **visibly sideways ~59k–61k range for ~4 days.**
- Yet the classifier labeled both BTC and ETH **TRENDING continuously.** Live `adx_1m`
  readings: ~32–46 settled, spiking to ~94–99 (both symbols simultaneously, and right
  after restarts). `atr_pct` ~6–18 bps (far below the 100-bps lockout); `atr_percentile`
  often −1 (warmup). → never VOLATILE, always `adx_1m > 25` → always TRENDING.
- The TA layer emitted **~99.7% `hl_mean_reversion`** signals (a RANGE-only setup).
- Because RANGE essentially never occurred, every mean-reversion signal hit the
  Allocator-inactive veto (`allocator_inactive_total ≈ 125,000` vs `fills_total = 374`),
  and the TRENDING-active setups did not fire. Net: no trades.

We *suspect* the root issue is that a **14-period ADX on 1-minute bars is structurally
high and is the wrong instrument for describing the regime of a higher-timeframe range**
(it locks onto 30–60-minute legs inside a range and reads each as a trend), compounded by
the 1m-as-15m proxy gap. The values themselves (94–95 on two assets at once) also look
saturated/suspect. **We want this suspicion tested, not assumed.**

## 8. Questions for the reviewer (please ground answers in method/literature, e.g. AFML)

1. **Is a 14-period Wilder ADX on 1-minute bars a sound instrument for *regime*
   classification** (trend vs range) on crypto perps, or is it measuring micro-structure
   rather than regime? What is the expected distribution/behavior of 1m-ADX in a market
   that is sideways on a 1H/4H horizon?
2. **Is single-axis, threshold-on-ADX regime detection defensible** at all, vs
   returns-based / structural methods (variance ratio, Hurst exponent, trend-filter or
   Markov/HMM regime models, structural break tests)? What would the literature recommend
   as the *standard* approach to "trend vs range vs volatile"?
3. Is **`adx > 25 → trend, else → range` with a 20–25 dead-zone collapsed into RANGE** a
   reasonable partition, or does the unused `adx_range_max=20` indicate a design that
   should have a genuine neutral/no-trade band between the two?
4. Is **defining VOLATILE on absolute ATR (100 bps) + a relative percentile spike**
   coherent alongside an ADX trend gate — i.e. are "directional persistence" (ADX) and
   "bar magnitude" (ATR) the right two orthogonal axes, or is something missing (e.g.
   realized-vol clustering, autocorrelation of returns)?
5. If we replace the 1m-ADX proxy with a **true higher-timeframe ADX (15m / 1h)**, what
   period and timeframe combination best separates a multi-day range from a genuine trend?
   Is ADX even the right input, or should the HTF read be a different statistic?
6. Are the **confidence formulas** (`adx/50` for trend, `1 − adx/20` for range) meaningful
   probabilistic statements, or arbitrary scalings that shouldn't be used as if calibrated?
7. **Promotion test:** what falsifiable experiment (on historical OHLC) would *prove or
   disprove* that the current regime gate mislabels ranges as trends, and what would a
   corrected gate have to demonstrate before we trust it with capital?

---

*Reviewer note: please separate (a) critique of the method as specified in §1–§5 from
(b) any inference about our specific live results in §6. The live numbers are provided for
context only; the method is what we are asking you to evaluate.*
