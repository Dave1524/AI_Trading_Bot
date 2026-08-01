# Exit Engine — Brief Set (Epic: Risk-Managed Exits, HL-first)

Implementation briefs for the **Risk-Managed Exits** epic (principled stop-loss + take-profit on Hyperliquid perps). Design anchor: [`Docs/Architecture_Specs/SPEC-009-HL-Exit-Engine.md`](../../../../Docs/Architecture_Specs/SPEC-009-HL-Exit-Engine.md).

Generated 2026-06-08 from the epic + two expert reviews (`EXIT_ENGINE_REVIEW.md`, `hl_exit_engine_feedback.md`), then orchestrator-reconciled for cross-brief consistency. **Polymarket is deferred** — only SPEC-009 §12 carries design notes so HL choices stay PM-compatible.

---

## Build order (dependency DAG — not a strict line)

| Wave | Stories | Brief |
|------|---------|-------|
| 1 (parallel) | **01**, **02** | foundation data + the stop engine |
| 2 | **03** (←02), **04** (←02) | sizing + targets |
| 3 | **05** (←02,03), **07** (←03) | perps guard + portfolio heat |
| 4 | **06** (←02,04,05), **08** (←01,02,03,04) | executor/lifecycle + validation gate |

| # | Brief | Closes (reviewer concern) | `/implement` |
|---|-------|---------------------------|--------------|
| 01 | [MAE/MFE + R-multiple instrumentation](hl-exit-01-mae-mfe-r-metrics.md) | "Most important omission" — measure before optimizing | `/implement .claude/briefs/Hyperliquid/exit-engine/hl-exit-01-mae-mfe-r-metrics.md` |
| 02 | [ATR + structure stop engine (regime-adaptive k)](hl-exit-02-stop-engine.md) | Real stops + regime awareness; first reader of `hl:regime:current` | `/implement .claude/briefs/Hyperliquid/exit-engine/hl-exit-02-stop-engine.md` |
| 03 | [risk_per_trade_pct + size-from-stop (+ Kelly cap)](hl-exit-03-size-from-stop.md) | risk%-orthogonal-to-notional-cap | `/implement .claude/briefs/Hyperliquid/exit-engine/hl-exit-03-size-from-stop.md` |
| 04 | [Targets: asymmetric/trailing, net-of-costs](hl-exit-04-targets.md) | Slippage+funding in expectancy; removes the 2:1 rule | `/implement .claude/briefs/Hyperliquid/exit-engine/hl-exit-04-targets.md` |
| 05 | [Perps liquidation- & funding-aware guard](hl-exit-05-perps-guards.md) | Stop sits inside liquidation; funding-bounded holds | `/implement .claude/briefs/Hyperliquid/exit-engine/hl-exit-05-perps-guards.md` |
| 06 | [Executor: trigger orders + lifecycle SM + failure-safe](hl-exit-06-executor-lifecycle.md) | Stop-failure handling, lifecycle SM, **closes Snag #36** | `/implement .claude/briefs/Hyperliquid/exit-engine/hl-exit-06-executor-lifecycle.md` |
| 07 | [Portfolio heat & correlation engine](hl-exit-07-portfolio-heat.md) | Σ open R + sector heat limits | `/implement .claude/briefs/Hyperliquid/exit-engine/hl-exit-07-portfolio-heat.md` |
| 08 | [Risk-of-ruin (MC) + walk-forward validation gate](hl-exit-08-validation-gate.md) | Risk-of-ruin, per-archetype expectancy — pre-live gate | `/implement .claude/briefs/Hyperliquid/exit-engine/hl-exit-08-validation-gate.md` |

Run each with `/implement <path>` then `/finish <path>` (named-brief mode — independent of `current.md`). Do not start a story until its dependencies are merged and `make test-hl` is green.

---

## Canonical conventions (LOCKED — orchestrator-reconciled)

The 8 briefs were written by parallel agents that initially diverged on shared names. These are the authoritative decisions; where an individual brief's body still shows the old form, **this section wins**.

1. **Module layout**
   - `src/exits/` — *pure* exit calculators (no Redis, no `contracts`): `stop_engine.py` (`StopPlan`, `compute_stop_plan`), `target_planner.py` (`TargetPlan`, `compute_target_plan`), `chandelier.py`, `trade_journal.py`. The shared `src/exits/__init__.py` is created idempotently by whichever story lands first.
   - `src/risk/` — risk **gates** returning `RiskDecision`: `hl_perps_guard.py` (05), `portfolio_heat.py` (07), `hl_stop_hit_monitor.py` (06); plus the reworked `hl_sizing.py` (03).
   - `src/execution/` — `lifecycle.py` (06, the trade-lifecycle state machine).
   - `src/storage/` — `journal_repo.py` (01).
   - `src/validation/` — Monte-Carlo / walk-forward harness (08).
   - There is **no** `src/exit_engine/` package and **no** `src/risk/hl_stop_calculator.py` / `hl_target_calculator.py` (earlier-draft names — superseded).

2. **One context builder.** Extend the existing `build_context_from_signal(symbol, setup_id, side, confidence, exchange_ts, features=None, stop_plan=None, target_plan=None) -> PreTradeContext`. Story 02 adds `stop_plan` (populates real `stop_loss` + `exit_rules.invalidation_price`); Story 04 adds `target_plan` (populates `exit_rules.targets`/`partials`). There is **no** separate `build_context_with_stop`. `context.py` imports `StopPlan`/`TargetPlan` from `exits.*` under `TYPE_CHECKING` (one-way dependency, no cycle).

3. **Sizing.** Story 03 adds `compute_size_from_stop(signal, capital_usd, stop_distance, config)` to `hl_sizing.py` and keeps the legacy `compute_size(signal, capital_usd, atr, config)` intact (deprecated docstring; ATR-proxy fallback only).

4. **Data flow.** `compute_stop_plan` → `StopPlan` → (a) `build_context_from_signal(stop_plan=)`, (b) `compute_size_from_stop(stop_distance=stop_plan.stop_distance)`, (c) `compute_target_plan(stop_plan=)`. The caller holds the `StopPlan`; no tuple-returning builder is needed.
   - **Config sourcing is NOT free (verified 2026-06-08, Story 02 landed).** `compute_stop_plan`'s `config` arg expects the `hyperliquid.exits.stop_engine` sub-dict (`k_atr_trend`/`k_atr_range`/`k_atr_volatile`/`structure_buffer_pct`/`atr_key`). Those keys exist in `config/defaults.yaml`, but **nothing surfaces them today**: `load_config()`'s `_SECTION_CLASSES` has no `hyperliquid` entry, so the entire `hyperliquid:` block is dropped, and `load_hl_config()` reads a different file and parses only connection fields. Whoever wires the caller MUST add a config accessor — either add a schema section + `_SECTION_CLASSES` entry for `hyperliquid.exits` (formalization fits Story 03's pattern), or read the sub-dict straight from the YAML — and pass that dict in. The engine reads each key with a safe default, so a missing/partial dict yields the documented defaults (no crash), but **production-tuned values will never reach it until an accessor exists**.

5. **Track + safety rules** (per brief): HL only — `Side.LONG/SHORT`, no `contracts/` imports, `exchange_ts` int ms, paper-mode only. Failure-safe: a `None` stop plan aborts the trade. Tests in `tests/unit/` (parallel tree), run via `make test-hl`.

---

## Open [VERIFY] items (resolve against primary sources before hard-coding)

Rolled up from the briefs + SPEC-009 §14:

- **Turtle** N = 20-period ATR, 2N stop, ½N adds, ~2%/unit (vs Wilder ATR smoothing in `StreamingATR`).
- **Chandelier** 3×ATR(22) ceiling; Parabolic SAR step/max (Story 04).
- **HL funding** interval + rate mechanics (hourly; 8h rate / 8) — net-target math (Stories 04/05).
- **HL liquidation / maintenance-margin** formula — liquidation-distance guard (Story 05/06).
- **Regime k defaults** (TRENDING 2.5 / RANGE 1.5 / VOLATILE 3.0) — calibrate empirically from Story 01 MAE data, not folklore.
- **SPEC-000 reconciliation** — `max_position_pct` 0.3% is a *notional* cap; `risk_per_trade_pct` (default 0.5%) is a *different* quantity (Story 03).

---

## Provenance

Authored by background workflow `exit-engine-briefs` (9 agents, Sonnet writers). Reconciliation pass (module layout, single builder, SPEC §15 story map) applied by the orchestrator on 2026-06-08.
