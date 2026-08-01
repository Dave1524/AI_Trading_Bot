# Brief: Interval-aware signal staleness gate (P0 — unblocks the HTF book)
**Date:** 2026-07-14   **Verify:** `make test-hl` + `make test` + `make lint`
**Track:** HL — live-track (`src/agents/hl_risk_agent.py`). **Isolation:** branch. **Slug:** hl-interval-aware-signal-staleness
**Decision context:** 2026-07-12 deep-research report §3 B1 (P0). Adversarially CONFIRMED (§7).

## Why (one paragraph)
Every HTF (1d) signal since the 06-23 HTF deploy is rejected by `HLRiskAgent._is_stale_signal`. HTF
signals carry the daily **bar-open** `exchange_ts` (stamped `bar.open_ts_ms` in `online.py`), which is
~24h old the instant the bar closes, while the gate rejects anything older than the 1m-era SPEC-000
default `stale_data_threshold_sec = 30`. Consequence: **zero HTF trades ever**, and the live book
degenerated to 100% `hl_mean_reversion` (1m) — the setup everyone agrees is below the fee floor. This
unblocks the only strategy with a reproducible net edge (`hl_range_reversion`, +43R BTC / +46R ETH on
3.5y of HL 1d data).

## Acceptance criteria (WHAT, not HOW)
1. The staleness ceiling is **interval-aware**: a signal from a strategy whose `StrategyMeta.bar_interval`
   is HTF (5m/15m/1h/4h/1d) is measured against a window scaled to its bar interval (~1.5× the bar),
   not the flat 30s.
2. **1m behaviour is byte-identical** to before — the strict `stale_data_threshold_sec` gate still
   applies to 1m signals (anti-replay intent preserved; stamping close-time was rejected because it hides
   real staleness).
3. Parametrized regression test: a **1d signal aged 5 min PASSES**; a **1m signal aged 5 min REJECTS**;
   a **1d signal aged >1.5 bars (e.g. 40h) REJECTS** (replay still caught).
4. **Track hygiene:** `make test-hl` + `make test` + `make lint` green; no live enablement/deploy; the
   fix is a single risk-side site (preserves anti-replay); interval→ms truth stays single-owner.

## Out of scope
- No strategy-side close-time stamping (rejected: hides real staleness). No deploy. No allocator/enablement
  change (B3 is a separate PR). No `no_trade_zone`/falling-knife 1d re-scope (B8b/c, separate PR).
