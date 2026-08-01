# Brief: HL breakout strategy perpetually dormant (ATR compression gate unreachable)
**Track:** Hyperliquid  **Date:** 2026-06-15  **Type:** strategy logic fix
**Origin:** zero closed `hl_breakout` trades in live journal (`data/hl_trading.db`, `hl_trade_journal` WHERE `setup_id='hl_breakout'` → 0 rows, all variants, all hold times).

## Why (evidence)

### Symptom
`hl_breakout` is listed in `strategies_enabled` and IS instantiated (confirmed: `strategies=4 per symbol` in Jun-15 11:03:38 startup log, pid 1111024). It is not warmup-starved (engine has run hours with 392 valid ATR bars available). Zero `hl_breakout` entries in the 1003-entry BTC signal stream and 1007-entry ETH signal stream. Zero rows in `hl_trade_journal` for any `setup_id='hl_breakout'`.

### Root cause: compression gate is never satisfiable with Wilder ATR(14)

`breakout.py` checks:
```python
compression_pct = atr_5m / rolling_mean(self._atr_history, 20)
if compression_pct >= self._compression_ratio:   # 0.70
    return None
```

`atr_5m` is a **Wilder ATR(14)** (exponential weighted, α = 1/14). Wilder ATR is a slow-decaying exponential moving average of True Range — it cannot exhibit rapid compression because it *is itself* a smoothed average. Measuring how much the current Wilder ATR deviates from its own 20-bar rolling mean produces a very tight band.

**Empirical proof on 372 post-warmup bars (both BTC and ETH, 33+ days of 5m data):**

| Symbol | Bars checked | Compression < 0.70 | Min ratio ever | Max ratio ever |
|--------|-------------|---------------------|----------------|----------------|
| BTC    | 372         | **0 (0.0%)**        | 0.730          | 2.420          |
| ETH    | 372         | **0 (0.0%)**        | 0.745          | 2.694          |

The gate requires `current_atr / mean(atr_20) < 0.70`. The Wilder smoothing ensures the ratio never drops below ~0.73. **The compression gate is mathematically unreachable given the current ATR indicator.**

### Secondary gate confirmed passing (breakout would otherwise fire)
- `volatility_lockout`: False for both symbols at diagnosis time (spread 0.15/0.57 bps vs 20 bps lockout; atr_1m/px in bps << 100 bps).
- `spread_bps < spread_cap_bps (15.0)`: passes consistently (spread ~0.15–0.57 bps).
- `l2_imbalance`: current values −0.25 (BTC), −0.20 (ETH) — both exceed the 0.05 threshold.
- Warmup deque: engine uptime >> 100 min, 392 ATR bars available; the 20-bar deque fills in <2 hours.
- Confidence suppression: all 4 strategies receive `confidence=0.65` from the shared `_DEFAULT_STRATEGY_CONFIG["confidence"]`, overriding the per-strategy default of 0.62. With equal confidence, tie-break is alphabetical (`-confidence, setup_id` ascending) → `hl_breakout` sorts BEFORE `hl_trend_continuation` → breakout would WIN a tie. Not the issue.

**The ATR compression gate is the single blocking reason. All other gates pass.**

### Why raw TR compression ≠ Wilder ATR compression
Raw True Range (TR) oscillates violently — 36→395→70 in a 20-bar BTC window is typical. TR compression < 0.70 occurs ~36% of the time on raw TR. But `atr_5m` in the feature snapshot is Wilder-smoothed, which damps that volatility by a factor of ~14. The breakout design implicitly assumed `atr_5m` was a recent TR reading, not a slowly-decaying average.

## What (the task)

Fix the ATR compression gate so it measures what it intends to measure: **a genuine squeeze in recent volatility before an expected expansion**. Two viable approaches — see Design Fork.

## Where (integration points)

- **Only file to change:** `src/strategy/breakout.py` — the `_atr_history` deque and the compression check inside `on_bar()`.
- No changes needed to: pipeline, feature engine, risk agent, executor, config schema, or run_hl.py. The feature key `atr_5m` is correct and always present.
- Tests in `tests/unit/test_hl_breakout_strategy.py` (if it exists) or create it; also run `tests/unit/test_hl_ta_agent.py` to confirm no regressions.

## Design fork (the one real choice — pick OPTION A)

### OPTION A (recommended): Replace Wilder ATR self-compression with raw TR compression
Track raw True Range in the deque instead of (or in addition to) the smoothed ATR:

```python
# In on_bar() — replace the current accumulate step:
high = features.get("candle_high") or features.get("high")   # check feature keys
low  = features.get("candle_low")  or features.get("low")
prev_close = features.get("prev_close")
if high is not None and low is not None:
    if prev_close is not None:
        tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
    else:
        tr = high - low
    self._atr_history.append(tr)
```

Then compress on TR (not atr_5m). This matches the conceptual intent: detect a squeeze in *raw bar-by-bar* volatility. Pass rate ~36% historically — will produce signals.

**Blocker check first**: verify whether `high`, `low`, `prev_close` are present in the features snapshot (`src/features/online.py` `get_snapshot()`). If they are absent, the feature pipeline must be extended, which is out of scope for this brief. In that case, use Option B.

### OPTION B (simpler, no pipeline change): Loosen the compression_ratio threshold
Keep `atr_5m` (Wilder) as the input, but raise the threshold so it's achievable:

```
compression_ratio: 0.70  →  0.90  (or 0.85)
```

Empirical rationale: Wilder ATR compression < 0.90 occurs in `0.7-0.85` bucket = 52 BTC bars + 89 ETH bars (14–24% of bars). This trades "true squeeze" detection for "modest calm period" detection, which is still a valid entry filter for a mean-volatility breakout. Use 0.90 if the feature snapshot lacks raw OHLC, 0.85 if you want a tighter filter.

**Preference: Option A if `high`/`low`/`prev_close` are in the snapshot; Option B otherwise.**

### Quick feature snapshot check (implementer does first)
```python
from agents.hl_data_pipeline import ...
# OR: docker exec redis redis-cli GET hl:features:BTC:latest | python3 -c "import sys,json; d=json.load(sys.stdin); print([k for k in d if 'high' in k.lower() or 'low' in k.lower() or 'close' in k.lower()])"
```
If `candle_high`/`candle_low`/`prev_close` are missing → use Option B.

## Tests (TDD — write tests first)

File: `tests/unit/test_hl_breakout_strategy.py`

```
test_warmup_guard_returns_none_until_window_full
  — call on_bar() 19x with valid features → all None; 20th → possibly a signal.

test_compression_gate_blocks_uncompressed()
  — set ATR history to flat [100] * 20; feed atr_5m=105 (ratio=1.05) → None.

test_compression_gate_passes_squeezed()
  — set ATR history to [100] * 19 + [60]; feed atr_5m=65 → if ratio < threshold, should emit.
  (Adjust for Option A/B: if using raw TR, feed raw high/low/close; if using threshold 0.90, use ratio ~0.88.)

test_spread_cap_blocks()
  — after warmup and with compression passing, set spread_bps=16 → None.

test_imbalance_gate()
  — compression passing, spread ok, imbalance=0.03 (< 0.05) → None.
  — imbalance=0.06 → LONG signal.
  — imbalance=-0.06 → SHORT signal.

test_volatility_lockout_blocks_first()
  — spread_bps=25 → None (lockout before ATR accumulation even runs).

test_signal_shape()
  — when all gates pass, Signal has: setup_id='hl_breakout', correct side, confidence=0.65 (from config), entry_conditions with all met=True.
```

Gate: `make test-hl` + `make lint`.

## Caveats
- **Option A requires `high`/`low`/`prev_close` in the feature snapshot.** Check this first. The `OnlineFeatureEngine.get_snapshot()` currently does not expose raw OHLC (only TA values). If absent, extend the snapshot in `online.py` or default to Option B.
- The compression gate fix will cause breakout to co-fire with `hl_trend_continuation` in the same cycles (when trend fires AND compression passes). With equal confidence (0.65) the winner is alphabetical: `hl_breakout` < `hl_trend_continuation` → **breakout wins**. This may suppress trend_continuation signals you want. The fix brief addresses breakout being silent; the interaction is expected behavior from Story 212 (top-1 publish). Monitor via "Signal suppressed: setup=hl_trend_continuation" log lines.
- Breakout after fix will fire in range/non-trend conditions too (no regime gate at the strategy level). The risk agent volatile-regime veto and no-trade-zone veto remain active downstream as guards.
- The in-process `_atr_history` deque resets on engine restart. Warmup ≈ 100 minutes (20 bars × 5m). Breakout is silent during warmup — unchanged from today.

## Out of scope / don't
- Don't add `high`/`low`/`prev_close` to the feature snapshot unless needed for Option A — that's a pipeline change requiring its own tests.
- Don't change the confidence value — the shared `config["confidence"]=0.65` already overrides the 0.62 default; leave it.
- Don't add a regime gate to `on_bar()` — the VOLATILE veto is in the risk agent (already shipped), not the strategy.
- Don't change `atr_window` (20) or other knobs — the issue is the indicator input, not the window size.

## Ops
Restart `hl-trading-bot` systemd service after deploy. The `_atr_history` deque starts fresh on startup; breakout will be silent for ~100 minutes (20 closed 5m bars). No Redis state change needed. Run `/e2e` after the restart to confirm breakout signals appear in `hl:signals:*`.
