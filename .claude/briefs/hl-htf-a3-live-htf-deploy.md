# Phase A3 — Live HTF deploy of the GO candidates (HTF re-basing epic)

> **Epic:** `.claude/briefs/hl-htf-rebasing-epic.md`. Third of five phases.
> **Gate in:** A2 produced a written GO/NO-GO + winning `bar_interval` for each calibration candidate
> and recorded it in `DOC-004`. A3 takes only the **GO** candidates live on their winning timeframe.
> NO-GO candidates stay paused / 1m and are not touched here (the prune is Phase P).

## Why (context)

A1 built the substrate (a strategy can run live on its declared bar interval against that interval's
features and interval-floored stop). A2 proved, with the honest-cost harness, which setups clear the
12 bps cost at which timeframe. A3 is where the epic thesis finally reaches the live book: the *same,
already-built* pattern logic now runs on a fee-surviving horizon instead of fee-dominated 1m. There is
no new pattern logic and no new engine seam — A3 is a configuration + paper-soak phase that flips the
A2 winners on, lets the allocator govern them, and verifies the live trade *shape* matches the
backtest expectation. A live/backtest divergence is itself the signal that A1's HTF feature routing or
the live fee model differs from the sim — so the soak is a verification, not a formality.

## Approach (WHAT — implementer owns the code)

- **Bind each GO candidate to its winning interval.** Set `meta.bar_interval` to the A2-proven
  interval on each GO strategy. Commit its per-interval `timeframe_params` row (the values A2 tuned)
  into **both** HL config homes so they cannot drift.
- **Let the allocator govern.** The allocator already lowers `capital_pct` and the registry plumbs the
  override — do not invent a parallel sizing path. Confirm the regime rules **admit** each GO strategy
  at its interval (a strategy whose `valid_regimes` the allocator never activates would be silently
  dormant). Add the strategy to the allocator's known-setups pool if it is new there.
- **Failure-safe at warmup.** An HTF strategy needs its interval's history (e.g. ~60× the bar interval
  for range levels) before it can fire. Until warm, it must be **silent**, not error — confirm the
  fallback-to-quiet path holds and that the engine does not fall back to evaluating it at 1m.
- **Paper soak — verify shape against the A2 backtest.** Track per GO strategy:
  - net **$/trade** (the dollar lever — must track the A2 net-of-cost expectation),
  - **gross bps captured/trade** vs the 12 bps round-trip cost (must clear it),
  - **target-hit rate**,
  - **hold-time distribution** — should lengthen to roughly the bar interval; a hold time still at 1m
    scale means the strategy is being mis-triggered and A1 routing is suspect.
  Compare each against the strategy's A2 backtest expectation. Flag any material divergence as a
  routing/fee bug, not as live noise.

## Files to modify

- `src/strategy/plugins/` (set `meta.bar_interval` on each GO strategy)
- `src/strategy/timeframe_params.py` (commit the A2-tuned per-interval rows)
- `src/risk/hl_default_risk_config.py` AND `scripts/run_hl.py` (both config homes — any knob the GO
  rows reference; allocator known-setups / regime-rules entries if the strategy is new to the pool)
- `Docs/DOC-004-Development_Plan.md` (record what went live, on which interval, with the soak baseline)

## Files to create

- None (configuration + soak; no new module).

## TDD (`make test`)

- **GO strategy evaluates on its HTF bar, not 1m:** a strategy bound to (e.g.) 1h is triggered once per
  1h bar close and not on intervening 1m snapshot updates (regression-locks A1's per-interval routing
  for the now-live config).
- **Interval-floored stop applies live:** the GO strategy's resolved stop uses its interval's
  `stop_params_by_interval` row + `timeframe_params` override, not the 1m row.
- **Allocator governs the GO strategy:** with the allocator enabled and its regime active, the GO
  strategy's `capital_pct` reflects the allocator override; with the regime inactive it does not fire.
- **Warmup is silent:** before the GO strategy's interval history is warm, it emits no signal and does
  not error or fall through to a 1m evaluation.
- **Both config homes agree:** a test asserts the GO rows in `src/risk/hl_default_risk_config.py` and
  `scripts/run_hl.py` do not drift (parity guard).
- **1m book unaffected:** every still-1m strategy is byte-identical in call count and signals
  (regression); Polymarket untouched.
- The per-interval live routing touches the integration e2e — run **`make test`** (full), not just
  `make test-hl`, plus `make lint`.

## Exit criteria

- Each A2-GO candidate **emits live on its HTF bar**, sized by the interval-aware stop, governed by the
  allocator. NO-GO candidates remain paused / 1m.
- Paper soak shows **hold times at the bar interval** and **net $/trade tracking the A2 backtest**;
  gross bps captured/trade clears the 12 bps round-trip cost. Divergence investigated and resolved or
  documented.
- Deploy is the standard engine path: VPS `root@138.201.88.30`, `/root/AI_Trading_Bot`, `venv/`,
  systemd `hl-trading-bot` — `git pull` + `systemctl restart hl-trading-bot` (rides the ~30s lock-TTL
  backoff), **no docker rebuild for the engine**. Only restart `hl-dashboard-api` if an API/replay
  surface changed. Allow the HTF warmup before expecting signals (silent until then is expected).
- `make test` (full) + `make lint` green.

## Constraints (epic cross-cutting rules — honour verbatim)

- **HL-isolated:** no `contracts` import, no Polymarket / shared `config.risk.*` change.
- **Both config homes:** any HL risk/strategy knob → `src/risk/hl_default_risk_config.py` AND
  `scripts/run_hl.py`.
- **Research isolation:** backtest trades `variant=bt_*`, never mixed with `variant='live'`.
- **Honest cost model:** 12 bps round trip (taker + slippage).
- **Failure-safe:** every HTF path falls back to 1m on warmup / absent features.
