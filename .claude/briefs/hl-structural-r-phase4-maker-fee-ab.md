# Phase 4 (roadmap) — maker-fee A/B (taker 5 bps → maker 3 bps)

> Half-page roadmap. The **second dollar lever** (the first is captured move, Phase 1). Independent
> of structural R in principle — but its design is **partially answered by Phases 1–2**: DoopieCash
> enters with **limit orders at structural levels** (§6), which are inherently *maker* fills. So this
> phase is best run **after** structural entries exist, when the realistic question becomes "what's
> our taker/maker mix and what does post-only cost us in missed fills." Canonical: original P4.

## Why / dependency
Realized round-trip fee is **5.0 bps** (HL taker 2.5/leg, paper models 0 slippage); gross captured is
~1.8–2.0 bps. Even after Phase 1 lifts captured move, **cutting the fee from 5 → ~3 bps** (maker)
directly widens `net_R` for every trade. At HL's schedule that is roughly a 40% fee cut — the largest
*pure-cost* lever available. But maker (post-only) orders trade immediacy for price: they may not
fill, miss the entry, or suffer adverse selection. So this is an **A/B**, not a flip.

## Goal
Measure, in **dollars**, whether routing entries (and where safe, exits) as post-only maker orders
nets positive after accounting for **missed fills + adverse selection**, vs the taker baseline. Ship
the winner behind a config flag.

## Sketch (seams only)
- **Fee model is already parameterized:** `target_planner._fee_bps` reads `taker_fee_entry_bps` /
  `taker_fee_exit_bps` (`config/defaults.yaml` `hyperliquid.exits.target_planner`, default 2.5 each).
  A maker arm sets these to the maker schedule so the cost screen reflects the cheaper round trip. The
  **edge_vs_cost gate** `round_trip_bps` (HL risk dict) must move in lockstep for the arm.
- **Execution side:** the executor places the order — add a post-only/maker order-type path and a
  fill-or-reprice/timeout policy (a maker that doesn't fill within N must cancel or cross). Trace the
  executor's order placement (`src/agents/hl_executor_agent.py` / `clob`-equivalent) at promotion.
- **A/B harness:** reuse the shadow-A/B reporting (`report_shadow_ab.py` exists) — split by
  `fee_mode` (taker | maker), compare net_$/trade, fill rate, and realized-vs-expected slippage.
- **Paper-slippage caveat:** paper models 0 slippage, which *flatters maker missed-fill economics*;
  the A/B must model or annotate the missed-fill / reprice cost, else maker looks free. State this
  loudly — it is the central validity threat.

## Key risks / open decisions
- Missed fills are the whole game — a maker entry that misses the structural level is a *worse*
  outcome than a taker fill; the harness must count opportunity cost, not just fee saved.
- Interaction with Phase 1/2: if structural entries already rest as limits at the range line, part of
  this is *already* maker — measure the actual taker/maker mix first; the A/B may reduce to "exits
  only."

## Promote-to-brief trigger
Phase 1 (and ideally 2) live, with a measured taker/maker entry mix and a soak baseline to A/B
against. Can run in parallel with Phase 3 (orthogonal surface).
</content>
