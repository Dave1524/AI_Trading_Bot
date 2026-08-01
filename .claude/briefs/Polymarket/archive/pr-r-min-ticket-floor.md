# Brief: PR-R — PAPER+DEV Min-Ticket Floor Sizing
**Spec:** N/A (forensic remediation)  **Date:** 2026-03-02

## Background

The Kelly criterion breakeven for Polymarket binary bets (payout = 0.9) requires
`probability > 1/1.9 ≈ 0.5263`. The TA module's probability output is bounded to
`[0.42, 0.58]` in RSI-only mode, meaning Kelly = 0 for any probability ≤ 0.5263 —
approximately 75% of signals. This causes the risk evaluator to set `max_size_pct = 0.0`,
which the executor silently skips (now at WARNING level after PR-N).

**We explicitly do NOT change Kelly semantics** — that would invert the risk model.
The correct long-term fix is better signal quality (calibration, playbook signals).

However, while the system is in paper mode during its 500-trade learning warmup period,
zero trades means zero learning. This PR adds a controlled floor: when BOTH of the
following are true:
1. `executor.paper_mode = true`
2. `PAPER_DEV_MIN_TICKET=1` env var is set (or `paper_dev_min_ticket_usd > 0` in config)

...the executor uses a minimum ticket size of `paper_dev_min_ticket_usd` (default 1.0)
even when Kelly says 0. Kelly's direction and sign are still respected — if Kelly is
negative (net-negative EV signal), the floor is NOT applied (no trade). The floor is
applied only when `kelly_fraction > 0` would be true EXCEPT for the `max_size_pct=0.0`
cap propagation from the risk evaluator.

Wait — that creates a problem: the executor only sees `max_size_pct` from risk, not raw
Kelly. The floor must be applied at the EXECUTOR level, NOT at the risk level. The
executor checks: if `paper_mode AND floor_enabled AND max_size_pct == 0.0 AND
risk_state.status == "approved"`, then use `floor_size = paper_dev_min_ticket_usd /
paper_capital_usd` as the effective max_size_pct. This preserves risk semantics: a VETO
still blocks everything.

This floor is PAPER+DEV ONLY. It MUST NOT run in live mode. It MUST be explicitly
opted in via env var or config flag.

---

## Acceptance criteria

AC-R-01: When `executor.paper_mode = true` AND `executor.paper_dev_min_ticket_usd > 0`
  (config, default 0.0 = disabled) AND `risk_state.status == "approved"` AND
  `risk_state.max_size_pct == 0.0`, the executor uses:
  ```python
  effective_size = config.executor.paper_dev_min_ticket_usd
  ```
  instead of skipping. A `logger.info` line is emitted:
  `event=min_ticket_floor_applied market_id=X floor_usd=Y.YY`.

AC-R-02: When `risk_state.status == "veto"`, the floor is NEVER applied — the executor
  still returns early. The floor ONLY activates when the risk agent explicitly approved
  but with zero size.

AC-R-03: When `executor.paper_mode = false` (live mode), the floor is NEVER applied
  regardless of config value. The code path must include an explicit `if not paper_mode`
  guard that skips floor logic entirely.

AC-R-04: The default value of `paper_dev_min_ticket_usd` is `0.0` (disabled). No change
  in behavior unless the field is explicitly set > 0.

AC-R-05: `config/defaults.yaml` leaves `paper_dev_min_ticket_usd` absent (or 0.0) so that
  no existing behavior changes on upgrade.

AC-R-06: The confidence threshold and EV consumption rule checks are applied AFTER the
  floor size is set. The floor only affects `size`; it does not bypass signal quality
  gates. A trade with `ev_after_costs_bps <= min_edge_buffer_bps` is still rejected even
  with the floor enabled.

AC-R-07: `make test` passes. Tests must verify:
  - Floor applied when all conditions met (approved, size=0, paper mode, floor>0)
  - Floor NOT applied when risk is veto
  - Floor NOT applied when paper_mode=false
  - Floor NOT applied when paper_dev_min_ticket_usd=0 (default)
  - EV consumption rule still rejects when ev_after_costs_bps is too low

---

## Files to modify

- `src/config/schema.py`
  - Add `paper_dev_min_ticket_usd: float = 0.0` to `ExecutorConfig`

- `config/defaults.yaml`
  - Add `paper_dev_min_ticket_usd: 0.0` under `executor:` section
  - Add comment: `# DEV ONLY: min ticket floor for paper warmup; 0 = disabled`

- `src/agents/executor_agent.py`
  - In `_process_market()`, after the `if size <= 0:` guard (~line 319-323):
    add the floor logic described in AC-R-01 through AC-R-03

## Files to create

- `tests/unit/test_min_ticket_floor.py`

---

## New interfaces

### src/config/schema.py — ExecutorConfig addition
```python
paper_dev_min_ticket_usd: float = 0.0
# When > 0 and paper_mode=True: use as minimum trade size (in USD) when
# risk approves but Kelly gives zero size. Never applies in live mode.
```

### src/agents/executor_agent.py — floor logic (inline, no new function)
Insert AFTER the current `if size <= 0: logger.warning(...); return` block in
`_process_market()`:

```python
# Paper+dev min-ticket floor: apply ONLY when all conditions met
if (
    size <= 0
    and self.config.executor.paper_mode
    and not self.config.executor.paper_mode is False  # explicit live-mode guard
    and risk_state.status == "approved"
    and getattr(self.config.executor, "paper_dev_min_ticket_usd", 0.0) > 0
):
    floor_usd = self.config.executor.paper_dev_min_ticket_usd
    size = floor_usd
    logger.info(
        "event=min_ticket_floor_applied market_id=%s floor_usd=%.2f run_trace_id=%s",
        market_id, floor_usd, os.environ.get("RUN_TRACE_ID", "?"),
    )
else:
    # Original guard — only fires when floor is disabled or conditions not met
    if size <= 0:
        self._skipped_size_zero += 1
        logger.warning(
            "event=size_zero_skip market_id=%s max_size_pct=%.6f run_trace_id=%s",
            market_id, risk_state.max_size_pct, os.environ.get("RUN_TRACE_ID", "?"),
        )
        self._write_settlement_latency(settlement_start_ms)
        return
```

Note: the restructuring of the size guard replaces the existing simple guard. Tests must
cover all branches.

---

## Test plan

### tests/unit/test_min_ticket_floor.py
Use fakeredis + minimal `GlobalConfig` (paper_mode=True, paper_dev_min_ticket_usd=1.0).

```
test_floor_applied_when_approved_size_zero
  - config: paper_mode=True, paper_dev_min_ticket_usd=1.0
  - risk:portfolio → approved, max_size_pct=0.0
  - valid signal:ta (confidence=0.65, ev_after_costs_bps=50.0)
  - call run_cycle()
  - assert "event=min_ticket_floor_applied" in caplog
  - assert paper:position:mkt1 key exists in redis (trade was opened with $1)

test_floor_not_applied_on_veto
  - config: paper_mode=True, paper_dev_min_ticket_usd=1.0
  - risk:portfolio → veto, reason=daily_cap, max_size_pct=0.0
  - call run_cycle()
  - assert no "event=min_ticket_floor_applied" in caplog
  - assert no paper:position:* keys

test_floor_not_applied_in_live_mode
  - config: paper_mode=False, paper_dev_min_ticket_usd=1.0
  - (executor would raise ValueError for missing clob_adapter — use MockClobAdapter)
  - risk:portfolio → approved, max_size_pct=0.0
  - call run_cycle()
  - assert no "event=min_ticket_floor_applied" in caplog

test_floor_not_applied_when_disabled
  - config: paper_mode=True, paper_dev_min_ticket_usd=0.0 (default)
  - risk:portfolio → approved, max_size_pct=0.0
  - call run_cycle()
  - assert "event=size_zero_skip" in caplog at WARNING
  - assert no paper:position:* keys

test_ev_rule_still_rejects_even_with_floor
  - config: paper_mode=True, paper_dev_min_ticket_usd=1.0
  - risk:portfolio → approved, max_size_pct=0.003
  - signal:ta with ev_after_costs_bps=2.0 (below min_edge_buffer_bps=5)
  - call run_cycle()
  - assert "event=signal_rejected" with reason=ev_below_buffer in caplog
  - assert no paper:position:* keys

test_floor_size_is_exact_usd_amount
  - config: paper_mode=True, paper_dev_min_ticket_usd=2.5, paper_capital_usd=1000
  - after floor is applied, position.size == 2.5 (not 2.5/1000)
  - verify via paper:position hash size field
```

---

## Do not touch

- `src/risk/evaluator.py` — Kelly logic unchanged; risk always returns max_size_pct as-is
- `src/risk/position_sizing.py` — unchanged; floor is post-risk in executor only
- `src/executor/fusion.py` — confidence threshold unchanged
- `src/executor/consumption_rule.py` — EV buffer unchanged
- `src/contracts/` — unchanged
- Any agent other than executor_agent.py
- `docker-compose.yml` — covered by PR-Q
- Frontend — no changes in this PR

---

## Implementation order

1. `src/config/schema.py` — add field to ExecutorConfig
2. `config/defaults.yaml` — add `paper_dev_min_ticket_usd: 0.0`
3. `tests/unit/test_min_ticket_floor.py` (TDD — write all 6 tests, confirm they fail)
4. `src/agents/executor_agent.py` — restructure size guard with floor logic
5. `make test-unit` — fast feedback
6. `make test` — full suite

---

## Verification commands (post-implementation)

```bash
# Confirm default = disabled (no behavioral change)
grep paper_dev_min_ticket_usd config/defaults.yaml
# → paper_dev_min_ticket_usd: 0.0

# Enable floor and verify trades fire
PYTHONPATH=src python - <<'EOF'
from config.loader import load_config
from config.schema import GlobalConfig
import os
os.environ["EXECUTOR__PAPER_DEV_MIN_TICKET_USD"] = "1.0"
cfg = load_config()
print("floor:", cfg.executor.paper_dev_min_ticket_usd)  # → 1.0
EOF

# Run with floor enabled + reduced cycle
PAPER_DEV_MIN_TICKET_USD=1.0 CYCLE_INTERVAL_SEC=30 AGENT=executor \
  PYTHONPATH=src python scripts/run_agent.py 2>&1 | grep -E "floor|size_zero|cycle_complete"
# Expected within 60 seconds (if any market data available):
# event=min_ticket_floor_applied market_id=... floor_usd=1.00
# event=executor_cycle_complete ... orders_opened=1 ...

# Confirm disabled by default
unset PAPER_DEV_MIN_TICKET_USD
AGENT=executor PYTHONPATH=src python scripts/run_agent.py 2>&1 | grep size_zero
# Expected (when Kelly=0): event=size_zero_skip (not floor_applied)
```

---

## Config override note

To enable via environment without changing defaults.yaml, the `load_config()` function
should support `EXECUTOR__PAPER_DEV_MIN_TICKET_USD=1.0` env var override if the existing
config loader supports nested env overrides. If not, read directly in executor with:
```python
floor_usd = float(os.environ.get("PAPER_DEV_MIN_TICKET_USD", "0")) or \
            getattr(self.config.executor, "paper_dev_min_ticket_usd", 0.0)
```
Check `src/config/loader.py` during implementation to determine which pattern the existing
loader supports. Do not add new loader features if not needed.
