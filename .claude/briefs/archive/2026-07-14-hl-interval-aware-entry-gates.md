# Brief: Interval-aware 1d entry gates — no-trade-zone exemption + falling-knife gate (B8b + B8c)
**Date:** 2026-07-14   **Verify:** `make test-hl` + `make test-unit` + `make lint`
**Track:** HL — live-track entry gates (`src/risk/hl_no_trade_zone.py`, `src/agents/hl_risk_agent.py`,
`src/strategy/plugins/hl_range_reversion.py`, `src/backtest/pipeline_backtester.py`).
**Isolation:** branch. **Slug:** hl-interval-aware-entry-gates
**Decision context:** 2026-07-12 deep-research report §3 B8 (b) + (c). Sequenced **after B1 lands** (PR #42,
merged) — B1 unblocked HTF signals at the staleness gate; B8b/c are the next two 1d-incoherent entry gates
in the same path. B8a (remove `hl_breakout`) already shipped in PR #45.

## Why (one paragraph)
Two entry gates were written for a **1m** world and are now incoherent against the **1d** strategies
(`hl_range_reversion`, `hl_v_reversal`, `hl_ewmac`). **(B8b)** The risk-layer `no_trade_zone` veto reads the
1m-scale `range_pct` feature (computed at the most recent 1m close) but is applied to every setup — so a
daily-extreme signal can be vetoed for sitting mid-range on the *minutes* scale, a category error. **(B8c)**
`hl_range_reversion`'s falling-knife gate confirms a daily fade with an **instantaneous** `l2_imbalance`
sampled once per bar; at 1d that single sample degenerates into a *permanent* veto in a trending book (e.g.
BTC: range_pct 0.088 = LONG band, imbalance −0.89 → never confirms). The backtest that validated this
strategy's edge (+43R/+46R @12bps, A1) ran with this gate **OFF** (price-action mode) — so live is running a
degenerate gate that was never in the validated config. Both fixes make the 1d entry path coherent with the
interval its signals actually live on, and restore live↔harness parity.

## Acceptance criteria (WHAT, not HOW)
1. **B8b — no-trade-zone is interval-scoped.** The `no_trade_zone` veto applies only to signals whose bar
   interval matches the `range_pct` feature's interval (1m). A signal from a non-1m (1d) setup is **not**
   vetoed by the no-trade-zone gate, regardless of the 1m `range_pct` band it happens to sit in. 1m setups
   are vetoed exactly as before (byte-identical).
2. **B8c — falling-knife gate is interval-scoped.** `hl_range_reversion` applies the `l2_imbalance`
   confirmation gate only when its bar interval is 1m. At 1d (its live meta) a non-confirming, opposing, or
   missing `l2_imbalance` no longer blocks the signal — selection falls to structure + the future meta-veto.
   The gate still fires and blocks correctly on the 1m path (pinned by a parametrized test across both
   intervals, so a future re-base to 1m re-enables it automatically).
3. **Parity preserved.** Both the live risk agent and the backtest `PipelineBacktester` resolve the same bar
   interval and feed it to the same pure `no_trade_zone_reason` — no train-serve skew introduced. The
   no-trade-zone default remains ON in live config and OFF in the harness preset (unchanged).
4. **Fail-safe unchanged.** Disabled gate, missing/warmup `range_pct`, missing `l2_imbalance`, unregistered
   setup_id → never raises; interval resolution falls back to "1m" for an unregistered setup (mirrors
   `_max_signal_age_ms` / `_stop_config_for_signal`).
5. **DRY the interval resolution.** The three risk-agent sites that resolve a setup's bar interval via
   `get_meta` collapse to a single `_bar_interval(setup_id)` helper (one owner, no drift).
6. **Track hygiene:** `make test-hl` + `make test-unit` + `make lint` green; no strategy deletion; **no
   deploy** — B8c changes live trade selection, so it ships behind the human merge gate + a separate
   `/deploy`, flagged in the PR for Dave's judgment.

## Out of scope
- No bar-aggregated `l2_imbalance` feature (the report's alternative to dropping the gate) — that needs a new
  feature + harness data and is train-serve-skew-prone; deferred.
- No meta-veto (B4) — that is the eventual owner of 1d entry selection; this brief only removes the
  incoherent gate that stands in front of it.
- No change to 1m strategies' behavior, no threshold retuning, no allocator change.
