# Brief: HL maker-execution spike (post-only entry path + paper maker-fill model)
**Track:** Hyperliquid  **Date:** 2026-06-14  **Type:** SPIKE (investigation + measurement, not a clean feature)
**Origin:** Fee-drag review (2026-06-14) of the N=218 loss diagnosis. Cluster 4 — the bot is 100% taker; the single biggest fee lever (taker 0.045% → maker 0.015%) is completely unexplored.

## Why (evidence)
The system is **net-negative because fees exceed the per-trade gross edge** (+1.7 bps/trade gross vs ~5–20 bps round-trip cost). Today every HL fill is a taker:
- Paper entries sweep the L2 book (IOC), charged `taker_fee_entry_bps`; live entries/exits hardcode `order_type="Market"` → `{"limit": {"tif": "Ioc"}}`. Every fill stamps `liquidity_role: "taker"`.
- `default_order_intent: "MAKER_LIMIT"` (config schema) and `fee_bps_maker` (CostModelConfig) **both exist and are never read** — dead config.

Shifting entries to **post-only maker** orders cuts the per-leg fee ~2/3. That is the largest unexplored lever on the net-P&L problem.

**This is a SPIKE, not a feature**, because maker execution is not free for a directional scalper: a passive post-only limit may **never fill** (the move runs without you) and suffers **adverse selection** (you preferentially fill when price comes back through your limit, i.e. when you're wrong). The spike's job is to **measure** whether the fee saving survives the missed-fill + adverse-selection cost — not to assume it does.

## What (the task)
Add a maker entry path behind a config flag and a **paper maker-fill model**, then A/B it against taker over a paper session and report the net-P&L delta.

1. **Order-intent flag.** Wire the dead `default_order_intent` into a real `order_intent ∈ {TAKER_IOC, MAKER_POST_ONLY}` knob the executor reads at entry. (Consider per-setup later — see fork.)
2. **Live encoding.** Add a post-only TIF to `exchange_client._encode_order_type`: Hyperliquid's Add-Liquidity-Only → `{"limit": {"tif": "Alo"}}` (an Alo order that would cross is rejected, not crossed). Verify the exact TIF string against the HL exchange API before trusting it.
3. **Paper maker-fill model (the crux).** A post-only limit does NOT sweep the book. Model a resting limit at the near touch that fills **only if a later tick trades through it** within a bounded wait, else it cancels unfilled (gasless on HL). Emit an explicit `filled: bool` and time-to-fill. Charge `fee_bps_maker`, stamp `liquidity_role: "maker"`.
4. **Measure.** Over a paper run, report: maker fill rate, avg time-to-fill, realized fee saved, and **net-P&L(maker) − net-P&L(taker)** on the same signal stream. This is the deliverable — a go/no-go number, not just code.

## Where (integration points — verified)
- **Executor entry path:** paper goes through `src/execution/paper_sim.py` (`PaperSim.simulate`, book-sweep today); live through `exchange_client.place_order(order_type=…)`.
- **Encoding:** `src/venues/hyperliquid/exchange_client.py` `_encode_order_type` (lines ~247–253) — today Market→Ioc, default→Gtc. **No Alo path exists** — add it. `HLExchangeClient` is hand-rolled (signs EIP-712, POSTs `/exchange`), NOT the official SDK; testnet-only unless `HYPERLIQUID_ALLOW_MAINNET=1`.
- **Fee/role:** `_paper_fee_usd` reads `taker_fee_entry_bps`/`taker_fee_exit_bps` ([hl_executor_agent.py:1349](src/agents/hl_executor_agent.py:1349)); settlement hardcodes `liquidity_role: "taker"` (lines ~1376, ~1427). Add a maker branch keyed off the fill's role.
- **Config in BOTH dicts:** `src/risk/hl_default_risk_config.py` (`DEFAULT_HL_RISK_CONFIG`) AND `scripts/run_hl.py` (`_DEFAULT_RISK_CONFIG`). New: `order_intent` (default `TAKER_IOC` — do NOT flip the default in this spike), `maker_fill_max_wait_sec`, `maker_fee_entry_bps`/`maker_fee_exit_bps` (default 1.5, ≈ HL maker 0.015%).

## Design fork (implementer picks, recommend `simple` + `per_setup` off)
- **Fill-model fidelity:** `simple` (recommended) — fill iff next-bar high/low crosses the resting limit within `maker_fill_max_wait_sec`, else cancel — gets a directional read fast. `full` — a resting-order book simulation across ticks — defer unless the spike says maker is worth it.
- **Scope of maker:** `global` flag for the spike; note that maker likely suits `hl_mean_reversion` (you WANT to rest a fade) far better than `hl_trend_continuation` (you're chasing — can't rest). A `per_setup` order-intent is the obvious follow-up if the global number is mixed.

## Tests (TDD)
- `tests/unit/test_paper_maker_fill.py` — pure fill model: limit crossed within wait → filled at maker px, `fee_bps_maker` applied, role=maker; not crossed → unfilled (no position, no fee); boundary (touch == limit).
- `test_hl_exchange_client.py` — `_encode_order_type` emits `{"limit": {"tif": "Alo"}}` for the post-only intent; Market still → Ioc.
- `TestOrderIntentRouting` in `tests/unit/test_hl_executor_agent.py` — `order_intent=MAKER_POST_ONLY` routes the maker path; default `TAKER_IOC` unchanged (regression guard).
- Gate: `make test-hl` + `make lint`.

## Caveats (state in the PR — do NOT hand-wave these)
- **Missed fills are the whole risk.** If the spike doesn't measure fill rate + adverse selection, it's worthless. A maker bot that fills 40% of signals — and the 60% it misses are the winners — can be *worse* than taker despite lower fees.
- **Live maker needs order-lifecycle management** (rest, reprice, cancel-on-stale) the bot doesn't fully have. The spike validates in paper; live maker is a larger follow-up.
- **Alo semantics:** an Alo order that would immediately cross is rejected — the executor must handle a rejected-entry (treat as no-fill, not an error).
- Keep `order_intent` default = `TAKER_IOC`. This spike measures; it does not flip live behavior.

## Out of scope / don't
- Full market-making / grid ladders (different strategy class — separate).
- Swapping `HLExchangeClient` for the official SDK or CCXT (not needed; just add the Alo encoding).
- The edge-vs-cost gate (separate brief `fix-hl-edge-vs-cost-gate.md`) — complementary, not this.

## Ops
Spike only — no live behavior change while `order_intent` stays `TAKER_IOC`. Restart `run_hl.py` to load new knobs when A/B-testing the maker path in paper.
