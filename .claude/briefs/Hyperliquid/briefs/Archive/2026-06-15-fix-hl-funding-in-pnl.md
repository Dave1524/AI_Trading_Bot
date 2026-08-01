# Brief: HL funding in paper P&L (propagate + apply the ingested funding rate)
**Track:** Hyperliquid  **Date:** 2026-06-14  **Type:** fidelity fix (honest net P&L), small
**Origin:** Fee-drag review (2026-06-14) of the N=218 loss diagnosis. Cluster 5b — perps funding is hardcoded to zero in P&L, so net P&L and any held-position logic are blind to it.

## Why (evidence)
This is a **perps** bot, but funding never touches P&L:
- The settlement estimator computes `net = gross - fee + funding` with **`funding = 0.0` hardcoded** ([hl_executor_agent.py:1365](src/agents/hl_executor_agent.py:1365)); every record writes `funding_usd: "0"`.
- The data IS ingested: `normalize.py:124` parses `ctx["funding"]` into a `funding_rate`, and the `Funding` domain event exists (`domain/events.py:50`). But the data pipeline does **not** publish `funding_rate` into the executor's feature snapshot (`hl:features:{symbol}:latest`), so the executor cannot see it even if it wanted to.

Impact today is small (sub-minute-to-minutes holds → tiny funding), so this is **fidelity + future-enabling**, not a P&L mover right now. But: (a) it makes net P&L honest, (b) it's a prerequisite for any longer-hold or funding-aware strategy (the funding-arb idea in the review), and (c) it removes a silent "funding = free" assumption that will bite the moment hold times grow.

## What (the task)
1. **Propagate** the current funding rate per symbol from the data pipeline into the executor-visible feature snapshot (`hl:features:{symbol}:latest`), reusing the value `normalize.py` already parses.
2. **Apply** it at settlement: replace the hardcoded `funding = 0.0` with a computed funding cost/credit based on position notional, the funding rate, and hold duration, with the correct sign by side.

```
funding_usd = side_sign × notional × rate_per_interval × (hold_seconds / interval_seconds)
# LONG pays when rate > 0 (side_sign = -1 for a long paying); SHORT receives. Confirm sign convention against a known fill.
```

## Where (integration points — verified)
- **Settlement:** the estimator returning `{gross_pnl_usd, fee_usd, funding_usd, net_pnl_usd, …}` ([hl_executor_agent.py:~1360-1378](src/agents/hl_executor_agent.py:1360)). `net = gross - fee + funding` is already the formula — only `funding` needs computing. `entry_px`, `size`, `side_raw`, `exit_px` are all in scope there; hold duration comes from the trade-log entry/exit timestamps.
- **Propagation:** `normalize.py` (~line 120-140) parses `funding_rate`; the data pipeline / `stream_writer` that builds `hl:features:{symbol}:latest` does NOT currently include it (grep of pipeline + stream_writer for "funding" = empty). Add `funding_rate` to the published snapshot, then read it in the executor at settlement.
- **Reporting:** `hl_fills.funding_usd` and `net_pnl_usd` columns already exist — they just receive 0 today. The journal `realized_R` is gross and stays gross (R is a gross-edge metric); funding shows in the dollar/net columns and the daily analysis money side.

## Design fork (implementer picks, recommend `close_time`)
Funding accrual granularity:
- **`close_time`** (recommended): settle once at close, prorated by hold duration (`notional × rate × hold/interval`). Simple, correct enough for the minute-scale holds; matches the existing close-time settlement.
- **`per_interval`**: accrue at each funding timestamp crossed during the hold. More faithful for multi-hour holds; defer until hold times actually grow.

## Tests (TDD)
- `tests/unit/test_hl_funding_pnl.py` — sign correctness (LONG pays / SHORT receives when rate > 0, and the reverse when rate < 0); `funding_usd ≈ 0` when `rate = 0` or `hold ≈ 0`; proration by hold duration; `net_pnl = gross - fee + funding` holds.
- Wiring test: a settled paper trade with a non-zero published `funding_rate` writes a non-zero `funding_usd` and the matching `net_pnl_usd`.
- Gate: `make test-hl` + `make lint`.

## Caveats (state in the PR — verify before trusting magnitude)
- **Funding interval/convention is the trap.** Hyperliquid settles funding hourly; the `Funding.funding_rate` code comment says "per 8h". Before trusting the magnitude, confirm (a) the HL funding interval and (b) whether the ingested `ctx["funding"]` value is per-hour or per-8h, and prorate accordingly. Getting the interval wrong is an 8× error.
- **Sign convention** — verify long-pays-positive against one real funding payment rather than assuming.
- Rate must be reasonably current at settlement; if missing/stale, default `funding = 0.0` (fail-safe, no worse than today).
- Magnitude is small at current hold times — don't oversell the P&L impact; the value is correctness + enabling longer holds.

## Out of scope / don't
- A funding-arb / cash-and-carry **strategy** (separate — this brief only makes the P&L honest).
- Re-deriving the journal R-multiples net of funding (R stays a gross-edge metric).
- Live funding accounting from the exchange (`accounting_source: "estimated"` stays; reconcile against real funding payments is a later, separate task).

## Ops
Restart `run_hl.py` after merge (config/pipeline read at startup). On the VPS, rebuild/restart `hl-trading-bot`.
