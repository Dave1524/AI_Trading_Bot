# 15m/1h Middle-Book Frequency Estimate — 2026-07-31

**Story:** C3 (Net-Edge Reset, Phase C) — supports Docs/Strategy_Specs/STRAT-006/007/008.
**Tool:** `scripts/estimate_setup_frequency.py` (real HL bars via `src/backtest/hl_source.py`;
NOT `yahoo_source`, NOT synthetic). Test: `tests/unit/test_estimate_setup_frequency.py`.
**Verdict:** the raw combined gate-pass rate is **17.14/day**, but that figure (a) assumes
STRAT-007 runs on BOTH clocks, which costs two roster slots rather than one, and (b) is an upper
bound that omits the live `l2_imbalance` confirmation. Under a realistic ~30% confirmation rate
**no deployment clears ≥5 trades/day with room to spare, and two of the three fail outright** —
see "Deployment scenarios" below before treating any headline number as load-bearing.

## Method

For each `(candidate, interval, symbols)` combination the script:
1. Fetches real HL `candleSnapshot` bars for each symbol via `HLCandleSource` (`src/backtest/hl_source.py`).
2. Evaluates a pure, self-contained proxy of the candidate's entry gate (regime + structural
   condition — see `scripts/estimate_setup_frequency.py` module docstring for exactly what it
   omits and why) at every bar close.
3. Dedupes to one verdict per `(symbol, bar_close_ts_ms)` (Snag #47 — see Limitations) and counts
   gate passes.
4. Divides by the real calendar days spanned by the fetched window.

**Real HL history reachable from this environment** (verified 2026-07-31, network call against
the live `candleSnapshot` endpoint):

| Interval | Earliest reachable | Latest reachable | Window used |
|---|---|---|---|
| 15m | 2026-06-09 | 2026-07-30 | 2026-06-09 → 2026-07-30 (~51 days) |
| 1h  | 2026-01-04 | 2026-07-30 | 2026-01-04 → 2026-07-30 (~207 days) |

15m retention is materially shorter than 1h on the live endpoint — this is a real venue-data
constraint, not a script limitation. There is no local HL bar archive in this worktree to extend
the window further back (Gotcha 4: `data/hl_trading.db` is empty in a worktree in any case, and
is unrelated to this OHLC-only network fetch).

Symbols: `BTC`, `ETH` (the only two live-configured HL symbols — `config/hyperliquid.yaml`).

## Commands run (exact, reproducible)

```bash
python scripts/estimate_setup_frequency.py --candidate range_reversion \
    --symbols BTC ETH --interval 15m --start 2026-06-09 --end 2026-07-30

python scripts/estimate_setup_frequency.py --candidate range_reversion \
    --symbols BTC ETH --interval 1h --start 2026-01-04 --end 2026-07-30

python scripts/estimate_setup_frequency.py --candidate trend_pullback \
    --symbols BTC ETH --interval 1h --start 2026-01-04 --end 2026-07-30
```

(`trend_pullback` is not run at 15m — STRAT-008 is a 1h-only candidate; see STRAT-006 for why.)

## Raw output

```
$ python scripts/estimate_setup_frequency.py --candidate range_reversion --symbols BTC ETH --interval 15m --start 2026-06-09 --end 2026-07-30
candidate=range_reversion interval=15m symbols=BTC,ETH window=2026-06-09..2026-07-30
days_covered=50.69
  BTC: bars=4866 gate_passes=334
  ETH: bars=4866 gate_passes=277
distinct_bars_evaluated=9732
gate_passes(combined)=611
trades_per_day(combined)=12.054

$ python scripts/estimate_setup_frequency.py --candidate range_reversion --symbols BTC ETH --interval 1h --start 2026-01-04 --end 2026-07-30
candidate=range_reversion interval=1h symbols=BTC,ETH window=2026-01-04..2026-07-30
days_covered=206.92
  BTC: bars=4966 gate_passes=206
  ETH: bars=4966 gate_passes=216
distinct_bars_evaluated=9932
gate_passes(combined)=422
trades_per_day(combined)=2.039

$ python scripts/estimate_setup_frequency.py --candidate trend_pullback --symbols BTC ETH --interval 1h --start 2026-01-04 --end 2026-07-30
candidate=trend_pullback interval=1h symbols=BTC,ETH window=2026-01-04..2026-07-30
days_covered=206.92
  BTC: bars=4966 gate_passes=309
  ETH: bars=4966 gate_passes=321
distinct_bars_evaluated=9932
gate_passes(combined)=630
trades_per_day(combined)=3.045
```

## Summary table

| Candidate | Interval | Symbols | Days covered | Bars evaluated | Gate passes | Trades/day |
|---|---|---|---:|---:|---:|---:|
| STRAT-007 Range Reversion | 15m | BTC+ETH | 50.69 | 9,732 | 611 | 12.054 |
| STRAT-007 Range Reversion | 1h  | BTC+ETH | 206.92 | 9,932 | 422 | 2.039 |
| **STRAT-007 combined**    | 15m+1h | BTC+ETH | — | — | — | **14.093** |
| STRAT-008 Trend Pullback  | 1h  | BTC+ETH | 206.92 | 9,932 | 630 | 3.045 |
| **Book combined (STRAT-007 + STRAT-008)** | | | | | | **17.138** |

## Deployment scenarios — the number is not one number

The rows above are **not additive into a single book figure** until STRAT-007's clock is chosen.
`StrategyMeta.bar_interval` holds ONE interval, so running STRAT-007 at 15m *and* 1h means two
registered setup_ids and two roster slots (STRAT-006's concurrency note: roster 5 against
`allocator_max_concurrent_strategies = 4`). Applying the ~30% `l2_imbalance` confirmation haircut
from Limitations to each option:

| Deployment | Roster size | Raw/day | At ~30% confirm | ≥5/day AC |
|---|---:|---:|---:|---|
| STRAT-007 **both** clocks + STRAT-008 | 5 | 17.138 | **5.14** | scrapes the floor |
| STRAT-007 **15m only** + STRAT-008 | 4 | 15.099 | **4.53** | **FAILS** |
| STRAT-007 **1h only** + STRAT-008 | 4 | 5.084 | **1.53** | **FAILS badly** |

**≥5 trades/day book-wide AC: MET on the raw upper bound only.** On the realistic haircut it is
met — barely — by exactly one deployment, and that deployment is the one that overruns the
concurrency knob. This is the decision the C3 sign-off has to make; it is not a detail C4 can
absorb.

## Limitations (read before trusting this number)

- **Frequency ≠ edge.** This counts gate passes, which upper-bounds trade count — it says
  nothing about whether those trades are profitable net of the 12 bps round trip. A candidate
  that only clears 5/day by loosening its gate has bought frequency with selectivity, which is
  how the 1m book died. Do not read this report as an edge verdict; that is E1 (story 264),
  gated on the repaired harness (Phase D).
- **The gate proxies are deliberately incomplete, and only in the direction that INFLATES the
  count.** Both proxies omit the live `l2_imbalance` confirmation each spec also requires
  (this OHLC-only source carries no order-book history), and both compute ADX on the
  candidate's own bar interval rather than reading the live `adx_15m` regime feed
  (`regime_adx_key`) the real gate stack reads. Every number above is an upper bound on the
  real gate-pass rate, never a lower one — see `scripts/estimate_setup_frequency.py` module
  docstring for the full list.
- **Order-of-magnitude sensitivity check:** if the omitted l2_imbalance confirmation passes even
  a conservative ~30% of the time downstream (roughly the confirm rate `hl_range_reversion`
  sees live today), the book-combined estimate is still ≈5.1 trades/day — at the floor, not
  comfortably above it. The current 17.14 headline should be read as "plenty of raw gate
  opportunity exists," not "17 trades/day will actually fire." Re-check with a real
  l2_imbalance-aware replay once Phase D's harness repair lands.
- **Snag #47 (tick-flood inflation) is guarded but not exercised by real data here.** HL's
  `candleSnapshot` endpoint already returns one row per real bar close (verified: no duplicate
  `t` values in any fetched window), so the dedupe path in `dedupe_bar_evaluations` is a no-op
  on this data — its correctness is proven by
  `tests/unit/test_estimate_setup_frequency.py::test_redelivery_does_not_inflate_frequency_estimate`
  and friends, with a synthetic 60x-redelivered bar, not by this run.
- **Reproducible in METHOD, not in exact figures — the 15m window rolls.** Re-running the first
  command on 2026-08-01 (one day later, identical arguments) returned `days_covered=49.70`,
  `bars=4771`, `trades_per_day=12.214` versus this report's `50.69 / 4866 / 12.054`. Nothing
  changed in the code — HL's `candleSnapshot` 15m retention had simply rolled ~95 bars off the
  front of the requested window, so `--start 2026-06-09` no longer reaches 2026-06-09. (BTC's
  gate-pass count was identical at 334 across both runs, which is what confirms the delta is data
  retention and not logic drift.) Treat the committed numbers as a dated snapshot: the script
  re-derives the METHOD, but an exact figure match is only expected on the 1h window, whose
  ~207-day history is not near the retention edge.
- **15m window is short (~51 days, one regime).** The 1h window (~207 days) is the venue's full
  reachable history: `regime_adx_key`, `stop_params_by_interval`, `allocator_max_concurrent_strategies`
  are today's live values (2026-07-31) — a config change at any of those knobs invalidates this
  read. `stop_params_by_interval` floors are OUT OF SCOPE for this story (see STRAT-006) but MUST
  be raised before either candidate goes live — see STRAT-006/007/008 fee arithmetic blocks.
