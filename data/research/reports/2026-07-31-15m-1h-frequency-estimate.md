# 15m/1h Middle-Book Frequency Estimate — 2026-07-31

**Story:** C3 (Net-Edge Reset, Phase C) — supports Docs/Strategy_Specs/STRAT-006/007/008.
**Tool:** `scripts/estimate_setup_frequency.py` (real HL bars via `src/backtest/hl_source.py`;
NOT `yahoo_source`, NOT synthetic). Test: `tests/unit/test_estimate_setup_frequency.py`.
**Verdict:** combined estimated frequency **17.14 trades/day** — clears the ≥5/day AC by a wide
margin, but read the Limitations section below before treating that number as load-bearing.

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

**≥5 trades/day book-wide AC: MET** (17.14 ≥ 5), with the caveats below.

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
- **15m window is short (~51 days, one regime).** The 1h window (~207 days) is the venue's full
  reachable history: `regime_adx_key`, `stop_params_by_interval`, `allocator_max_concurrent_strategies`
  are today's live values (2026-07-31) — a config change at any of those knobs invalidates this
  read. `stop_params_by_interval` floors are OUT OF SCOPE for this story (see STRAT-006) but MUST
  be raised before either candidate goes live — see STRAT-006/007/008 fee arithmetic blocks.
