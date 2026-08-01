# Phase P — Prune the live book (HTF re-basing epic)

> **Epic:** `.claude/briefs/hl-htf-rebasing-epic.md`. Fourth of five phases.
> **Gate in:** A2 produced per-candidate GO/NO-GO verdicts and `hl_trend_continuation` is already a
> recorded NO-GO. P uses those verdicts plus a fresh multi-timeframe sweep of every *other* live/paused
> setup to retire whatever survives fees at **no** timeframe. P depends on A2's method and verdicts; it
> can run in parallel with A3 (A3 deploys winners, P retires losers — disjoint sets).

## Why (context)

The epic thesis is that a setup only earns a place in the live book if it captures a gross move bigger
than the 12 bps round-trip cost at *some* timeframe. A2 found the winners; the corollary is that any
setup which is net-negative after cost at **every** interval is dead weight — it dilutes the
allocator's pool, muddies attribution, and bleeds fees for no edge. The `hl_trend_continuation` pause
(`ec173e7`) is the precedent: a setup proven NO-GO across regimes was disabled in config, its verdict
logged, and the code kept for cheap re-enable. Phase P generalises that precedent into a deliberate
book-hygiene pass so the live book reflects only fee-surviving setups.

## Approach (WHAT — implementer owns the code)

- **Enumerate the candidates.** Every setup currently **live or paused** that A2 did not already adjudge
  GO: the A2 NO-GO candidates, any A2-flagged prune candidate (e.g. `hl_abrupte_ontsnapping` if A2
  flagged it), and any setup A2 never examined. `hl_trend_continuation` is already NO-GO and stands as
  the worked example, not a re-run.
- **Run the honest-cost harness at 1m / 15m / 1h / 1d** for each candidate, net of the 12 bps
  round-trip cost, across the reachable regime windows (remember the yfinance cap: 1h/15m ≈ 730 days,
  so the 2022 bear proxy is **1d-only**). A setup is **pruned** only if it is net-negative after cost
  at **every** interval tested — a single fee-surviving interval disqualifies it from pruning (it
  belongs in A2/A3 instead).
- **Retire the pruned setups.** For each: disable it in the registry/config (mirror the
  `trend_continuation` pause), **remove it from the allocator's known-setups pool** so the book and the
  allocator agree, and **keep the code** (mark dormant — cheap to re-enable if the Track-A archives
  later change the verdict). Record the multi-timeframe net-of-cost verdict + evidence in `DOC-004`.
- **Both config homes.** The disable/known-setups changes land in `src/risk/hl_default_risk_config.py`
  AND `scripts/run_hl.py` — must not drift.

## Files to modify

- `src/risk/hl_default_risk_config.py` AND `scripts/run_hl.py` (disable pruned setups; remove from the
  allocator known-setups pool / regime rules — both homes)
- `src/strategy/plugins/` (mark pruned strategies dormant if the registry needs an enabled flag touched
  — code retained, not deleted)
- The allocator's known-setups source (`_ALL_KNOWN_SETUPS` / families) wherever it lives in config
- `Docs/DOC-004-Development_Plan.md` (record each retirement with its multi-timeframe verdict + evidence)

## Files to create

- None.

## TDD (`make test`)

- **Pruned setup does not emit live:** a setup marked dormant in config produces no signal in the live
  evaluation path, at any interval.
- **Allocator pool excludes pruned setups:** the allocator's known-setups pool no longer contains a
  pruned setup, so it is never allocated capital; a surviving setup is still present.
- **Survivor untouched:** a fee-surviving (non-pruned) setup is byte-identical in behaviour
  (regression) — P retires losers without disturbing winners.
- **Both config homes agree:** parity guard that the disable/pool edits match across
  `src/risk/hl_default_risk_config.py` and `scripts/run_hl.py`.
- **Re-enable is cheap:** flipping a pruned setup's enable flag restores its signal emission (proves the
  code was kept, not deleted).
- **Polymarket regression + 1m book unaffected** (track-boundary guard).
- The config/registry changes touch the live evaluation path and allocator wiring exercised by the
  integration e2e — run **`make test`** (full) + `make lint`.

## Exit criteria

- The live book contains **only fee-surviving setups**; every retirement has a recorded
  multi-timeframe (1m/15m/1h/1d) net-of-cost verdict in `DOC-004`.
- The allocator's known-setups pool (`_ALL_KNOWN_SETUPS` / families) is updated to match the pruned
  book — book and allocator agree.
- Pruned code is retained and dormant (re-enable is a config flip), not deleted.
- `make test` (full) + `make lint` green. Deploy via the standard engine path (systemd
  `hl-trading-bot`, no docker rebuild) once verdicts are recorded.

## Constraints (epic cross-cutting rules — honour verbatim)

- **HL-isolated:** no `contracts` import, no Polymarket / shared `config.risk.*` change.
- **Both config homes:** any HL risk/strategy knob → `src/risk/hl_default_risk_config.py` AND
  `scripts/run_hl.py`.
- **Research isolation:** backtest trades `variant=bt_*`, never mixed with `variant='live'`.
- **Honest cost model:** 12 bps round trip (taker + slippage).
- **Failure-safe:** every HTF path falls back to 1m on warmup / absent features.
