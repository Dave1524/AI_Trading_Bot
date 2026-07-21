# SPEC-009: HL Exit Engine — Risk-Managed Stops, Targets & Sizing

> **Status:** Draft — 2026-06-08
> **Author:** PolyScalper Team
> **Track:** Hyperliquid perps (HL-first). Polymarket adaptation deferred — see §12.
> **Depends on:** SPEC-000 (architecture foundation), SPEC-003 (risk management), HL-PR-09 (stop-distance sizing), Story 231 (RegimeClassifierAgent)
> **Closes:** Snag #36 (PreTradeContextValidator blocking=False; empty playbooks pass risk with LOG-ONLY warning)
> **Reviews incorporated:** EXIT_ENGINE_REVIEW.md + hl_exit_engine_feedback.md (both read in full before this draft)

---

## Purpose

Every live Hyperliquid perps position currently carries no per-trade protective stop and no explicit take-profit target. The session drawdown guard (`session_drawdown_pause_pct`) and the notional position cap (`max_position_pct`) provide blunt portfolio-level guardrails, but a single large adverse move — or a streaming adverse position held too long — can exceed the daily loss cap before either guard reacts. This spec closes that gap.

The exit engine makes three guarantees:

1. **Every HL trade carries a principled stop AND target before placement.** `PreTradeContext.stop_loss` and `ExitPlaybook.targets` are populated with real prices derived from entry, ATR, structure level, and regime. The placeholder zero values that exist today (Snag #36) are eliminated at the framework gate.

2. **Size flows from the stop, not from an arbitrary notional cap.** `hl_sizing.compute_size()` already uses `k_atr * ATR` as a proxy stop distance. This spec replaces the proxy with the actual stop price, making sizing and risk accounting consistent.

3. **Failure is safe.** If a protective stop order cannot be placed and confirmed within the configured timeout, the position is immediately flattened with a reduce-only market order. No stop → no position.

Secondary goals: close Snag #36 by lifting `PreTradeContextValidator` to `blocking=True` as the Phase-2 acceptance gate; establish the MAE/MFE & R-multiple measurement framework that will drive all future exit optimization; replace the "Reward:Risk ≥ 2:1" heuristic with a net-expectancy criterion (§7); and provide the statistical validation gate (§11) that must pass before live capital is deployed.

This is a **DESIGN document** — WHAT and WHY, with cited formulas. Implementation lives in the eight stories mapped in §15.

---

## S1. Trade Lifecycle State Machine

The following is the canonical execution flow. Every future implementation MUST honour these states and the guarded transitions between them. Story 06 owns the state machine implementation.

```
SIGNAL
  │
  ▼ [S1.1] Pre-trade validation
PRE_TRADE_VALIDATION   ─── FAIL ───► REJECTED (log reason; no entry)
  │ pass (completeness ≥ threshold; stop_loss > 0; targets non-empty)
  ▼ [S1.2] Compute stop price
STOP_CALCULATED        ─── FAIL ───► REJECTED (ATR warmup; structure level undefined)
  │
  ▼ [S1.3] Compute size from stop
SIZE_CALCULATED        ─── FAIL ───► REJECTED (size = 0; liq guard not satisfied)
  │
  ▼ [S1.4] Compute target(s)
TARGET_CALCULATED      ─── FAIL ───► REJECTED (net expectancy after costs ≤ 0)
  │
  ▼ [S1.5] Submit entry order
ENTRY_SUBMITTED        ─── FAIL ───► ABORTED
  │
  ▼ [S1.6] Entry confirmed fill
ENTRY_FILLED           ─── TIMEOUT ─► CANCEL + ABORTED
  │
  ▼ [S1.7] Place protective stop order
STOP_ORDER_PLACED      ─── FAIL ───► FLATTEN (market reduce_only; see §9)
  │
  ▼ [S1.8] Confirm stop is live on exchange
STOP_VERIFIED          ─── TIMEOUT ─► FLATTEN (market reduce_only; see §9)
  │
  ▼ [S1.9] Place target order(s)
TARGET_VERIFIED        ─── FAIL ───► CONTINUE (target failure is NOT fatal; stop remains)
  │
  ▼ [S1.10] Position is live and protected
ACTIVE
  │
  ├──► [S1.11] Trailing stop active
  │    TRAILING ─────────────────────────────────────────┐
  │                                                       │
  ├──► [S1.12] Partial exit at first target              │
  │    PARTIAL_EXIT (scale out if configured)             │
  │                                                       │
  ▼ [S1.13] Stop hit, target hit, or time stop           │
FULL_EXIT ◄────────────────────────────────────────────── ┘
  │
  ▼ [S1.14] Post-trade analysis
POST_TRADE  (record MAE, MFE, realized_R, exit_reason, time_in_trade → hl_fills)
```

**Failure-safe axiom:** any unrecoverable failure at or after `ENTRY_FILLED` transitions to `FLATTEN` (reduce-only market order) before the state machine reaches `POST_TRADE`. There is no "stuck in ACTIVE without a stop" terminal state. See §9 for the full failure catalog.

---

## S2. MAE/MFE & R-Multiple Framework

### S2.1 Definitions

Citing EXIT_ENGINE_REVIEW.md §2 and hl_exit_engine_feedback.md §5:

| Metric | Definition |
|--------|-----------|
| **R** | Initial risk: `|entry_price − stop_price|`. The unit of all outcome accounting. |
| **MAE** | Maximum Adverse Excursion: the worst unrealized loss experienced during the trade, expressed in R. `MAE_R = max_drawdown_from_entry / R`. |
| **MFE** | Maximum Favorable Excursion: the best unrealized gain during the trade, expressed in R. `MFE_R = max_peak_from_entry / R`. |
| **Realized R** | Actual P&L at exit divided by initial R. Positive = winner. |
| **Net Realized R** | Realized R minus all execution costs expressed in R units: `net_realized_R = (gross_pnl − fees − funding − slippage) / R`. |

### S2.2 Why measure before optimizing

A stop or target rule that looks profitable on paper often fails in deployment because:

- The stop is placed where most retail participants expect it (liquidity engineering).
- The ATR multiplier that worked in trending markets kills mean-reversion setups.
- Target exits capture only a fraction of MFE (premature profit-taking in trends).

Collecting `(MAE, MFE, realized_R, exit_reason, time_in_trade, regime_at_entry)` for every closed trade builds the empirical dataset that distinguishes these failure modes. **No exit parameter should be "tuned" without at least 100 trades of MAE/MFE data for that setup archetype.** Story 01 owns the collection infrastructure.

### S2.3 Storage contract

Post-trade fields appended to `hl_fills` (via `hl_fills_repo`; new columns added via `HL_FILLS_MIGRATIONS`):

| Column | Type | Description |
|--------|------|-------------|
| `stop_price` | REAL | Stop level at entry |
| `initial_r_usd` | REAL | `|entry_px − stop_price| * size` in USD |
| `mae_r` | REAL | Max adverse excursion in R |
| `mfe_r` | REAL | Max favorable excursion in R |
| `realized_r` | REAL | Gross P&L / initial_R_USD |
| `net_realized_r` | REAL | (P&L − fees − funding − slippage) / initial_R_USD |
| `exit_reason` | TEXT | `stop_hit` / `target_hit` / `trail_stop` / `time_stop` / `flatten` / `signal_exit` |
| `regime_at_entry` | TEXT | TRENDING / RANGE / VOLATILE |
| `time_in_trade_sec` | INTEGER | Seconds from fill to exit |
| `funding_accrued_usd` | REAL | Total funding paid/received during hold |
| `fees_usd` | REAL | Total exchange fees |
| `slippage_entry_bps` | REAL | Already in hl_fills |
| `slippage_exit_bps` | REAL | Slippage on exit order |

---

## S3. Stop Calculation

### S3.1 Stop types

Three stop types, selectable by config `stop_type`:

**A. ATR volatility stop** (primary — default for all regimes on first ship)

Citing Wilder (1978) *New Concepts in Technical Trading Systems* and Dennis/Eckhardt Turtle rules (Faith 2003 *Way of the Turtle*):

```
LONG  stop = entry_price − k_atr * ATR(n)
SHORT stop = entry_price + k_atr * ATR(n)
```

- `ATR(n)` is already computed by `StreamingATR` in `src/features/ta.py` (Wilder smoothing). Read from `hl:features:{symbol}:latest` field `atr_1m`. Do NOT recompute.
- `k_atr` default: 2.0 (Turtle "2N" rule [VERIFY Turtle exact parameter]). Configurable per regime (§3.2).
- `n` default: 14 (current `StreamingATR` period). [VERIFY if 20-period matches Turtle N=20; the existing implementation uses 14 — document the difference and make it config-driven]

**B. Structure stop** (high-conviction setups)

```
LONG  stop = recent_swing_low − structure_buffer * ATR(n)
SHORT stop = recent_swing_high + structure_buffer * ATR(n)
```

- `structure_buffer` default: 0.25 (a small ATR fraction to sit behind, not at, the swing). [VERIFY: institutional practice ranges 0.1–0.5x ATR below swing; start conservative]
- `recent_swing_low / high` must be provided by the strategy; undefined → fall back to ATR stop.

**C. Hybrid stop** (preferred for trend setups after MAE data exists)

The wider of the ATR stop and structure stop:

```
LONG  stop = min(entry − k_atr*ATR, swing_low − structure_buffer*ATR)
SHORT stop = max(entry + k_atr*ATR, swing_high + structure_buffer*ATR)
```

Citing LeBeau & Lucas (1992) *Technical Traders Guide to Computer Analysis of the Futures Market*: stops placed at structure with a volatility buffer outperform pure ATR stops in mean-reversion environments.

### S3.2 Regime-adaptive k mapping

The regime classification is already published to `hl:regime:current:{symbol}` by `RegimeClassifierAgent` (Story 231). The exit engine reads this key at signal time. The field `regime` carries one of `TRENDING`, `RANGE`, or `VOLATILE` (constants in `src/strategy/regime_classifier.py`).

| Regime | `k_atr` | Stop style | Trail / Fixed | Size bias | Rationale |
|--------|---------|-----------|----------------|-----------|-----------|
| TRENDING | 2.5 [VERIFY: Chandelier uses 3×ATR(22)] | ATR or hybrid | Trail (Chandelier) | Full risk_per_trade_pct | Wide stop; let winners run. |
| RANGE | 1.5 | ATR + structure buffer | Fixed target | Full risk_per_trade_pct | Tighter stop; mean-reversion edge decays quickly. |
| VOLATILE | 2.0 | ATR only | Fixed (conservative target) | 0.5 × risk_per_trade_pct | Wider spread + liquidation risk; halve size. |

Citing EXIT_ENGINE_REVIEW.md §3: "ATR-based stops mean very different things in trending vs range-bound vs high-volatility markets." The k values above are defaults; they MUST be revised once MAE/MFE data is available per setup archetype.

All k values are config-driven (§13). They are NOT hardcoded.

### S3.3 Chandelier exit (trailing stop for TRENDING regime)

Citing Elder (1993) *Trading for a Living*:

```
Chandelier_LONG  = HighestHigh(n_trail) − k_trail * ATR(n_atr)
Chandelier_SHORT = LowestLow(n_trail)   + k_trail * ATR(n_atr)
```

- `k_trail` default: 3.0, `n_trail` default: 22 [VERIFY: Elder's original used 22-period highest high and 3×ATR(22)]
- The Chandelier stop only moves in the direction of the trade (ratchets). It never widens.
- `HighestHigh` and `LowestLow` computed over the trade's active duration (in-memory; not a new indicator).

---

## S4. Position Sizing

### S4.1 Fixed-fractional sizing (primary, keystone principle)

Citing Van K. Tharp (1998) *Trade Your Way to Financial Freedom* and Dennis/Eckhardt Turtle rules:

> **The stop defines the trade and the size.**

```
stop_distance = |entry_price − stop_price|   # in USD per unit
size_units    = (equity_usd * risk_per_trade_pct) / stop_distance
size_usd      = size_units * entry_price
```

This replaces the proxy formula in `hl_sizing.compute_size()` which uses `k_atr * ATR` as a stand-in for the real stop distance. Story 03 updates `compute_size()` to accept the actual `stop_price` (already calculated at this point in the lifecycle, §1) so that sizing and risk accounting are consistent.

**Regime adjustment:** for VOLATILE regime, `effective_risk_pct = risk_per_trade_pct * 0.5` (§3.2 "Size bias"). This is applied before the cap check, not after.

### S4.2 `risk_per_trade_pct` vs `max_position_pct` reconciliation

These are orthogonal quantities — the expert reviews (EXIT_ENGINE_REVIEW.md §6, hl_exit_engine_feedback.md §6) are explicit on this point. They serve different functions:

| Parameter | What it controls | Default | Schema location |
|-----------|-----------------|---------|-----------------|
| `risk_per_trade_pct` | Fraction of equity LOST if the trade hits its stop. | 0.005 (0.5%) [VERIFY: hl_exit_feedback suggests 0.5–1.0% for crypto perps] | New — `config/defaults.yaml` + `RiskConfig` |
| `max_position_pct` | Hard notional cap: max position size as fraction of equity regardless of stop distance. SPEC-000 default: 0.003 (0.3%). | 0.003 | Existing `GlobalConfig.risk.max_position_pct` |

The sizing formula produces `size_units` from `risk_per_trade_pct`. The `max_position_pct` cap is then applied:

```python
raw_size     = (equity * risk_per_trade_pct) / stop_distance
cap_size     = equity * max_position_pct / entry_price
size_units   = min(raw_size, cap_size)
```

If `cap_size < raw_size` the trade is still legal but the effective risk per trade is less than `risk_per_trade_pct` (the stop is wider relative to the capped size). This must be logged as `effective_risk_pct` in the trade record so expectancy accounting reflects reality.

The current `HLRiskLimits.check_position_size()` enforces `max_position_pct` on the notional amount — this gate REMAINS and is NOT replaced. `risk_per_trade_pct` is an additional parameter that feeds sizing; `max_position_pct` remains as a hard ceiling enforced at the risk layer.

### S4.3 Fractional Kelly as an optional cap

Citing Kelly (1956) and Tharp (1998):

```
Kelly_f = (edge / odds) = (win_rate * avg_win_R − loss_rate * avg_loss_R) / avg_win_R
fractional_Kelly = Kelly_f * 0.25   # quarter-Kelly default
```

Fractional Kelly is applied as a **cap only**, not as the primary sizing mechanism:

```
size_units = min(fixed_fractional_size, fractional_Kelly_size)
```

Kelly sizing requires statistically significant win/loss data (minimum 100 trades per setup [VERIFY: standard convention]). Before that data exists, `fractional_Kelly_cap = ∞` (disabled). Story 03 provides the infrastructure; the learner enables Kelly when the data gate passes.

**"The learner" is now implemented** (`risk/hl_kelly_estimator.py` + `storage/journal_repo.get_recent_realized_r`, 2026-07-21) — a rolling window of the most-recent `kelly_min_trades` live, non-churn closed trades per `setup_id` feeds `estimate_kelly_stats()`, which `HLRiskAgent._sizing_config()` wires into the existing `kelly_win_rate` / `kelly_avg_win_r` / `kelly_avg_loss_r` cap inputs above. Ships **off by default** behind a new `kelly_estimation_enabled` toggle (independent of the static `fractional_kelly_enabled` fallback); flip it on only after an A/B against `scripts/run_backtest.py` confirms the Kelly-capped run does not reduce net-R relative to today's fixed-fractional sizing.

### S4.4 Volatility-targeted allocation — DEFERRED to v2

Extension point: future versions may normalize size to a target portfolio volatility (`position_size ∝ target_vol / asset_vol`). The sizing module SHOULD be written with a pluggable `size_adjustment_fn` hook (default: identity) so the extension does not require a rewrite. See hl_exit_engine_feedback.md §Dynamic Risk Allocation.

---

## S5. Target Calculation

### S5.1 Asymmetric minimum-R target

Citing Schwager (1989) *Market Wizards* interviews and Tharp (1998):

The correct question is not "is R:R ≥ 2:1?" but "is net expectancy positive after all costs?" (See §7.) However, a minimum R multiple prevents trades where costs consume the entire profit window:

```
min_target_distance = min_r * stop_distance   # where min_r is configurable; default 1.5
target_1            = entry ± min_target_distance
```

Default `min_r = 1.5` is a floor, not a goal. Some setups (e.g. high win-rate mean-reversion) are profitable at R < 1.5. The floor exists to ensure the net-cost test in §5.1 can be satisfied; it is NOT a claim that "2:1 is always good." Story 04 enforces the net-expectancy screen as the actual gate.

Targets for a LONG:

```
target_1 = entry + min_r * stop_distance         # partial scale or stop-to-breakeven trigger
target_2 = entry + trail_at_r * stop_distance    # Chandelier takes over (if TRENDING regime)
```

For RANGE regime, `target_2` is a fixed level at a structure resistance/support.

### S5.1 Net-of-costs expectancy screen

This is the authoritative acceptance gate — it REPLACES "Reward:Risk ≥ 2:1" (see §7):

```
hold_periods   = estimated_hold_sec / hl_funding_interval_sec   # [VERIFY: HL funding is hourly = 3600s]
funding_usd    = |size_usd| * |funding_rate| * hold_periods     # [VERIFY: HL funding_rate is 8h rate; per-hour = rate/8]
fees_usd       = size_usd * maker_taker_fee * 2                  # entry + exit
slippage_usd   = size_usd * expected_slippage_pct               # from hl:features spread_bps

gross_target_usd = target_distance * size_units
net_target_usd   = gross_target_usd − funding_usd − fees_usd − slippage_usd
net_target_r     = net_target_usd / initial_r_usd

# Gate: refuse trade if net target does not clear the minimum net R threshold
if net_target_r < min_net_r:     # default min_net_r = 0.5
    REJECTED
```

`funding_rate` is available in `hl:features:{symbol}:latest` (field `funding_rate`). The 8h → hourly conversion [VERIFY: confirm HL funding is paid hourly at 1/8 of the 8h rate] must be applied in the cost model.

### S5.2 Breakeven move (tunable)

Citing EXIT_ENGINE_REVIEW.md §2 and the reviewer concern: "Breakeven-at-1R is CONTESTED — can cut winners." This is therefore configurable, not hard-coded:

| Config key | Default | Behaviour |
|-----------|---------|-----------|
| `breakeven_at_r` | 1.0 | Move stop to breakeven when MFE reaches this R multiple. |
| `breakeven_enabled` | True | If False, stop never moves to breakeven automatically. |

When `breakeven_at_r` is reached, the stop is updated to `entry_price + small_buffer` (not exactly entry, to avoid rounding to a loss). The buffer defaults to `0.1 * ATR` and is not configurable separately in v1.

### S5.3 Time stop

Citing EXIT_ENGINE_REVIEW.md §1 generalized: "Time exits only" is a valid strategy for setups with decaying edge.

```
if time_in_trade_sec >= time_stop_sec:
    exit_reason = "time_stop"
    FLATTEN (market reduce_only)
```

Default `time_stop_sec = 3600` (1 hour). For RANGE setups the default is `1800` (30 min). Configurable per setup archetype via strategy metadata, or globally. A time stop is always active unless `time_stop_sec = 0` (disabled).

---

## S6. Perps-Specific Guards

### S6.1 Liquidation distance rule

On a leveraged perpetual, the stop must be well inside the liquidation distance:

```
# Approximate HL liquidation formula [VERIFY: exact formula from HL docs/API]
# For a cross-margin LONG at leverage L:
# liq_price_approx = entry * (1 − 1/L + maintenance_margin_rate)
# maintenance_margin_rate ≈ 0.5% for Tier-1 assets [VERIFY]

liq_distance  = |entry_price − liq_price|
stop_distance = |entry_price − stop_price|

# Guard: refuse the trade if stop is not far enough from liquidation
if liq_distance < liq_buffer_mult * stop_distance:
    # Either widen the stop (increases risk) or reduce size (reduces leverage)
    # Implementation choice: reduce size first; if still insufficient → REJECT
    REJECTED
```

Default `liq_buffer_mult = 2.5` (stop must be at most 40% of the way to liquidation). This ensures a stop-out at the planned price is achievable before the exchange's auto-liquidation fires. [VERIFY: HL maintenance margin rates by asset tier; these differ from the approximate above]

Citing hl_exit_engine_feedback.md §Execution reality: "Always prioritize protective stop placement; fallback to market reduce_only on failure."

### S6.2 Funding-aware hold threshold

Funding accrues continuously. For a position held into multiple funding periods, the funding cost can erode the net R substantially:

```
if estimated_funding_cost_usd / initial_r_usd > funding_r_threshold:
    # Flag the trade; either tighten target or reduce planned hold time
    # In v1: log warning; in v2: reduce time_stop_sec to exit before next funding event
    log.warning("funding cost exceeds %s%% of initial R", funding_r_threshold * 100)
```

Default `funding_r_threshold = 0.20` (flag if funding > 20% of initial R). [VERIFY: HL funding interval and rate conventions — the `funding_rate` in `hl:features:*:latest` is the 8h rate; confirm per-hour accrual]

---

## S7. Metrics & Expectancy — Replacing "Reward:Risk ≥ 2:1"

This section explicitly supersedes any prior reference to "minimum 2:1 Reward:Risk" as a design requirement.

Citing EXIT_ENGINE_REVIEW.md §10 directly:

> "The objective is not maximizing Reward:Risk. The objective is maximizing expectancy."

And hl_exit_engine_feedback.md §4:

> "Model expected net R including funding (hourly on HL), fees, and slippage."

### S7.1 Expectancy formula

```
E = win_rate * avg_win_net_R − loss_rate * avg_loss_net_R

where:
  win_rate      = wins / total_trades
  loss_rate     = 1 − win_rate
  avg_win_net_R = mean net_realized_R for winning trades (net of costs)
  avg_loss_net_R = |mean net_realized_R| for losing trades (net of costs)

System is viable iff E > 0
```

Different strategy archetypes produce valid positive-expectancy profiles with very different win rates and R ratios (table from EXIT_ENGINE_REVIEW.md §10):

| Archetype | Win Rate | Avg Win | Avg Loss | Expectancy |
|-----------|----------|---------|----------|------------|
| Trend following | 35% | 3R | 1R | +0.05R |
| Mean reversion | 70% | 0.7R | 1R | +0.19R |
| Market making | 85% | 0.2R | 1R | +0.02R |

All three can be viable. The exit engine MUST NOT filter trades by R:R ratio alone.

### S7.2 Measured metrics (per setup archetype, per regime)

Story 02 writes these to `hl_fills` (already partitioned by `setup_id`). The learner (future story) reads them for parameter tuning.

- `expectancy_r` — rolling 50-trade expectancy per setup
- `win_rate_50` — rolling 50-trade win rate
- `avg_mae_r` — mean MAE in R (indicates if stops are routinely too tight)
- `avg_mfe_r` — mean MFE in R (indicates if targets are routinely too conservative)
- `avg_net_r` — mean net realized R (headline performance metric)
- `payoff_ratio` — avg_win_net_R / avg_loss_net_R (secondary; not the primary gate)

---

## S8. Execution & Order Management

### S8.1 HL trigger/tpsl order types

`HLExchangeClient.place_order()` currently supports `Limit` and `Market` order types with `reduce_only` flag. It does NOT yet support trigger/tpsl orders. Story 06 adds:

```python
def place_trigger_order(
    self,
    symbol: str,
    side: Side,
    size: float,
    trigger_price: float,
    order_type: str = "StopMarket",   # StopMarket | StopLimit | TakeProfit
    reduce_only: bool = True,
    cloid: str | None = None,
) -> OrderAck:
    ...
```

HL supports `normalTpsl` and `positionTpsl` trigger types (cited in hl_exit_engine_feedback.md §3 [VERIFY: exact HL API field names for trigger orders; check current HL testnet docs]). For protective stops, `StopMarket` (reduce-only) is preferred — you want out, not a better price.

For paper mode: the existing `PaperSim` simulates fills at oracle/mid price. Stop and target trigger simulation is added in Story 06: on each bar close, check if the current bar's low/high crossed the stop/target price and simulate a fill at the trigger price (worst-case assumption) plus slippage.

### S8.2 OMS gate integration

The existing `OrderManagementSystem.submit()` gate chain (kill_switch → daily_loss → position_size → exposure → circuit_breaker → paper_sim) is extended in Story 06:

**New Gate 0 (before Gate 1):** `pre_trade_blocking` — calls `PreTradeContextValidator(blocking=True)`. If `stop_loss == 0.0` or `exit_rules.targets == []`, the gate REJECTS with reason `pre_trade_incomplete`. This is the mechanism that closes Snag #36.

After `ENTRY_FILLED`, the OMS (or a co-located `StopWatcher`) places and confirms the protective stop order within `stop_verify_timeout_sec`. Failure → `FLATTEN`.

### S8.3 Stop watcher agent (new concern)

The `HLExecutorAgent` grows a `StopWatcher` concern (similar to the existing `HeartbeatPublisher` and `SyncCycleLoop` concerns in `src/agents/concerns.py`):

```
StopWatcher:
  - On each 1s tick: check open positions against hl:executor:positions
  - For each open position: verify stop order is live (by cloid lookup or open-orders query)
  - If stop is missing and position has been open > stop_verify_timeout_sec: FLATTEN
  - If stop is hit: record fill, log exit_reason="stop_hit", write MAE/MFE
  - If target is hit: record fill, log exit_reason="target_hit", write MAE/MFE
  - If time_stop_sec elapsed: FLATTEN, log exit_reason="time_stop"
  - Trail stop update (TRENDING regime): recompute Chandelier; if new stop > current stop → update order
```

The `StopWatcher` runs in the same daemon thread as `HLExecutorAgent`, on a 1s cadence, separate from the signal-consumption loop. It does not interact with `hl:risk_approved` — it manages existing positions only.

---

## S9. Failure-Safe Rules

Citing EXIT_ENGINE_REVIEW.md §5 directly: "These are not edge cases. They are inevitable."

### S9.1 Failure catalog and responses

| Scenario | Detection | Response |
|----------|-----------|----------|
| Stop order rejected by exchange | `OrderAck.status == "rejected"` after `place_trigger_order()` | FLATTEN immediately (market reduce_only) |
| Stop order cancelled (external) | StopWatcher open-order query returns no matching cloid | FLATTEN if position still open |
| Exchange API 5xx | `RetryableError` from `HLExchangeClient` | Retry ×3 with 1s backoff; if all fail → FLATTEN |
| WebSocket disconnect | `is_data_fresh()` fails; `system:data_stale = "1"` | HL kill switch activates (existing); StopWatcher halts new entries |
| Position exists without stop (restart recovery) | StopWatcher detects position in `hl:executor:positions` with no active stop cloid | Re-place stop immediately; if cannot place within `stop_verify_timeout_sec` → FLATTEN |
| `hl:executor:positions` and exchange positions diverge | Periodic reconciliation query | Log discrepancy; conservative action: treat exchange position as authoritative; flatten surplus |
| `pre_trade_context.stop_loss == 0` at Gate 0 | `PreTradeContextValidator(blocking=True)` | REJECTED with reason `pre_trade_incomplete` — Snag #36 closure |
| Funding anomaly (funding > 5× expected) | `funding_r_threshold` check | Log; optionally exit early (v2) |

### S9.2 Lifting PreTradeContextValidator to blocking (Snag #36 closure)

Current state (Snag #36): `HLRiskAgent` constructs `PreTradeContextValidator(blocking=False)`. The validator passes signals with `stop_loss=0` with a LOG-ONLY warning.

This spec prescribes:

1. **Story 03** populates `PreTradeContext.stop_loss` and `ExitPlaybook.targets` with real values.
2. **Story 06** changes `HLRiskAgent` constructor to `PreTradeContextValidator(blocking=True, min_completeness_fields=7)`.
3. The Phase-2 acceptance gate in `make test-hl` asserts that any signal with `stop_loss=0` is rejected at the risk layer (not passed to the executor).

Until Story 03 is complete and merged, the validator STAYS at `blocking=False` to avoid immediately blocking all trades. The two stories must deploy atomically (same PR or back-to-back).

### S9.3 Circuit breaker interaction

The existing `HLCircuitBreaker` counts consecutive rejects. Stop-failure flattens are NOT counted as rejects (they are protective exits, not order failures). The `record_reject()` call MUST NOT be made on a deliberate flatten. A new `record_flatten()` counter is added for monitoring visibility.

---

## S10. Portfolio Heat & Correlation Risk

Citing EXIT_ENGINE_REVIEW.md §4 and hl_exit_engine_feedback.md §1 (portfolio-level risk aggregation):

Crypto assets — BTC, ETH, SOL, ENA — are highly correlated. Nominal R-per-trade underestimates true portfolio drawdown risk during correlated sell-offs.

### S10.1 Portfolio heat

```
portfolio_heat_R = Σ over all open positions of:
    (|entry_price − stop_price| * size_units) / per_trade_initial_r_usd
  = count of R units currently at risk across all open positions
```

Gate: refuse a new entry if `portfolio_heat_R + 1 > max_portfolio_heat_R`.

Default `max_portfolio_heat_R = 4.0` (at risk of 4R simultaneously across all positions). [VERIFY against your expected simultaneous open positions and risk-of-ruin analysis in §11]

### S10.2 Sector heat

For crypto, "sector" approximates correlation group:

- Large-cap: BTC, ETH
- Mid/Alt: SOL, ENA, ARB, OP, and similar

Default `max_sector_heat_R = 2.0` (no more than 2R simultaneously in a single sector). [VERIFY: sector assignments need explicit mapping in config]

### S10.3 Implementation

`HLRiskLimits` grows `check_portfolio_heat(open_positions_r: list[float], new_trade_r: float) -> RiskDecision` and `check_sector_heat(sector_positions_r: list[float], new_trade_r: float) -> RiskDecision`. These become Gate 4b and 4c in the OMS gate chain. The `open_positions_r` list is maintained by `HLExecutorAgent` alongside `hl:executor:positions`. Story 07 owns this.

---

## S11. Statistical Validation — Pre-Live Gate

This section is the criterion that must be satisfied before any live capital is deployed. Citing EXIT_ENGINE_REVIEW.md §7 (risk of ruin) and hl_exit_engine_feedback.md §5 (rigorous statistical validation).

### S11.1 Walk-forward backtest requirements

- **Instrument:** `ReplayRunner` in `src/backtest/replay.py` (existing; heap-merged JSONL.gz archive).
- **Minimum data:** 90 calendar days of HL tick data per symbol.
- **Costs:** every simulation run includes realistic fees (0.035% maker / 0.1% taker [VERIFY HL current fee schedule]), slippage modeled from the L2 snapshot depth at signal time, and funding accrued at per-hour rate.
- **Walk-forward structure:** 70% in-sample / 30% out-of-sample; minimum 3 folds.
- **Acceptance criterion:** positive net expectancy in ALL out-of-sample folds. A single OOS fold with E < 0 is a failing result — it does not justify averaging across folds.

### S11.2 Monte Carlo ruin analysis

Citing EXIT_ENGINE_REVIEW.md §7: "Professional risk management begins with survival."

Given the measured `(win_rate, avg_win_net_R, avg_loss_net_R)` from out-of-sample backtest:

```python
# Pseudocode; Story 08 implements
for trial in range(10_000):
    equity = starting_equity
    for trade in simulate_N_trades(1000):
        outcome = random_draw(win_rate)
        equity += outcome * risk_per_trade_pct * equity
    record(max_drawdown, final_equity, ruined=(equity < ruin_threshold))

# Acceptance criteria:
P(drawdown > 10%) < 0.05    # 5% chance of 10% drawdown
P(drawdown > 20%) < 0.01
P(ruin at 50% equity loss) < 0.001
```

Default `ruin_threshold = 0.50` (50% equity loss). If the Monte Carlo violates the above, `risk_per_trade_pct` must be reduced until it passes. The MC result is stored in `RunStore` (`src/storage/run_store.py`) for the pre-live audit trail.

### S11.3 Paper trading calibration gate

Existing requirement from SPEC-000 NFR-09: minimum 500 simulated trades before live. This spec tightens it:

- 500 paper trades must be completed with the **full exit engine active** (stops placed, targets set, MAE/MFE recorded).
- The MAE distribution must show that stops are not routinely hit on noise (avg MAE < 0.5R is a warning sign for stops too tight; avg MAE > 0.8R suggests stops too wide relative to actual drawdowns before exits).
- Walk-forward + Monte Carlo gate (§11.1–11.2) must pass with paper-trade-calibrated parameters.

---

## S12. Polymarket Adaptation — DEFERRED

**This section contains design notes only. Nothing in this section is in scope for the SPEC-009 implementation epic. It is kept so that HL design decisions remain compatible with future Polymarket unification.**

### S12.1 Why HL decisions must stay PM-compatible

The Unified Agents Roadmap (Snag #39, `Docs/Unified-Agents-Roadmap.md`) targets a single Risk/Executor pair serving both tracks. If the exit engine embeds HL-specific assumptions that cannot be expressed in a unified R-multiple framework, unification will require a rewrite. The notes below define the unified R abstraction.

### S12.2 Mapping binary-market exits to R

| Concept | Hyperliquid | Polymarket (design note) |
|---------|-------------|--------------------------|
| Stop | `entry − k*ATR` below entry | Probability threshold: if fair value belief falls below `entry_prob − k_vol_scaled_threshold`, exit. The "volatility-scaled invalidation" = σ in probability space. |
| Target | Fixed price or Chandelier | Hold to resolution OR exit at favorable probability move (e.g. `entry_prob + 2 * k_vol_scaled_threshold`). |
| R unit | `stop_distance_usd * size` | `(target_prob − entry_prob) * stake` in expected value units. |
| Time stop | `time_stop_sec` | Existing `time_in_trade_exit_sec` in `InvalidationRules` (SPEC-002/004). Maps cleanly. |

Unified R tracking: every closed trade, regardless of venue, appends `net_realized_r` to `hl_fills` or `trade:log:{id}` with a `venue` discriminator. The meta-learner can compute per-venue expectancy.

### S12.3 What must NOT be HL-specific in implementation

- The `PreTradeContext.stop_loss` field stores a price for HL and a probability threshold for PM. Implementers MUST NOT change its semantics to "always a price."
- The `ExitPlaybook.targets` list stores prices for HL. For PM it would store probabilities. The field type (`list[float]`) is already venue-agnostic.
- MAE/MFE in R units are fully portable — the definition of R changes per venue but the recording infrastructure in §2.3 is shared.

---

## S13. Config Surface

All new and changed configuration keys introduced by this epic. Every key MUST appear in `config/defaults.yaml`. Keys are read from the HL risk config dict (for HL-specific parameters) or `GlobalConfig.risk` (for shared risk parameters). Story assignments indicate which story introduces each key.

| Key | Scope | Default | Story | Notes |
|-----|-------|---------|-------|-------|
| `risk_per_trade_pct` | GlobalConfig.risk | 0.005 | 03 | Fraction of equity risked per trade. Orthogonal to max_position_pct. [VERIFY: 0.5% is conservative for crypto perps; may increase to 1.0% after MC validation] |
| `stop_type` | HL risk config | `"atr"` | 03 | `"atr"` / `"structure"` / `"hybrid"` |
| `k_atr_default` | HL risk config | 2.0 | 03 | ATR multiplier when no regime is available |
| `k_atr_trending` | HL risk config | 2.5 | 04 | ATR multiplier in TRENDING regime |
| `k_atr_range` | HL risk config | 1.5 | 04 | ATR multiplier in RANGE regime |
| `k_atr_volatile` | HL risk config | 2.0 | 04 | ATR multiplier in VOLATILE regime |
| `k_trail` | HL risk config | 3.0 | 05 | Chandelier ATR multiplier for trailing stop |
| `n_trail` | HL risk config | 22 | 05 | Chandelier lookback period [VERIFY vs Elder] |
| `structure_buffer` | HL risk config | 0.25 | 03 | ATR buffer behind swing for structure stop |
| `min_r` | HL risk config | 1.5 | 04 | Minimum target distance in R units |
| `min_net_r` | HL risk config | 0.5 | 04 | Minimum target after costs in R units |
| `breakeven_at_r` | HL risk config | 1.0 | 05 | Move stop to breakeven when MFE reaches this R |
| `breakeven_enabled` | HL risk config | True | 05 | Toggle breakeven move |
| `time_stop_sec` | HL risk config | 3600 | 04 | Max hold time before forced exit (0 = disabled) |
| `time_stop_sec_range` | HL risk config | 1800 | 04 | Override time stop for RANGE regime |
| `liq_buffer_mult` | HL risk config | 2.5 | 06 | Stop must be ≤ 1/liq_buffer_mult of liq distance |
| `funding_r_threshold` | HL risk config | 0.20 | 04 | Flag/gate if funding cost > this fraction of R |
| `stop_verify_timeout_sec` | HL risk config | 5 | 06 | Seconds after entry fill to confirm stop is live |
| `max_portfolio_heat_R` | GlobalConfig.risk | 4.0 | 07 | Max simultaneous open R across all positions |
| `max_sector_heat_R` | GlobalConfig.risk | 2.0 | 07 | Max simultaneous open R within a sector |
| `sector_assignments` | HL risk config | `{"BTC":"large_cap","ETH":"large_cap"}` | 07 | Symbol → sector mapping |
| `fractional_kelly_enabled` | HL risk config | False | 03 | Enable Kelly cap once win data is available |
| `fractional_kelly_fraction` | HL risk config | 0.25 | 03 | Quarter-Kelly by default |
| `kelly_min_trades` | HL risk config | 100 | 03 | Minimum trades before Kelly is applied |
| `pre_trade_blocking` | HL risk config | False → True | 06 | Lift to True at Phase-2 acceptance gate |
| `min_completeness_fields` | HL risk config | 5 → 7 | 06 | Lift to 7 at Phase-2 acceptance gate |

**Reconciliation with SPEC-000 caps:**

- SPEC-000 `max_position_pct` default is 0.003 (0.3%). This REMAINS as a hard notional ceiling. `risk_per_trade_pct` at 0.5% does not violate this because fixed-fractional sizing with a 2×ATR stop on BTC ($65k, ATR ~$600) yields `size = 0.005 * $10k / ($600 * 2) ≈ $10k / $1200 ≈ 0.042 BTC ≈ $2730`, which is 27% of capital — the `max_position_pct` cap fires first and reduces to $300 (0.3%). For smaller ATR / lower price assets the formula naturally produces smaller sizes. Verify this reconciliation holds under your actual capital and symbols.
- `daily_loss_cap_pct` (3%) and `drawdown_circuit_breaker` (5%) are unchanged from SPEC-000 and remain as the outer circuit breakers.

---

## S14. Open [VERIFY] Items & References

### S14.1 [VERIFY] items

These must be resolved before implementation begins (Story 01 research phase):

| # | Item | Where to verify | Risk if wrong |
|---|------|-----------------|---------------|
| V1 | Turtle N parameter: Turtle System used 20-period EMA of True Range, NOT Wilder ATR. Current `StreamingATR` uses Wilder (14-period). Confirm whether the 2N stop is calibrated for EMA-TR or Wilder ATR and adjust k accordingly. | Faith (2003) *Way of the Turtle* ch. 5 | Stop will be incorrectly scaled |
| V2 | Chandelier exit: Elder original is `n_trail=22`, `k_trail=3.0`. Confirm this is the correct parameterization and that it uses ATR (Wilder) not True Range EMA. | Elder (1993) §Chandelier Stop | Trailing stop too tight/loose |
| V3 | HL funding: confirm payment is hourly (at 1/8 of the 8h rate) and whether `funding_rate` in `hl:features:*:latest` is the 8h rate or the per-hour rate. Affects cost model in §5.1. | Hyperliquid docs / hl_exit_engine_feedback.md §HL Mechanics | Cost model underestimates/overestimates funding cost |
| V4 | HL liquidation formula: confirm maintenance margin rate by asset tier and whether `liq_price` is computed from mark price or oracle price. The approximate formula in §6.1 uses a simplified calculation. | Hyperliquid docs; hlvault.xyz liquidation calculator | `liq_buffer_mult` check will be wrong |
| V5 | HL trigger order API: confirm exact JSON field names for `normalTpsl` / `positionTpsl` / `StopMarket` trigger orders on testnet. The `place_trigger_order()` stub in §8.1 uses assumed field names. | Hyperliquid testnet API docs / SDK source | Trigger orders rejected by exchange |

### S14.2 References

**Books / papers:**

- Wilder, J.W. (1978). *New Concepts in Technical Trading Systems*. Trend Research. — ATR, Parabolic SAR.
- Faith, C. (2003). *Way of the Turtle*. McGraw-Hill. — Turtle System: N=20 ATR, 2N stop, unit sizing, portfolio heat.
- Tharp, V.K. (1998). *Trade Your Way to Financial Freedom*. McGraw-Hill. — Fixed-fractional sizing, R-multiples, expectancy.
- Schwager, J.D. (1989). *Market Wizards*. New York Institute of Finance. — Interview-sourced principles on stop discipline and letting winners run.
- Elder, A. (1993). *Trading for a Living*. Wiley. — Chandelier stop; triple-screen method.
- LeBeau, C. & Lucas, D. (1992). *Technical Traders Guide to Computer Analysis of the Futures Market*. Dow Jones-Irwin. — Hybrid structure + volatility stops.
- Kaufman, P.J. (2013). *Trading Systems and Methods* (5th ed.). Wiley. — Comprehensive stop and target taxonomy.
- Kelly, J.L. (1956). "A New Interpretation of Information Rate." *Bell System Technical Journal*. — Kelly criterion derivation.

**In-repo reviews:**

- `EXIT_ENGINE_REVIEW.md` — Quantitative trading & risk management expert review (2026-06-08). Sections cited: §1 (challenge core assumption), §2 (MAE/MFE — primary omission), §3 (regime awareness), §4 (portfolio heat), §5 (stop failure handling), §6 (slippage modeling), §7 (risk of ruin), §8 (dynamic allocation — DEFERRED), §9 (state machine), §10 (replace 2:1 rule with expectancy).
- `hl_exit_engine_feedback.md` — Medallion Fund quant veteran review (2026-06-08). Sections cited: §Portfolio-level risk aggregation, §Volatility forecasting & regime adaptation, §Execution reality & order management, §Funding/costs/net expectancy, §Statistical validation, §Risk parameter reconciliation, §Phase 1 Corrections (Turtle N=20 EMA; Chandelier 3×ATR(22) confirmed; HL funding hourly; liquidation uses mark price + maintenance margin [VERIFY]).

---

## S15. Story Map

The epic is implemented as 8 stories (briefs in `.claude/briefs/Hyperliquid/exit-engine/`). Each produces a PR; all target the `tests/unit/` parallel tree; validated by `make test-hl`. Dependencies form a DAG — see build waves below.

| Story | Title | Sections | Depends on | Produces (canonical module) |
|-------|-------|----------|------------|------------------------------|
| 01 | MAE/MFE + R-multiple instrumentation | §2, §7 | none | `src/exits/trade_journal.py` + `src/storage/journal_repo.py`; `hl_trade_journal` table; per-setup/per-regime expectancy endpoint |
| 02 | ATR + structure stop engine (regime-adaptive k) | §3, §3.1 | Story 231 (regime, shipped) | `src/exits/stop_engine.py` (`StopPlan`, `compute_stop_plan`); `build_context_from_signal(..., stop_plan=)` populates real `stop_loss` |
| 03 | risk_per_trade_pct + size-from-stop (+ Kelly cap) | §4, §4.1, §4.2 | Story 02 | `compute_size_from_stop()` in `src/risk/hl_sizing.py`; `risk_per_trade_pct` in `RiskConfig` |
| 04 | Targets: asymmetric/trailing, net-of-costs | §5, §5.1, §5.2, §7 | Story 02 | `src/exits/target_planner.py` (`TargetPlan`) + `src/exits/chandelier.py`; `build_context_from_signal(..., target_plan=)` populates `exit_rules` |
| 05 | Perps liquidation- & funding-aware guard | §6 | Story 02, 03 | `src/risk/hl_perps_guard.py`; `HLRiskLimits.check_perps_guards()` |
| 06 | Executor: trigger orders + lifecycle SM + failure-safe | §1, §8, §9 | Story 02, 04, 05 | `place_order(..., trigger_px, tpsl)` in HLExchangeClient; `src/execution/lifecycle.py`; `src/risk/hl_stop_hit_monitor.py`; trailing/breakeven loop; `PreTradeContextValidator(blocking=True)` → Snag #36 closed |
| 07 | Portfolio heat & correlation engine | §10 | Story 03 | `src/risk/portfolio_heat.py`; `HLRiskLimits.check_portfolio_heat()` / `check_sector_heat()` |
| 08 | Risk-of-ruin (Monte Carlo) + walk-forward gate | §11, §7 | Story 01, 02, 03, 04 | `src/validation/` harness; `scripts/validate_exit_engine.py`; pre-live gate report |

**Build waves (respect the DAG):**
- Wave 1 (parallel): **01**, **02**
- Wave 2: **03** (←02), **04** (←02)
- Wave 3: **05** (←02,03), **07** (←03)
- Wave 4: **06** (←02,04,05), **08** (←01,02,03,04)

No story may merge until its dependencies are merged and `make test-hl` is green.

**Implementation status (2026-06-09):** **All 8 stories (01–08) merged to master — the SPEC-009 epic is COMPLETE.** Waves 1–3 (01 trade journal, 02 stop engine; 03 `risk_per_trade_pct` + size-from-stop, 04 targets/Chandelier/net-of-costs; 05 perps liquidation/funding guard, 07 portfolio/sector heat) + Story 08 (offline Monte-Carlo risk-of-ruin + walk-forward pre-live gate) landed first. **Wave 4 Story 06** (executor trigger orders + 14-state lifecycle SM + failure-safe stop handling) then flipped the engine from **COMPUTE+CARRY → ENFORCED**: `PreTradeContextValidator(blocking=True)` is active for HL (`min_completeness_fields=5` — see closure note), the Wave-3 perps/heat guards are wired as live `HLRiskAgent` vetoes, and every fill places + verifies a protective stop and FLATTENS on failure (no naked position). The engine is now live-path-enforced in **paper mode**; Story 08's pre-live gate gates the eventual live cutover. **Snag #36 is CLOSED.**

**Snag #36 closure condition (MET, 2026-06-09):** Story 06 merged ✓ + `PreTradeContextValidator(blocking=True)` active for HL ✓ + rejected-at-gate test `tests/unit/test_hl_risk_agent.py::TestStory06GuardWiring::test_blocking_rejects_stop_loss_zero_signal` confirms a `stop_loss=0` signal is blocked ✓. (`min_completeness_fields=5`, not the nominal 7 of §13: the HL context builder fills at most 5 of 9 framework fields for a complete signal, so 7 would block every real signal — `5` discriminates complete from incomplete. See the DOC-004 2026-06-09 Story 06 dev-log entry.)

> **Note (orchestrator reconciliation, 2026-06-08):** Earlier drafts of this map listed a separate "Trailing Stop & Breakeven" story and `src/risk/hl_stop_calculator.py` / `hl_target_calculator.py` modules. The canonical decomposition above matches the 8 implementation briefs: trailing/breakeven *computation* lives in Story 04 (Chandelier) and *active management* in Story 06; pure exit calculators live under `src/exits/`, risk gates under `src/risk/`. See `.claude/briefs/Hyperliquid/exit-engine/README.md` for the locked conventions.
