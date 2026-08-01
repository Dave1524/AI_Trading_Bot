# PR Title
HL-PR-13: Paper Sim (Enhanced Paper Execution Simulator)

## Description
Implement `src/execution/paper_sim.py` — a realistic paper execution simulator that fills IOC orders against live L2 snapshots (not mid-price), supports partial fills when depth is insufficient, rejects on min-notional ($10) and oracle-distance violations (>200 bps), records per-fill slippage in basis points, and injects configurable artificial latency for realistic paper metrics. A `PreTradeValidator` catches all venue pre-conditions locally before simulating a fill. The error hierarchy (`HLError`, `RetryableError`, `RejectError`, `RiskStopError`) classifies outcomes for the OMS retry/halt logic.

## Acceptance Criteria
1. IOC fill sweeps L2 asks (longs) / bids (shorts) in price-priority order up to `order.size`; any remaining quantity is returned as unfilled (no retry).
2. Reject with `reason="min_notional"` if `order.size * mid_px < min_notional_usd` (default `10.0`).
3. Reject with `reason="oracle_distance"` if `|entry_px - oracle_px| / oracle_px * 10000 > oracle_distance_bps` (default `200`).
4. `slippage_bps = (avg_fill_px - mid_px) / mid_px * 10000 * side_sign` (positive = adverse slippage for both longs and shorts).
5. `latency_ms: float` config parameter injects `time.sleep(latency_ms / 1000)` before returning fill result.
6. `PaperFillResult(filled: bool, filled_size: float, avg_px: float | None, slippage_bps: float | None, reject_reason: str | None)`.
7. `tests/unit/test_hl_paper_sim.py` covers all rejection and fill scenarios.

## Files to Change / Create
**Create:**
- `src/execution/paper_sim.py` — `PaperSimConfig(min_notional_usd=10.0, oracle_distance_bps=200, latency_ms=0.0)`; `PaperSim(config: PaperSimConfig)`: `fill(order: Order, l2_snapshot: dict, oracle_px: float, mid_px: float) → PaperFillResult`; `PaperFillResult` dataclass
- `src/execution/validate.py` — `PreTradeValidator(meta: AssetConfig)`: `check_min_notional(size, price) → bool`, `check_oracle_distance(entry_px, oracle_px) → bool`, `check_tick_lot(size, price, meta) → bool`
- `src/execution/errors.py` — `HLError(Exception)`, `RetryableError(HLError)`, `RejectError(HLError, reason: str)`, `RiskStopError(HLError)`
- `tests/unit/test_hl_paper_sim.py` — L2 depth scenarios; rejection cases; slippage calculation

## Test Plan
- **Unit:** `tests/unit/test_hl_paper_sim.py`
  - Deep L2 (sufficient depth): assert `filled=True`, `filled_size == order.size`, `avg_px >= best_ask` for long
  - Shallow L2 (3 levels, 0.5 BTC total): order for 1.0 BTC; assert `filled_size == 0.5` (partial)
  - Zero L2 depth on ask side: assert `filled=False`, `reject_reason == None` (not a reject, just unfilled)
  - Notional $9.99 at $100k BTC → order size 0.0000999: assert `reject_reason == "min_notional"`
  - Oracle px $100k, entry px $102,001 (>200 bps): assert `reject_reason == "oracle_distance"`
  - Long fill: `avg_px > mid_px`; assert `slippage_bps > 0`
  - Short fill: `avg_fill_px < mid_px`; assert `slippage_bps > 0`

## Risk Notes (§6)
- Slippage circuit breaker (HL-PR-09) reads `PaperFillResult.slippage_bps`. Formula must be consistent: adverse = positive for both sides.
- `latency_ms` simulation is critical for latency metric (HL-PR-14) validation; without it, paper latency measures are unrealistic.
- `oracle_distance` check prevents fills at stale prices — mirrors Hyperliquid's own order reject behavior (PLAN §1.2).

## Links to Relevant PLAN Sections
- §1.2 Execution: "min notional (commonly $10) and oracle-distance constraints to avoid rejects"
- §2 Repo structure: `execution/paper_sim.py`
- §8.4 Tick/lot + formatting pitfalls
- §8.5 Error handling: "classify retryable vs deterministic rejects vs risk-stop"
- Immediate next step: paper_sim
