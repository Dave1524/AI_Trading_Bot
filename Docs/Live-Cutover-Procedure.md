# Live-Cutover Procedure + Drift/Regime Gating (Story 244)

Two safety layers ship here:

1. a **drift/regime gate** on learner adaptation, and
2. a **documented, reversible, preflight-locked** paper->live cutover procedure.

> **Live capital is OFF.** `executor.paper_mode` stays `true`. No story before this
> one enables live order placement, and this story does **not** flip it either —
> it adds the gate, the preflight checklist, and the procedure. Enabling live is a
> deliberate operator action, permitted only after the preflight clears.

Learning may decide signal weighting only. It must **never** decide whether risk
caps apply. The daily-loss cap, drawdown circuit breaker, liquidity/slippage
guards, `system:data_stale`, `hl:kill_switch`, and `hl:circuit_breaker:state` are
deterministic and are never learnable and never gated by the learning loop.

---

## 1. Drift/regime gate on learner adaptation

Evaluated before any weight mutation (after the deterministic circuit-breaker
check). It can pause learning (keep weights) or revert (restore the previous set
through the Story 242 path). It is **fail-safe**: a regime payload that is present
but malformed always pauses.

### Configuration (`learning.*`)

| key | default | meaning |
|---|---|---|
| `gate_enabled` | `true` | machinery on; malformed regime payload always pauses. |
| `gate_action` | `pause` | `pause` (keep weights) or `revert` (restore prior weights via the Story 242 path). |
| `gate_min_regime_confidence` | `0.0` | pause when regime confidence below this (`0` = off). |
| `gate_drift_atr_pct_threshold` | `0.0` | pause/revert on within-regime `atr_pct` drift above this (`0` = off). |
| `gate_pause_on_regime_change` | `false` | pause when the active regime differs from the last-update regime. |

Defaults are permissive (thresholds off, regime-change pause off) so normal paper
operation is unchanged. Operators tighten them for live readiness. An absent
`system:regime:current` key (classifier off / legacy) is **not** a malformed miss —
the learner proceeds on the aggregate path. Only a present-but-garbage payload
fails safe.

### Visibility

- Redis: `learner:gate:state` — JSON `{status, reason, regime, drift_score, ts,
  action, ref_regime, ref_atr_pct}`. `status` ∈ `ok | pause | revert`.
- Dashboard: `GET /api/learner/gate`.

Sources read for gating: Polymarket `system:regime:current`; for HL safety
context the existing `hl:regime:current:{symbol}` path via `regime_current(symbol)`.

---

## 2. Live-cutover preflight (read-only)

`scripts/live_cutover_preflight.py` (and `GET /api/learner/cutover/preflight`)
report whether the documented checklist is satisfied. **They never flip
`paper_mode` and never place an order.** Exit code `0` = cleared, `1` = blocked.

```bash
PYTHONPATH=src python scripts/live_cutover_preflight.py
PYTHONPATH=src python scripts/live_cutover_preflight.py --json
```

### Required checks (all must pass to clear)

| check | blocks when |
|---|---|
| `challenger_promotion_evidence` | no Story 243 promotion recorded (challenger never proved out-of-sample improvement). |
| `data_not_stale` | `system:data_stale=1`. |
| `hl_kill_switch_clear` | `hl:kill_switch=1`. |
| `hl_circuit_breaker_clear` | `hl:circuit_breaker:state.tripped_at` set. |
| `no_stale_paper_approval` | `risk:portfolio.status=approved` lingers, or any open `paper:position:*` would carry into live. |
| `min_size_configured` | `risk.max_position_pct` not a positive minimum-size cap. |

`paper_mode_currently_on` is **informational** (never a blocker): the preflight is
meant to run while still in paper.

The dangerous failure is carrying a paper-mode approval into live. The
`no_stale_paper_approval` check forces a clean slate so the **first live risk
cycle re-evaluates risk fresh** rather than reusing a stale approval.

---

## 3. Paper -> live cutover (only when preflight is CLEARED)

Preconditions (all of):
- Story 241 cloud host healthy; heartbeats fresh; Redis reachable; SQLite writable.
- Story 242 provenance present and rollback verified.
- Story 243 promotion evidence exists.
- `live_cutover_preflight.py` exits `0` (no blockers).

Steps:
1. Run the preflight; confirm **CLEARED**.
2. Set the live config through the documented config/env path (do **not** mutate
   at runtime ad hoc). Start live at **minimum size** (`risk.max_position_pct`).
3. Restart only the required service(s) so they reload config with a clean state —
   this guarantees no stale paper `risk:portfolio` approval or open
   `paper:position:*` carries over.
4. Confirm the first live risk cycle **re-evaluates** existing trade history and
   passes the current deterministic risk checks before any order.
5. Watch heartbeats, `learner:gate:state`, and the executor decision stream.

## 4. Live -> paper kill path (reversible)

1. Set `hl:kill_switch=1` (and stop the trading service) to halt new orders
   immediately.
2. Revert config to `executor.paper_mode=true`.
3. Confirm no new live orders are placed (executor decision stream / fills).
4. Preserve logs and SQLite for post-mortem; clear the kill switch only after the
   config is back to paper.

`scripts/reset_hl_trading_halt.py` clears `hl:kill_switch` + circuit-breaker state
for the next clean start (also run by `start.sh --stop`).

---

## Guardrails (do not violate)

- No live cutover until Story 243 promotion evidence exists and the preflight
  clears. `executor.paper_mode` stays `true` until then.
- Never relax risk caps, the daily-loss cap, the drawdown breaker, the kill
  switch, or the stale-data halt for a cutover.
- A regime-classifier miss or malformed payload fails safe (pause / keep weights);
  it never promotes.
