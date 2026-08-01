# Phase B2 — Funding Carry strategy + funding feed (HTF re-basing epic)

> **Epic:** `.claude/briefs/hl-htf-rebasing-epic.md`. Final phase, second of the two net-new HTF edges.
> **Gate in:** A1 (HTF substrate) + B1 (EWMAC proves the net-new-edge pattern). Carry is the second
> canonical fee-surviving systematic-futures edge (the first being trend).
>
> **PREREQUISITE — read before scoping:** unlike EWMAC, Funding Carry is **not pure price**. It needs a
> **funding-history ingestion feed that does not exist yet**. That feed must ship and be live *before*
> the carry strategy plugin can be backtested or deployed. Treat the feed as a hard sub-gate: no carry
> plugin work until predicted + cumulative funding is in the feature snapshot and the journal.

## Why (context)

Trend (B1/EWMAC) and carry are the two canonical fee-surviving systematic-futures edges, and carry is
the cheapest of all per unit of gross move: you hold the side that is *paid* funding and the edge
accrues hourly with essentially no per-trade churn, so the 12 bps round-trip cost is amortised over a
long hold. On Hyperliquid funding accrues hourly, making carry a naturally slow-horizon HTF sleeve that
complements the structural and trend books with a near-orthogonal return source. But the snapshot today
carries only the spot `funding_rate` off the asset ctx (`normalize.py`) — there is no
predicted-funding, no cumulative-carry accumulation, and the backtest cannot charge/credit funding over
a hold. So B2 is two pieces: **(1)** a funding-history feed (the prerequisite), then **(2)** the carry
strategy that consumes it.

## Approach (WHAT — implementer owns the code)

### Part 1 — Funding-history ingestion feed (MUST ship first)

- **Ingest predicted + cumulative funding** from the HL info endpoint (the `predictedFundings` /
  `fundingHistory` surfaces). Persist to Redis (e.g. a `hl:funding:{symbol}:history` /
  `hl:funding:{symbol}:predicted` key — register the key in the central registry, never build keys
  ad-hoc).
- **Surface it into the feature snapshot** alongside the existing `funding_rate`, so a strategy reads
  predicted funding and accumulated carry as generic feature keys (mirroring how the existing
  `funding_rate` is surfaced). This is a small pipeline addition on the venue + features side.
- **Feed the journal's funding accounting.** The journal already models a `funding` ledger kind, so the
  accounting *shape* exists — wire the ingested funding so both the live journal and the backtest can
  charge/credit it. Extend the OHLC backtest source so the replay can **charge/credit funding over the
  hold** (carry's entire P&L is this accrual minus cost — a backtest that ignores funding is meaningless
  for this sleeve).

### Part 2 — Funding Carry strategy plugin (only after Part 1 is live)

- **New plugin subclassing the base strategy.** `family="carry"`; a **slow `bar_interval`** (carry
  accrues hourly — the horizon should be long enough that accrued carry clears the round-trip fee).
  Signal: **hold the side that is paid** — short when funding is positive (longs pay shorts), long when
  negative — **sized/gated by the carry magnitude net of cost**. Enter only when expected accrued carry
  over the expected hold **clears the round-trip cost** (the cost-clearing threshold is the whole
  go/no-go for carry — the edge is small per unit time).
- **Validate net-of-cost** with the harness now that the backtest models funding: the GO bar is whether
  accrued carry > round-trip cost over realistic holds. Multi-regime, same discipline as A2/B1.
- **Deploy gated like A3** — GO verdict → paper soak (carry P&L tracking the modelled accrual, hold
  times at the slow horizon) → allocator-governed.

## Files to modify

- `src/venues/hyperliquid/normalize.py` (and the venue info-client) — fetch predicted + cumulative
  funding alongside the existing spot `funding_rate`
- `src/features/` (snapshot builder — surface predicted funding + accumulated carry into the snapshot)
- `src/redis_layer/keys.py` (register the new funding-history / predicted keys)
- `src/backtest/pipeline_backtester.py` (charge/credit funding over the hold in the replay)
- The journal funding-ledger wiring (feed the existing `funding` ledger kind from the new feed)
- The strategy plugin registry (register the carry plugin)
- `src/risk/hl_default_risk_config.py` AND `scripts/run_hl.py` (both config homes — carry knobs:
  cost-clearing threshold, hold horizon, funding sign gate; allocator known-setups / regime entry)
- `Docs/DOC-004-Development_Plan.md` (record the feed shipping + the carry GO/NO-GO + interval)

## Files to create

- A funding-history ingestion module under `src/venues/hyperliquid/` (or `src/features/`)
- A new Funding Carry strategy plugin module under `src/strategy/plugins/`
- Co-located unit tests for both

## TDD (`make test`)

**Feed (Part 1):**
- **Ingestion parse:** a mocked `predictedFundings` / `fundingHistory` response is parsed into the
  predicted-rate + cumulative-carry shape and persisted under the registered key.
- **Snapshot surfacing:** after ingestion, the feature snapshot exposes predicted funding and
  accumulated carry as generic keys; absent ingestion they are absent/None (failure-safe).
- **Backtest funding accounting:** a replayed hold spanning N funding intervals charges/credits the
  correct accrued funding via the journal's `funding` ledger kind; a zero-funding window is a no-op.

**Strategy (Part 2):**
- **Side follows funding sign:** positive funding → SHORT signal (collect the carry longs pay); negative
  funding → LONG. 
- **Cost-clearing gate:** when expected accrued carry over the hold is **below** the round-trip cost, no
  signal fires; when above, it does — the carry-vs-cost threshold is the gate.
- **Slow cadence:** bound to its slow `bar_interval`, the carry strategy evaluates once per that
  interval's bar close, not at 1m (A1 routing regression).
- **Warmup / absent feed is silent:** with no funding history yet ingested, the carry strategy emits
  nothing and does not error (failure-safe fallback).
- **Honest-cost go/no-go reproducibility:** a fixed funding+price window yields a deterministic
  net-of-cost verdict.
- **Research isolation:** backtest trades carry `variant=bt_*`; **Polymarket regression** intact.
- New feed + plugin touch the live path and e2e → run **`make test`** (full) + `make lint`.

## Exit criteria

- **Funding ingestion live** (predicted + cumulative funding in the snapshot and the journal's funding
  accounting), feeding **both** the carry strategy and the journal — this sub-gate is met *before* the
  carry plugin is deployed.
- Funding Carry is a **registered plugin**, harness-validated **net-of-cost multi-regime GO** (accrued
  carry > round-trip cost over realistic holds), **paper-soaked live** on its slow HTF interval,
  **governed by the allocator**.
- GO/NO-GO + interval recorded in `DOC-004`. If NO-GO, the feed still ships (it has standalone value for
  journal accounting) but the carry plugin stays dormant with the verdict logged.
- `make test` (full) + `make lint` green. Deploy gated like A3 (systemd `hl-trading-bot`, no docker
  rebuild for the engine; only restart `hl-dashboard-api` if an API surface changed).

## Constraints (epic cross-cutting rules — honour verbatim)

- **HL-isolated:** no `contracts` import, no Polymarket / shared `config.risk.*` change.
- **Both config homes:** any HL risk/strategy knob → `src/risk/hl_default_risk_config.py` AND
  `scripts/run_hl.py`.
- **Research isolation:** backtest trades `variant=bt_*`, never mixed with `variant='live'`.
- **Honest cost model:** 12 bps round trip (taker + slippage).
- **Failure-safe:** every HTF path falls back to 1m on warmup / absent features.
