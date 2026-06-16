# Snag #47 — hl_v_reversal missing from live P&L: Confirmed Root Cause

**Date:** 2026-06-16
**Diagnosed from:** brief `hl-diagnose-v-reversal-missing-pnl.md` + live code + VPS evidence
**Status:** Root cause confirmed; follow-up implementation brief scope defined

---

## Symptom

`hl_v_reversal` shipped in M1, appears in `strategies_enabled`, and the allocator marks it
active in TRENDING (`active={'hl_v_reversal': True, weight ~0.317}`, observed live). Yet it
contributes **zero fills** to the live P&L: 0 rows in `hl_trade_journal` for
`setup_id='hl_v_reversal'` across all variants (484 total rows checked, 242 variant='live').

---

## Evidence

### Live database (VPS `root@138.201.88.30`, `data/hl_trading.db`)

| setup_id | count (variant='live') |
|---|---|
| hl_trend_continuation | 219 |
| hl_mean_reversion | 23 |
| hl_v_reversal | 0 |

```
source: VPS SSH query 2026-06-16
  SELECT setup_id, COUNT(*) FROM hl_trade_journal WHERE variant='live' GROUP BY setup_id
  → hl_v_reversal = 0 across all 484 rows (0 in any variant)
```

Post-confidence_dynamic deployment (2026-06-15 18:02 Amsterdam, commit `5dd70b4`), 43 live
trades were added — all `hl_trend_continuation`, still 0 `hl_v_reversal`.

### Redis signal stream (published winners post-_select_top_signal)

```
source: VPS redis-cli XREVRANGE hl:signals:{BTC,ETH} 2026-06-16
  BTC: 500 recent entries — v_reversal=0, trend_continuation=491
  ETH: 500 recent entries — v_reversal=0, trend_continuation=493
```

Published signals are post-`_select_top_signal`. Zero published v_reversal signals means
v_reversal is NOT reaching the `fired` list inside `_evaluate_strategies` — it is not
being suppressed by the tie-break; it is returning `None` from `on_bar()` every cycle.

### Suppression logs (VPS journalctl, last 4 hours)

```
source: journalctl -u hl-trading-bot --since '4 hours ago' | grep 'suppressed.*v_reversal'
  result: 0 lines
```

Confirms v_reversal never reaches `_select_top_signal` as a candidate — zero suppression
log entries. Had H1 been the root cause, dozens/hundreds of `"Signal suppressed: ... setup=hl_v_reversal"` entries would appear (the INFO log at `hl_ta_agent.py:279`).

### Allocator log (v_reversal IS active)

```
source: journalctl -u hl-trading-bot --since '2 hours ago' | grep hl_allocator
  result: active={'hl_v_reversal': True} published every 5 minutes
  weights={'hl_v_reversal': ~0.317} in TRENDING regime
```

The Risk-layer allocator gate (`hl_risk_agent.py:278`) is not the blocker — it would only
fire if v_reversal ever reached the Risk agent via a published signal.

### Live BTC feature snapshot (tick-level price granularity)

```
source: VPS redis-cli GET hl:features:BTC:latest 2026-06-16 ~09:xx UTC
  mark_px=66567.0 (oracle_px same)
  adx_1m=84.2  (strongly TRENDING)
  ema9_5m=66680, ema21_5m=66574  (ema9 > ema21 → LONG trend-aligned)
  l2_imbalance=0.96 (well above imbalance_min=0.10)
  spread_bps=0.15, atr_1m=43.8 (no volatility lockout)
```

V-reversal's confidence gate, imbalance gate, and EMA gate would all PASS — if `_detect_v`
fired. Instead, `mark_px` over 15 consecutive unique-timestamp snapshots:

```
66610, 66610, 66610, 66610, 66614, 66614, 66614, 66613, 66613, 66613, 66614, 66614,
66592, 66592, 66592 ...
```

Prices stay flat (equal) for 4-6 consecutive ticks before jumping $4-$14.

### Simulated `_detect_v` on 60 live BTC ticks (VPS)

```
source: VPS venv/bin/python simulation 2026-06-16
  Collected 60 unique-ts snapshots
  Signals fired: 0/54 (0.0%)
```

Zero fires. This is the direct measurement of `_detect_v` under real market conditions.

### Code analysis: why `_detect_v` returns None on tick-level prices

`src/strategy/plugins/v_reversal.py:173-218`:

```python
def _detect_v(self, closes: list[float]) -> Side | None:
    impulse = self._impulse_candles   # = 3
    descent = self._descent_candles   # = 3
    trough_idx = len(closes) - impulse - 1   # = 4 (for deque filled to 8)
    wall = closes[trough_idx - descent: trough_idx + 1]  # 4 values

    if consecutive_in_direction(closes, direction="up", min_count=impulse):
        if _monotonic(wall, direction="down"):    # STRICTLY: all(b < a ...)
            return Side.LONG
    ...
```

`_monotonic` at `v_reversal.py:212-218` uses `all(b < a ...)` — STRICTLY less than.
`trailing_run_length` at `conditions.py:186-194` uses `a > b` — STRICTLY greater than.

In the live BTC deque, equal consecutive mark prices (`66610, 66610, 66610`) cause:
- `a > b` → False (equal is not greater) → run breaks → `consecutive_in_direction` = False
- `b < a` → False (equal) → `_monotonic` = False

A V-signal requires: 4 consecutive STRICTLY descending mark prices (wall), then 3 consecutive
STRICTLY ascending mark prices (tail). On BTC mark_px at 1-second event cadence, the
price resolves at ≥$1 granularity and sits flat for 4-6 ticks between price changes.
Finding 7 STRICTLY monotone ticks in a specific V shape at tick resolution is extremely rare.

Logic verification: `[100, 99, 98, 97, 96, 97, 98, 99]` (textbook V) fires correctly
(verified by simulation). But `[66610, 66610, 66610, 66610, 66614, 66614, 66614, 66613]`
(live BTC) fires 0 times.

Root mismatch: `VReversalStrategy.on_bar()` accumulates `mark_px` (a live WebSocket tick
price) on every feature snapshot update (every L2Book, OI, or candle event — see
`features/online.py:219,243,254`). The strategy intends to detect V-shapes in BAR CLOSES
(DoopieCash "V-Vorm" = consecutive 5-minute bar closes forming a V), but it receives
sub-second tick prices from the WS event stream.

---

## Brief's "Confirmed from code" status: partially stale

The brief states (Fact 1/2): "All four strategies emit at the same confidence 0.65" and
"v_reversal sorts LAST — it loses every tie." These were true at M1 ship but are
**OUTDATED** as of commit `5dd70b4` (2026-06-15, deployed to VPS):

- `confidence_dynamic: True` is now live (`run_hl.py:131`).
- v_reversal `_signal_confidence()` uses `v_reversal_confidence_floor=0.66` (above trend_continuation's floor of 0.50).
- A v_reversal that fires would emit ≥0.66, beating trend_continuation at moderate ADX (~0.61 at ADX=35, imbalance=0.15).
- The H1 tie-break problem was already fixed before this diagnosis. However, H1 is **moot** because H2 prevents v_reversal from ever entering the `fired` list.

---

## Ranked hypotheses with verdicts

### H2 — rarely/never emits (CONFIRMED PRIMARY, sole root cause)

`VReversalStrategy._detect_v` requires STRICTLY monotone consecutive prices. The strategy
accumulates `mark_px` at tick resolution (sub-second WS events). BTC/ETH mark_px sits flat
for 4-6 ticks between $4-$14 jumps. The strict monotonicity requirement eliminates virtually
all patterns at tick resolution. **0 fires in 60 live ticks (VPS simulation); 0 published
signals in 500 stream entries; 0 journal rows.**

### H1 — emitted-but-suppressed (RULED OUT)

Zero suppression log entries in 4 hours of running system. Zero entries in the signal stream.
The dynamic confidence fix (`confidence_dynamic=True`, shipped `5dd70b4`) further negates H1:
v_reversal's floor (0.66) now outranks a marginal trend_continuation (~0.50-0.61) when it
would fire. H1 is doubly moot — the alphabetical tie-break issue is fixed AND v_reversal
never fires to test it.

### H3 — regime-locked-out (CONTRIBUTING, not primary)

Regime distribution of 242 live trades: TRENDING=192 (79%), VOLATILE=35 (14%), RANGE=15 (6%).
VOLATILE is vetoed for all setups (`volatile_regime_mode="veto"`, `run_hl.py:72`). v_reversal
is eligible in VOLATILE + TRENDING but VOLATILE is blocked, leaving only TRENDING. However,
TRENDING is 79% of live time — if v_reversal emitted, it would have ample regime windows.
H3 is a secondary constraint, not a blocker.

### H4 — attribution/display bug (RULED OUT)

Zero journal rows for v_reversal (all variants) confirms no trades occurred. Reporting is
not masking fills — there are no fills to report. The `regime` column exists (not
`regime_at_close`); scorecard reads from the same DB.

---

## Root cause

`VReversalStrategy.on_bar()` accumulates `mark_px` (live WS tick price) into its rolling
close deque on every feature update cycle. The `_detect_v` function requires STRICTLY
monotone sequences across 7 consecutive deque entries to detect a V-shape. BTC and ETH
mark prices resolve at integer-dollar granularity and stay flat for 4-6 consecutive events
between price moves, preventing any strict monotone run of the required length. The strategy
fires at ~0% rate under real live market conditions.

The underlying design mismatch: DoopieCash V-Vorm is defined on BAR CLOSES (5-minute
candles). The strategy should accumulate ONE deque entry PER BAR CLOSE, not per feature
update tick.

---

## Recommended fix

**Option C (brief's H2 fix): accumulate on M1 bar close, not tick-level mark_px.**

### Scope

In `src/strategy/plugins/v_reversal.py`:

1. Add a `_last_bar_ts_ms: int = 0` state variable.
2. In `on_bar()`, read `features.get("bar_close_ts_ms")` or equivalent bar-close indicator
   (the feature engine already writes `updated_ts_ms` on each candle close; alternatively,
   use the existence of a new 1m close: compare `features.get("updated_ts_ms")` against a
   stored 1-minute bar-open timestamp).
3. Only append to `self._closes` when a NEW 1-minute bar has closed (bar-close event
   detection), using `bar.close` rather than the live mark price.
4. Existing `_detect_v` / `_monotonic` logic is correct and requires no changes.

The cleanest approach: the `OnlineFeatureEngine` already sets `updated_ts_ms` on every event;
it also fires `_write_snapshot` on each candle at `features/online.py:219`. A per-minute
bar-close can be detected by comparing the 1m bar's open timestamp (derivable from
`updated_ts_ms` floored to the minute) against the last-seen open timestamp. Only one new
entry per minute enters the deque — matching DoopieCash intent exactly.

Alternative (lower blast radius): keep the tick accumulation but add a deduplication filter
that only appends when `mark_px != self._closes[-1]` (i.e. skip flat/equal ticks). This is a
2-line change but retains sub-minute bar timing and under-samples price moves relative to
the intended bar-close rhythm.

### Blast radius

- Self-contained to `v_reversal.py` — no other strategy uses the `_closes` deque.
- Does NOT touch `_select_top_signal`, `_detect_v` logic, `volatile_regime_mode`, the
  allocator, or the scorecard.
- The Story-212 single-setup-per-symbol publish contract is NOT affected: v_reversal
  producing more signals increases competition inside `_evaluate_strategies` (good —
  it can now win the arbitration when the dynamic confidence 0.66+ outranks a marginal
  trend_continuation), but the one-signal-per-symbol-per-cycle invariant is unchanged.
- Risk agent, sizing, edge-vs-cost gate, management profiles all unchanged.
- Test scope: existing `VReversalStrategy` unit tests (the pure-function `_detect_v`
  is already well-covered); add a new test feeding one mark_px per simulated bar-close
  to verify the accumulation change.

---

## Proposed follow-up implementation brief

**Slug:** `fix-hl-v-reversal-bar-close-accumulation`

**Scope (one paragraph):** Replace the tick-level `mark_px` accumulation in
`VReversalStrategy.on_bar()` with bar-close accumulation so the rolling close deque
holds one entry per M1 bar instead of one entry per WS event. Track the last-seen
1-minute bar-open timestamp (from `features["updated_ts_ms"]` floored to the minute, or
a dedicated `bar_open_ts_ms` feature key) and only append `mark_px` to `self._closes`
when the bar-open timestamp advances. Maintain the existing `_detect_v` / `_monotonic`
logic unchanged. Add a unit test that feeds 10 simulated bar-close prices in a V-shape
and verifies the LONG signal fires, plus a negative test with flat prices. Verify on
VPS with `redis-cli XREVRANGE hl:signals:BTC + - COUNT 50` after a 5-minute soak that
v_reversal entries appear in the stream. Also confirm the edge-vs-cost gate and allocator
active-set check properly handle the lower-frequency signal.

---

## Addendum: brief's H1 pre-condition (now moot, but documented for record)

The brief's analysis of "H1: emitted-but-suppressed via alphabetical tie-break" was accurate
for the M1-ship state (fixed confidence 0.65 = v_reversal always loses alphabetically). That
problem was pre-emptively fixed in commit `5dd70b4` via `confidence_dynamic=True` before this
diagnosis was written. The fix gives v_reversal a higher confidence floor (0.66) than
trend_continuation (0.50), so it outranks a marginal trend when it fires. Since H2 prevents
it from ever firing, H1 is irrelevant to the current symptom — but the fix is valuable and
should be retained when bar-close accumulation is added.
