# Diagnosis: HL trend-continuation buys LONG into a reversal at resistance; no short ever fires
**Track:** Hyperliquid  **Date:** 2026-06-10
**Reported symptom:** "Perfect short setup — trend reversal, lower high, lower low — why was a LONG taken at the top of resistance?" Plus original symptom: ETH signal stream went stale (no new signal for ~88 min).

## Reproduction
Live system (paper), ETH PERP, ~11:43 CEST. `run_hl.py` PID 53825 running; all four HL agents heartbeating fresh; `hl:kill_switch=0`, `system:data_stale=0`.

ETH `hl_trend_continuation` LONG fills, ascending in time / descending in price, clustered at the swing high (~1642.5 resistance), then price reversed to ~1620 (longs now ~1–1.4% underwater):
- 09:45:02 LONG 0.0183 @ 1640.20
- 10:00:03 LONG 0.0183 @ 1639.20
- 10:15:02 LONG 0.0183 @ 1635.90  ← last fill
- 10:15:03 LONG signal READY (last signal) — stream silent since.

Live features at inspection: `adx_1m=72.4`, `ema9_5m=1618.76`, `ema21_5m=1622.69` (i.e. ema9 has now crossed BELOW ema21).

Inspect:
```
redis-cli XREVRANGE hl:signals:ETH + - COUNT 3
redis-cli get hl:features:ETH:latest
```

## Root cause
The HL strategy suite is **structurally incapable of shorting a high-ADX reversal**, and its only live strategy in that regime is **long-only with lagging, structure-blind entry gates**. Three independent facts combine:

1. **`hl_trend_continuation` is hardcoded LONG-only** — `src/strategy/trend.py:8,73` (`side=Side.LONG`, "Direction is always LONG"). It has no short path and no price-structure / level / reversal / exhaustion detection. Its only directional gate is `ema9_5m > ema21_5m` (a lagging 5m EMA crossover) plus `l2_imbalance > imbalance_min` (noisy, point-in-time, was still bid-heavy at the top). Both confirm a move *after* it matures, so entries cluster at exhaustion/tops.

2. **In a TRENDING regime, it is the ONLY eligible strategy.**
   - `hl_mean_reversion` requires `is_range` (ADX < `adx_range_max`=20) — `src/strategy/mean_reversion.py`. With ADX≈72 it is gated OFF.
   - `hl_breakout` requires ATR *compression* (`atr_5m / rolling_mean(atr_5m,20) < 0.70`) — `src/strategy/breakout.py:80-82`. During a reversal/sell-off volatility is *expanding*, so it is gated OFF.
   - Net: during the ETH reversal, no strategy could emit a SHORT.

3. **`is_trend` is direction-agnostic (ADX-only).** `src/strategy/regimes.py:53-70` — `is_trend = adx_1m > 25`. ADX measures trend *strength*, not direction; a strong DOWN-move is "TRENDING" too. The earlier 15m-EMA20-slope direction component was removed in `dd3a478` (it correctly fixed strong-trends-mislabelled-as-RANGE getting a tight range stop, but it also stripped the last directional signal out of the regime). All directional responsibility now sits on the strategy's own lagging 5m EMA cross.

**Why it bought the top:** at 09:45–10:15 the lagging gates were all still "bullish" — ADX high (is_trend True), `ema9_5m > ema21_5m` still True, book bid-heavy (imbalance > 0.10). The lower-high / approach-to-resistance that a price-action trader reads is invisible to these gates, so the strategy kept emitting LONG continuation into the top: 1640.20 → 1639.20 → 1635.90.

**Why the signal then went stale (original symptom):** the 5m EMA9 finally crossed below EMA21 (now 1618.76 < 1622.69), closing the only LONG gate. With mean-reversion (needs ADX<20) and breakout (needs compression) both still gated off, *no* strategy is eligible → the stream goes silent. The staleness is the same root cause, one step later — not a separate bug.

## Data flow trace
```
features (adx=72, ema9_5m>ema21_5m, imbalance>0.10)
  → trend_continuation.on_bar → LONG (gates all lagging/bullish; structure-blind)  [BUYS THE TOP]
  → mean_reversion.on_bar → None (is_range False, ADX 72)                          [can't short]
  → breakout.on_bar → None (ATR expanding, not compressed)                          [can't short]
  → reversal completes; ema9_5m crosses < ema21_5m
  → trend_continuation.on_bar → None (LONG gate closed)
  → all three → None → hl:signals:ETH SILENT  [STALE SIGNAL]
```

## Affected files
- src/strategy/trend.py:8,53,71-84 — long-only; only directional gate is the lagging 5m EMA cross; no structure/level/reversal awareness.
- src/strategy/regimes.py:53-70 — `is_trend` is ADX-only / direction-agnostic; a downtrend reads as TRENDING.
- src/strategy/mean_reversion.py — short-capable but gated to RANGE (ADX<20); off in trend.
- src/strategy/breakout.py:80-82 — short-capable but gated to ATR compression; off during expansion/reversal.
- src/agents/hl_ta_agent.py:200-264 — runs all three; contrarian gate (223) only bites when a short candidate exists, which never happens in trend regime, so it cannot help here.

## Suggested fix — DEFER most of this to North Star M1 (see verdict below)
This is a strategy-design gap, not a broken line, and the capability half is already on the roadmap. Three theoretical options, roughly increasing scope:
1. **Directional regime / entry gate / no-trade-zone veto.** Require trend *direction* before a LONG, or suppress entries in the mid-range band. Smallest change; closes the "buy into a downtrend" exposure `dd3a478` sharpened.
2. **Reversal / exhaustion guard.** Block continuation longs on a confirmed lower-high / at resistance / momentum rollover.
3. **Short-side coverage.** Add a reversal/short strategy so the system can *take* the short.

**VERDICT (vs `Docs/Vision/North-Star-Strategy-Substrate-and-AI-Allocator.md`):**
- **Options 2 and 3 ARE North Star M1** — the DoopieCash APA plugins (V-Vorm = enter at the point of a sharp reversal; shorts above the no-trade-zone) are bidirectional, level-anchored, reversal-first and are explicitly "the first new plugins" (§8, M1). Building reversal detection or a short strategy now = rebuilding M1 early = **throwaway. Do NOT do in /fix.**
- The legacy long-only `trend.py` is **kept** as a registry resident (§8); M1 migrates, doesn't delete it. So "buys the top" only fully resolves when the **allocator (M3)** can bench it per regime.
- **Only option 1 is worth an interim touch**, and only if dirty paper/learner data bothers you during the M0→M3 wait. It is *not* throwaway — it's the first slice of the DoopieCash "no-trade zone → risk-agent pre-trade veto" mapping (DoopieCash-Method.md §10). Read thresholds from `strategy_config`.

**SHIPPED 2026-06-10 (option 1, the down-payment):** `src/risk/hl_no_trade_zone.py` — pure Bollinger-%B veto wired into `hl_risk_agent._process_signal` (before sizing). Vetoes a LONG with %B ≥ `no_trade_zone_long_max_pct_b` (0.70) and a SHORT with %B ≤ `no_trade_zone_short_min_pct_b` (0.30); %B from `bb_upper_1m`/`bb_lower_1m`. Fail-open on missing/degenerate band or `no_trade_zone_enabled=false`. Knobs in BOTH `risk/hl_default_risk_config.py` and `scripts/run_hl.py` (enabled by default). Tests: `tests/unit/test_hl_no_trade_zone.py` (29) + `TestNoTradeZoneVeto` in `test_hl_risk_agent.py` (4). `make test-hl` 991 green, lint clean. **Operational: restart `run_hl.py` for it to load.** Tradeoff: in a band-walking strong trend this suppresses most continuation longs — dial `long_max` toward 1.0 to loosen, 0.50 for the full DoopieCash midpoint rule. Options 2 & 3 remain deferred to North Star M1.
- Otherwise **let it ride**: it's paper mode, and the bad longs are exactly the per-strategy weakness the M2 scorecard quantifies and the M3 allocator is built to bench. This diagnosis is then *evidence* feeding M1/M3, not a defect to patch.

## Regression test
- tests/unit/test_hl_trend_strategy.py::test_no_long_in_downtrend — given high ADX but bearish direction (price below / falling higher-TF EMA, or lower-high structure), `TrendContinuationStrategy.on_bar` returns None.
- tests/unit/test_hl_trend_strategy.py::test_no_long_near_resistance_lower_high — given a lower-high vs prior swing, returns None even with ema9_5m>ema21_5m and positive imbalance.
- (If option 3) tests/unit/test_hl_*::test_short_emitted_on_trend_reversal.

## Related concerns (→ DOC-010)
- **15-min ETH signal cadence is unexplained.** `publish_signal` has no dedup (`base.py:83`, plain `stream_add maxlen=1000`) and TA evals on every feature-snapshot change (`hl_ta_agent.py:137`), yet ETH fired exactly every ~15 min while BTC fired every ~1s. Likely the `l2_imbalance>0.10` gate flickering, or sparse ETH feature updates — verify which; if features are sparse for one symbol that is its own data issue.
- **`dd3a478` direction-blindness.** Making `is_trend` ADX-only fixed the range-stop bug but removed the last directional component from the regime; document the trade-off and ensure the directional responsibility lands somewhere (option 1).
- **Contrarian gate (Story 223) is moot in trend regime** — it only raises the bar for a side opposite the open position, but no short candidate is ever generated when ADX is high, so it can never trigger a protective flip.
