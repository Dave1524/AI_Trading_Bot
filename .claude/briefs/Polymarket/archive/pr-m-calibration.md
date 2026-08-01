# Brief: PR M — Calibration: Live TA Probability + Per-Setup Learner Weights
**Spec:** N/A (dev-plan)  **Date:** 2026-03-02

## Acceptance criteria
(verbatim from plan)

AC-M-01: When a calibration bucket has ≥ 10 samples, TA probability for that bucket is blended
  (70% raw + 30% calibrated win rate); raw probability used when < 10 samples or flag disabled.
AC-M-02: ta:calibration:{market_id} is incremented after each settled trade with the correct
  bucket index.
AC-M-03: Per-setup learner weight keys are written to Redis after each weight update when
  per_setup_weights_enabled is true and sufficient setup-specific trades exist.
AC-M-04: Executor uses per-setup weights when available; falls back to global weights silently.
AC-M-05: narrative_min_trades_for_activation is read from config (default 10, down from 20).
AC-M-06: Narrative activation threshold halves after the narrative weight has been > 0 at least
  once in the weight history.
AC-M-07: validate_slippage_assumptions() emits a log.warning when realised slippage deviates
  from assumed by more than cost_model_slippage_tolerance_pct.
AC-M-08: All changes are paper-mode safe; no live order logic is touched.
AC-M-09: make test green.

---

## Files to modify

- `src/redis_layer/keys.py` — add `ta_calibration(market_id)` and `learner_weights_per_setup(setup_id)` key functions; add both to KEY_REGISTRY
- `src/config/schema.py` — add fields to TAAgentConfig, NarrativeAgentConfig, LearningConfig (see New Interfaces below)
- `config/defaults.yaml` — matching new defaults for all config additions
- `src/executor/paper_position_tracker.py` — add `calibration_bucket: Optional[int] = None` to PaperPosition dataclass with backward-compat to_redis_hash / from_redis_hash
- `src/agents/ta_agent.py` — add `_apply_calibration()` method; call it at start of `_run_cycle_for_market()`; merge `calibration_bucket`/`sample_count` into signal hash before writing
- `src/agents/executor_agent.py` — (a) capture `calibration_bucket` from ta_signal raw hash at position open; (b) update ta:calibration bucket at settlement; (c) per-setup weight override inside `_process_market()` after reading ta_signal
- `src/agents/narrative_agent.py` — add `_is_narrative_activated()` method; call at top of `run_cycle()` before LLM work; import `learner_weights_history` and `learner_health` from redis_layer.keys
- `src/learner/weight_updater.py` — add `compute_per_setup_weight_updates()` function
- `src/learner/__init__.py` — export `compute_per_setup_weight_updates`
- `src/agents/learner_agent.py` — after global weight update: call per-setup weight updates; call slippage validation once per interval

## Files to create

- `src/edge_model/slippage_validation.py` — `CalibrationReport` dataclass + `validate_slippage_assumptions()` function
- `tests/unit/test_ta_calibration.py` — AC-M-01 calibration blend, disabled/insufficient samples
- `tests/unit/test_per_setup_weights.py` — AC-M-03 per-setup write, AC-M-04 executor fallback
- `tests/unit/test_narrative_threshold.py` — AC-M-05 threshold from config, AC-M-06 halving
- `tests/unit/test_cost_model_validation.py` — AC-M-07 warning when deviation > tolerance
- `tests/integration/test_calibration_cycle.py` — full cycle: TA writes bucket, settlement increments, learner writes per-setup

---

## New interfaces

### redis_layer/keys.py
```python
def ta_calibration(market_id: str) -> str:
    """Hash: bucket_N_wins, bucket_N_total for N in 0..(buckets-1)."""
    return f"ta:calibration:{market_id}"

def learner_weights_per_setup(setup_id: str) -> str:
    """Hash: per-setup learner weight vector."""
    return f"learner:weights:per_setup:{setup_id}"
```
KEY_REGISTRY additions:
```python
"ta:calibration:{market_id}": "hash",
"learner:weights:per_setup:{setup_id}": "hash",
```

### config/schema.py additions

TAAgentConfig (3 new fields):
```python
ta_calibration_enabled: bool = True
ta_calibration_window: int = 200   # trades to keep in bucket stats
ta_calibration_buckets: int = 10
```

NarrativeAgentConfig (1 new field):
```python
narrative_min_trades_for_activation: int = 10  # was hardcoded 20
```

LearningConfig (3 new fields):
```python
per_setup_weights_enabled: bool = True
cost_model_slippage_validation_enabled: bool = True
cost_model_slippage_tolerance_pct: float = 20.0
```

### executor/paper_position_tracker.py — PaperPosition additions
```python
# New optional field (after learner_weights_snapshot):
calibration_bucket: Optional[int] = None

# to_redis_hash() — add at end:
if self.calibration_bucket is not None:
    h["calibration_bucket"] = str(self.calibration_bucket)

# from_redis_hash() — add in backward-compat block:
if "calibration_bucket" in data:
    kwargs["calibration_bucket"] = int(data["calibration_bucket"])
```

### edge_model/slippage_validation.py
```python
@dataclass
class CalibrationReport:
    assumed_slippage_bps: float
    realized_slippage_mean_bps: float
    deviation_pct: float
    sample_count: int
    warning_flag: bool
    paper_mode: bool = True

validate_slippage_assumptions(trade_logs: list[TradeLog], config: Any) → CalibrationReport
```

### learner/weight_updater.py
```python
compute_per_setup_weight_updates(
    current: LearnerWeights,
    logs: list[TradeLog],
    config: Any,
) → dict[str, LearnerWeights]
# Returns setup_id → updated LearnerWeights for setups with ≥ interval/5 samples
```

---

## Implementation details

### 1. redis_layer/keys.py

Add after `paper_position`:
```python
def ta_calibration(market_id: str) -> str:
    return f"ta:calibration:{market_id}"

def learner_weights_per_setup(setup_id: str) -> str:
    return f"learner:weights:per_setup:{setup_id}"
```
Add to KEY_REGISTRY at end: `"ta:calibration:{market_id}": "hash"` and `"learner:weights:per_setup:{setup_id}": "hash"`.

---

### 2. config/schema.py

In `TAAgentConfig` (after `htf_bias_max_delta`):
```python
ta_calibration_enabled: bool = True
ta_calibration_window: int = 200
ta_calibration_buckets: int = 10
```

In `NarrativeAgentConfig` (after `enabled`):
```python
narrative_min_trades_for_activation: int = 10
```

In `LearningConfig` (after `hold_out_fraction`):
```python
per_setup_weights_enabled: bool = True
cost_model_slippage_validation_enabled: bool = True
cost_model_slippage_tolerance_pct: float = 20.0
```

---

### 3. config/defaults.yaml

In `ta_agent:` section (after `htf_bias_max_delta`):
```yaml
  ta_calibration_enabled: true
  ta_calibration_window: 200
  ta_calibration_buckets: 10
```

In `narrative_agent:` section (after `enabled`):
```yaml
  narrative_min_trades_for_activation: 10
```

In `learning:` section (after `hold_out_fraction`):
```yaml
  per_setup_weights_enabled: true
  cost_model_slippage_validation_enabled: true
  cost_model_slippage_tolerance_pct: 20.0
```

---

### 4. executor/paper_position_tracker.py — extend PaperPosition

Add field at end of class (after `learner_weights_snapshot`):
```python
calibration_bucket: Optional[int] = None
```

In `to_redis_hash()`, add at end of method body (after the `learner_weights_snapshot` block):
```python
if self.calibration_bucket is not None:
    h["calibration_bucket"] = str(self.calibration_bucket)
```

In `from_redis_hash()`, add at end of backward-compat block:
```python
if "calibration_bucket" in data:
    kwargs["calibration_bucket"] = int(data["calibration_bucket"])
```

---

### 5. agents/ta_agent.py — calibration blending

Add import at top:
```python
from redis_layer.keys import (
    ...,
    ta_calibration,
)
```

Add new private method to `TechnicalAnalystAgent`:
```python
def _apply_calibration(
    self, market_id: str, raw_prob: float
) -> tuple[int, int, float]:
    """AC-M-01: Blend raw TA probability with per-bucket win rate.

    Returns (bucket_idx, sample_count, final_prob).
    If disabled or < 10 samples, returns (idx, 0, raw_prob) unchanged.
    """
    ta_cfg = self._ta_config
    if not getattr(ta_cfg, "ta_calibration_enabled", True):
        buckets = getattr(ta_cfg, "ta_calibration_buckets", 10)
        idx = min(int(raw_prob * buckets), buckets - 1)
        return (idx, 0, raw_prob)

    buckets = getattr(ta_cfg, "ta_calibration_buckets", 10)
    idx = min(int(raw_prob * buckets), buckets - 1)

    try:
        cal_data = self.redis_ops.hash_get(ta_calibration(market_id))
        total = int(cal_data.get(f"bucket_{idx}_total", "0") or "0")
        wins = int(cal_data.get(f"bucket_{idx}_wins", "0") or "0")
    except Exception:
        return (idx, 0, raw_prob)

    if total < 10:
        return (idx, total, raw_prob)

    calibrated_prob = wins / total
    final_prob = 0.7 * raw_prob + 0.3 * calibrated_prob
    logger.debug(
        "[TA] Calibrated prob for %s bucket %d: raw=%.3f cal=%.3f final=%.3f (n=%d)",
        market_id, idx, raw_prob, calibrated_prob, final_prob, total,
    )
    return (idx, total, final_prob)
```

In `_run_cycle_for_market()`, at the very top of the method body (before `apply_contrarian_logic`):
```python
# AC-M-01: Apply per-market calibration blending
calibration_bucket, sample_count, ta_probability = self._apply_calibration(
    market_id, ta_probability
)
```

After building the signal and before writing to Redis, merge extra fields:
```python
signal_hash = signal.to_redis_hash()
signal_hash["calibration_bucket"] = str(calibration_bucket)
signal_hash["sample_count"] = str(sample_count)
try:
    self.redis_ops.hash_set(signal_ta(market_id), signal_hash)
except Exception as e:
    logger.error("[TA] Redis write failed for %s: %s", market_id, e)
    raise
```
(Replace the existing `self.redis_ops.hash_set(key, signal.to_redis_hash())` call.)

---

### 6. agents/executor_agent.py — calibration bucket capture + per-setup weights

Add imports:
```python
from redis_layer.keys import (
    ...,
    ta_calibration,
    learner_weights_per_setup,
)
from contracts import LearnerWeights
```

**6a. Capture calibration_bucket at position open** (in `_process_market`, after reading `ta_signal`):

After `ta_signal = self._read_ta_signal(market_id)`, read raw hash for calibration_bucket:
```python
# Read calibration_bucket from TA signal hash for position tracking
_cal_bucket: Optional[int] = None
try:
    ta_raw = self.redis_ops.hash_get(signal_ta(market_id))
    if ta_raw and "calibration_bucket" in ta_raw:
        _cal_bucket = int(ta_raw["calibration_bucket"])
except Exception:
    pass
```

When constructing `PaperPosition`, add:
```python
calibration_bucket=_cal_bucket,
```

**6b. Per-setup weight override** (in `_process_market`, after reading `ta_signal`):

After the `ta_signal` and `narrative_signal` reads, before `fuse_signal`:
```python
# AC-M-04: Use per-setup weights if available, fall back to global silently
fuse_weights = weights  # default global
if ta_signal is not None and getattr(self.config.learning, "per_setup_weights_enabled", True):
    _setup_id = getattr(ta_signal, "setup_id", None)
    if _setup_id:
        try:
            ps_data = self.redis_ops.hash_get(learner_weights_per_setup(_setup_id))
            if ps_data:
                fuse_weights = LearnerWeights.from_redis_hash(ps_data)
                logger.debug(
                    "[Executor] Using per-setup weights for setup=%s", _setup_id
                )
        except Exception:
            pass  # Silently fall back to global

fused = fuse_signal(ta_signal, narrative_signal, fuse_weights, min_conf)
```
(Replace the existing `fused = fuse_signal(ta_signal, narrative_signal, weights, min_conf)` call.)

**6c. Update calibration bucket at settlement** (in `_settle_open_positions`, after `write_trade_log_to_redis` succeeds, before `self._position_tracker.clear(market_id)`):

```python
# AC-M-02: Update TA calibration bucket stats
_cal_bucket = getattr(position, "calibration_bucket", None)
if (
    _cal_bucket is not None
    and getattr(self.config.ta_agent, "ta_calibration_enabled", True)
):
    try:
        cal_key = ta_calibration(market_id)
        old_total = int(
            self.redis_ops.hash_get_field(cal_key, f"bucket_{_cal_bucket}_total") or "0"
        )
        old_wins = int(
            self.redis_ops.hash_get_field(cal_key, f"bucket_{_cal_bucket}_wins") or "0"
        )
        new_total = old_total + 1
        new_wins = old_wins + (1 if outcome == TradeOutcome.WIN else 0)
        # Window trim: scale down if total exceeds window
        cal_window = getattr(self.config.ta_agent, "ta_calibration_window", 200)
        if new_total > cal_window:
            ratio = cal_window / new_total
            new_wins = round(new_wins * ratio)
            new_total = cal_window
        self.redis_ops.hash_set(
            cal_key,
            {
                f"bucket_{_cal_bucket}_total": str(new_total),
                f"bucket_{_cal_bucket}_wins": str(new_wins),
            },
        )
    except Exception as e:
        logger.warning("[Executor] Calibration bucket update failed: %s", e)
```

---

### 7. agents/narrative_agent.py — activation threshold

Add imports (extend existing redis_layer.keys import):
```python
from redis_layer.keys import (
    market_liquidity,
    market_odds,
    pipeline_active_market_ids,
    learner_weights_history,
    learner_health,
)
```

Add method to `NarrativeDetectionAgent`:
```python
def _is_narrative_activated(self) -> bool:
    """AC-M-05/06: Check if enough trades exist to activate narrative LLM analysis.

    Saves LLM budget until narrative has been validated by sufficient trade history.
    Threshold halves once narrative weight has been > 0 at any point (AC-M-06).
    """
    threshold = getattr(
        self._narrative_config, "narrative_min_trades_for_activation", 10
    )

    # AC-M-06: halve threshold if narrative_weight has ever been > 0
    try:
        hist = self.redis_ops.list_range(learner_weights_history(), 0, -1)
        narrative_ever_active = any(
            json.loads(h).get("narrative", 0) > 0 for h in hist if h
        )
        if narrative_ever_active:
            threshold = max(5, threshold // 2)
    except Exception:
        pass  # If history unreadable, use full threshold

    # Read trade count from learner health
    try:
        raw = self.redis_ops.string_get(learner_health())
        if raw:
            health = json.loads(raw)
            trade_count = health.get("last_update_trade_count", 0)
            if trade_count < threshold:
                logger.debug(
                    "[narrative] Activation check: %d trades < threshold %d — skipping",
                    trade_count,
                    threshold,
                )
                return False
    except Exception:
        pass  # If health unreadable, assume activated (fail open)

    return True
```

In `run_cycle()`, add check at top (after the `enabled` guard, before market_ids fetch):
```python
# AC-M-05/06: activation threshold
if not self._is_narrative_activated():
    return
```

---

### 8. learner/weight_updater.py — per-setup computation

Add new function at end of file:
```python
def compute_per_setup_weight_updates(
    current: LearnerWeights,
    logs: list[TradeLog],
    config: Any,
) -> dict[str, LearnerWeights]:
    """AC-M-03: Compute per-setup learner weight vectors.

    Groups resolved trades by setup_id; computes independent weight update
    for each setup that has >= learning_update_interval / 5 resolved trades.
    Applies hold-out validation and bounded delta (same rules as global update).
    Returns dict[setup_id → LearnerWeights]; empty if per_setup_weights_enabled=False.
    """
    if not getattr(config.learning, "per_setup_weights_enabled", True):
        return {}

    interval = getattr(config.learning, "learning_update_interval", 50)
    max_delta = getattr(config.learning, "learning_max_weight_delta", 0.05)
    hold_out = getattr(config.learning, "hold_out_fraction", 0.2)
    min_samples = max(5, interval // 5)

    resolved = [t for t in logs if t.filled and t.outcome != TradeOutcome.ABSTAIN]

    # Group by setup_id
    by_setup: dict[str, list[TradeLog]] = {}
    for t in resolved:
        sid = getattr(t, "setup_id", None) or "unknown"
        by_setup.setdefault(sid, []).append(t)

    results: dict[str, LearnerWeights] = {}
    for setup_id, setup_logs in by_setup.items():
        n = len(setup_logs)
        if n < min_samples:
            continue

        split = int(n * (1.0 - hold_out))
        if split < max(3, min_samples // 2):
            continue

        train_logs = setup_logs[:split]
        holdout_logs = setup_logs[split:]

        train_wr = _win_rate(train_logs)
        holdout_wr = _win_rate(holdout_logs)

        delta = max_delta if train_wr > DEFAULT_BASELINE_WR else -max_delta

        # Hold-out consistency check
        if train_wr > DEFAULT_BASELINE_WR and holdout_wr < DEFAULT_BASELINE_WR:
            continue
        if train_wr <= DEFAULT_BASELINE_WR and holdout_wr > DEFAULT_BASELINE_WR:
            continue

        new_learner = max(0.0, min(1.0, current.learner + delta))
        results[setup_id] = LearnerWeights(
            ta=current.ta,
            narrative=current.narrative,
            learner=new_learner,
        )
        logger.debug(
            "Learner: per-setup weights for %s: learner=%.3f (n=%d, wr=%.2f)",
            setup_id, new_learner, n, train_wr,
        )

    return results
```

---

### 9. learner/__init__.py

Add `compute_per_setup_weight_updates` to existing exports.

---

### 10. agents/learner_agent.py — call per-setup + slippage validation

Add imports:
```python
from learner import (
    compute_weight_update,
    compute_per_setup_weight_updates,
    run_monte_carlo,
    should_revert,
    run_baseline_backtest,
)
from redis_layer.keys import (
    ...,
    learner_weights_per_setup,
)
```

In `run_cycle()`, immediately after the global weight write (`self.redis_ops.hash_set(learner_weights_current(), result.to_redis_hash())`), add:

```python
# AC-M-03: Per-setup weight updates
if getattr(self.config.learning, "per_setup_weights_enabled", True):
    per_setup = compute_per_setup_weight_updates(current, logs, self.config)
    for setup_id, sw in per_setup.items():
        try:
            self.redis_ops.hash_set(
                learner_weights_per_setup(setup_id), sw.to_redis_hash()
            )
        except Exception as e:
            logger.warning(
                "[learner] Per-setup weight write failed for %s: %s", setup_id, e
            )

# AC-M-07: Slippage validation
if getattr(self.config.learning, "cost_model_slippage_validation_enabled", True):
    try:
        from edge_model.slippage_validation import validate_slippage_assumptions
        validate_slippage_assumptions(logs, self.config)
    except Exception as e:
        logger.warning("[learner] Slippage validation failed: %s", e)
```

---

### 11. edge_model/slippage_validation.py (new file)

```python
"""Cost model slippage assumption validation (PR M: AC-M-07)."""
import logging
from dataclasses import dataclass, field
from typing import Any

from contracts import TradeLog

logger = logging.getLogger(__name__)


@dataclass
class CalibrationReport:
    assumed_slippage_bps: float
    realized_slippage_mean_bps: float
    deviation_pct: float
    sample_count: int
    warning_flag: bool
    paper_mode: bool = True


def validate_slippage_assumptions(
    trade_logs: list[TradeLog],
    config: Any,
) -> CalibrationReport:
    """AC-M-07: Compare assumed slippage from config vs realized_cost_bps in trade logs.

    In paper mode, realized_cost_bps == expected_cost_bps (no real fills), so this
    measures self-consistency. Report is always marked paper_mode=True until live mode.
    Emits log.warning if deviation > cost_model_slippage_tolerance_pct.
    """
    tolerance_pct = getattr(
        config.learning, "cost_model_slippage_tolerance_pct", 20.0
    )
    # Use taker fee as the "assumed" slippage proxy (dominant cost component)
    assumed_bps = getattr(config.cost_model, "fee_bps_taker", 10.0)

    filled = [
        t for t in trade_logs
        if getattr(t, "filled", False) and hasattr(t, "realized_cost_bps")
    ]
    if not filled:
        return CalibrationReport(
            assumed_slippage_bps=assumed_bps,
            realized_slippage_mean_bps=0.0,
            deviation_pct=0.0,
            sample_count=0,
            warning_flag=False,
        )

    realized_mean = sum(t.realized_cost_bps for t in filled) / len(filled)

    if assumed_bps > 0:
        deviation_pct = abs(realized_mean - assumed_bps) / assumed_bps * 100.0
    else:
        deviation_pct = 0.0

    warning_flag = deviation_pct > tolerance_pct
    if warning_flag:
        logger.warning(
            "event=slippage_calibration_warning assumed_bps=%.2f "
            "realized_mean_bps=%.2f deviation_pct=%.1f > tolerance=%.1f paper_mode=True",
            assumed_bps,
            realized_mean,
            deviation_pct,
            tolerance_pct,
        )

    return CalibrationReport(
        assumed_slippage_bps=assumed_bps,
        realized_slippage_mean_bps=realized_mean,
        deviation_pct=deviation_pct,
        sample_count=len(filled),
        warning_flag=warning_flag,
    )
```

---

## Test plan

### tests/unit/test_ta_calibration.py (new)

```python
# AC-M-01a: bucket with ≥ 10 samples → blended probability
# Seed ta:calibration:test_market with bucket_3_wins=7, bucket_3_total=10.
# raw_prob that falls in bucket 3 = 0.35 → calibrated_prob=0.7
# final = 0.7*0.35 + 0.3*0.7 = 0.245 + 0.21 = 0.455
# Assert _apply_calibration returns ~0.455

# AC-M-01b: ta_calibration_enabled=False → raw_prob returned unchanged

# AC-M-01c: < 10 samples → raw_prob unchanged

# AC-M-01d: bucket index clamped to [0, buckets-1]
# raw_prob = 1.0 → idx = buckets-1 (not buckets)

# AC-M-02: settlement updates calibration bucket
# Open position with calibration_bucket=3; settle with WIN
# Assert bucket_3_total incremented by 1, bucket_3_wins incremented by 1

# AC-M-02 loss: settle with LOSS
# Assert bucket_3_total incremented, bucket_3_wins NOT incremented

# AC-M-02 window trim: bucket_3_total=200 (at window limit), settle → triggers trim
# Assert bucket_3_total stays at window, wins scaled proportionally
```

### tests/unit/test_per_setup_weights.py (new)

```python
# AC-M-03: compute_per_setup_weight_updates returns setup-specific weights
# Build 15 filled trades for setup_id="wyckoff_spring", 5 wins (wr=0.33 < baseline)
# Assert results["wyckoff_spring"].learner < current.learner (delta negative)

# AC-M-03b: below min_samples → excluded from results
# Build 4 trades for "bos_retest" → assert "bos_retest" NOT in results

# AC-M-03c: per_setup_weights_enabled=False → returns {}

# AC-M-04: executor uses per-setup weights when available
# Seed learner:weights:per_setup:wyckoff_spring with {ta=0.8, narrative=0.1, learner=0.2}
# ta_signal.setup_id = "wyckoff_spring"
# Assert fuse_signal called with per-setup weights (not global)

# AC-M-04b: per-setup key missing → falls back to global weights silently
```

### tests/unit/test_narrative_threshold.py (new)

```python
# AC-M-05: threshold read from config (default 10)
# Set learner:health with last_update_trade_count=5
# Assert _is_narrative_activated() returns False (5 < 10)

# AC-M-05b: count = 10 → returns True

# AC-M-06: threshold halves when narrative weight has been > 0
# Seed learner:weights:history with an entry where narrative=0.1
# Set trade_count=6 (> max(5, 10//2)=5)
# Assert _is_narrative_activated() returns True

# AC-M-06 floor: halved threshold cannot go below 5
# narrative_min_trades_for_activation=8 → halved=4 → floor=5
# trade_count=5 → returns True

# AC-M-05c: run_cycle() returns early without calling _analyze_market
# when _is_narrative_activated() returns False
```

### tests/unit/test_cost_model_validation.py (new)

```python
# AC-M-07: warning emitted when realized deviation > tolerance
# Build trade list with realized_cost_bps=25.0, assumed=10.0 → deviation=150% > 20%
# Assert validate_slippage_assumptions returns CalibrationReport with warning_flag=True
# Assert log.warning was emitted

# AC-M-07b: deviation <= tolerance → warning_flag=False, no warning log

# AC-M-07c: empty trade list → sample_count=0, warning_flag=False

# AC-M-07d: CalibrationReport.paper_mode is always True
```

### tests/integration/test_calibration_cycle.py (new)

```python
# Integration: two cycles with fake Redis
# 1. TA agent runs for market_id="test"; seeds ta:calibration:test initially empty
#    → raw_prob used (< 10 samples gate)
# 2. Seed ta:calibration:test with bucket_3_total=12, bucket_3_wins=9 (wr=0.75)
#    → TA applies blend; final_prob != raw_prob
# 3. Settle paper position with calibration_bucket=3, outcome=WIN
#    → Assert ta:calibration:test bucket_3_total incremented
# 4. Learner runs after 10 resolved trades with setup_id="wyckoff_spring"
#    → Assert learner:weights:per_setup:wyckoff_spring key exists in Redis
```

---

## Do not touch

- `src/edge_model/cost.py`, `break_even.py`, `monte_carlo_gate.py` — cost formula unchanged
- `src/executor/consumption_rule.py`, `slippage_check.py`, `fusion.py` — no changes
- `src/executor/trade_log_writer.py` — no changes (calibration update done in executor_agent.py)
- `src/hypotheses/`, `src/playbook/`, `src/liquidity/` — no changes
- `src/data_pipeline/` — no changes
- `src/dashboard_api/` — no UI/API changes (PR M out of scope)
- `src/contracts/` — do NOT modify StrategySignal or other contracts; calibration_bucket goes into signal hash as extra key, not in dataclass
- `src/risk/` — no changes
- `src/observability/` — no changes
- Any existing test files — do not modify; only add new test files

---

## Pre-conditions / notes

- **ta_probability is asset-scoped, calibration is market-scoped.** Asset cache in ta_agent caches `ta_probability` per asset but `_apply_calibration()` is called per-market inside `_run_cycle_for_market()`. This is correct: calibration reads market-specific Redis bucket data.
- **calibration_bucket clamping.** `idx = min(int(raw_prob * buckets), buckets - 1)` ensures idx never equals `buckets` (e.g., raw_prob=1.0 → idx=9 when buckets=10, not 10).
- **Signal hash vs StrategySignal contract.** `calibration_bucket` and `sample_count` are written as extra fields in the TA signal Redis hash (`signal_hash["calibration_bucket"] = str(idx)`) without modifying the StrategySignal dataclass. Executor reads it via a separate `hash_get` call.
- **PaperPosition calibration_bucket at entry.** In `_process_market()`, after `ta_signal = self._read_ta_signal(market_id)`, do a second `hash_get(signal_ta(market_id))` to read `calibration_bucket`. This double-read is cheap; alternatively refactor `_read_ta_signal` to return raw dict, but the double-read is simpler.
- **Calibration update read-modify-write.** RedisOperations has no `hincrby`. Use `hash_get_field` + arithmetic + `hash_set` (two reads + one write per settlement). Acceptable for paper mode; not atomic but fine for sequential settlement loop.
- **Window trimming strategy.** Ratio-based: when `new_total > window`, scale `new_wins = round(new_wins * window / new_total); new_total = window`. Preserves win rate while bounding total. Simple and effective.
- **Per-setup weights use `DEFAULT_BASELINE_WR = 0.53`** (no regime-awareness for per-setup; regime data is too sparse per setup to be meaningful). This is intentional simplification.
- **Slippage validation uses `fee_bps_taker` as assumed slippage proxy.** In paper mode, `realized_cost_bps == expected_cost_bps` (set equal in executor_agent.py). The validation will report near-zero deviation in clean paper mode, which is expected — the warning only fires if executor somehow sets inconsistent costs.
- **Narrative activation fail-open.** If `learner:health` is unreadable (e.g., Redis down), `_is_narrative_activated()` returns True (proceeds with analysis). This prevents the narrative agent from silently dying on Redis connectivity issues.
- **LearnerWeights.from_redis_hash() backward compatibility.** Adding new Redis keys with same format as existing — `to_redis_hash()` already returns `{ta, narrative, learner}`. No changes to LearnerWeights needed.
- **learner/__init__.py must export** `compute_per_setup_weight_updates` — check current exports and append it.
- **ta_calibration key NOT in KEY_REGISTRY yet.** Both new keys need to be added.
- Run `make test-unit` during development; `make test` before PR (unit + integration, excludes slow e2e).
