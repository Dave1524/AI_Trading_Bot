# Brief: PR-U hypothesis cleanup — disable Wyckoff, tighten odds_lag and bos_retest
**Spec:** STRAT-001  **Date:** 2026-03-03

## Acceptance criteria
1. wyckoff_enabled: false (default) → spring and upthrust HypothesisResult always have active=False.
2. wyckoff_enabled: true → existing Wyckoff evaluation behaviour unchanged.
3. evaluate_hypotheses() always returns list of exactly length 4 regardless of wyckoff_enabled flag.
4. odds_lag: move_bps < 30.0 → inactive (was 10.0); imbalance window tightened to [0.42, 0.58] (was [0.35, 0.65]).
5. bos_retest: break_bps < 60.0 → inactive (was 20.0); retest_ratio minimum 0.65 (was 0.50).
6. SETUP_REGISTRY in contracts/hypothesis.py unchanged — wyckoff_spring and upthrust remain registered.
7. wyckoff.py file not deleted — flag is in evaluator only.
8. PR-S merged before PR-U.

## Files to modify
- `config/defaults.yaml` — update `hypotheses:` section: add `wyckoff_enabled: false`, tighten odds_lag and bos_retest thresholds
- `src/config/schema.py` — add `wyckoff_enabled: bool = False` to `HypothesisConfig`
- `src/hypotheses/evaluator.py` — wrap Wyckoff calls in `if config.wyckoff_enabled:` block; else append inactive results with matching feature shapes

## Files to create
- `tests/unit/test_hypothesis_cleanup.py` — new tests for wyckoff flag, tightened thresholds, length-4 guarantee

## New interfaces
HypothesisConfig.wyckoff_enabled: bool = False  (new config field)
No new API endpoints.

## Implementation details

### config/defaults.yaml — hypotheses section
Replace lines 142-152:
```yaml
hypotheses:
  odds_lag_min_move_bps: 10.0
  odds_lag_imbalance_min: 0.35
  odds_lag_imbalance_max: 0.65
  wyckoff_min_sweep_bps: 15.0
  wyckoff_min_reclaim_ratio: 0.5
  wyckoff_min_bars: 5
  bos_min_break_bps: 20.0
  bos_min_retest_ratio: 0.5
  bos_min_bars: 5
  min_price_bars: 10
```
With:
```yaml
hypotheses:
  wyckoff_enabled: false             # Wyckoff invalid on binary markets — disabled by default
  odds_lag_min_move_bps: 30.0        # was 10.0 — tightened for higher conviction
  odds_lag_imbalance_min: 0.42       # was 0.35
  odds_lag_imbalance_max: 0.58       # was 0.65
  wyckoff_min_sweep_bps: 15.0
  wyckoff_min_reclaim_ratio: 0.5
  wyckoff_min_bars: 5
  bos_min_break_bps: 60.0           # was 20.0 — tightened for higher conviction
  bos_min_retest_ratio: 0.65        # was 0.50
  bos_min_bars: 5
  min_price_bars: 10
```

### src/config/schema.py — HypothesisConfig
Add field (first field in class, for clarity):
```python
@dataclass
class HypothesisConfig:
    """STRAT-001: thresholds for hypothesis detection (deterministic, no hardcoding)."""
    wyckoff_enabled: bool = False       # Wyckoff spring/upthrust disabled — not valid on binary markets
    odds_lag_min_move_bps: float = 30.0  # was 10.0
    odds_lag_imbalance_min: float = 0.42  # was 0.35
    odds_lag_imbalance_max: float = 0.58  # was 0.65
    wyckoff_min_sweep_bps: float = 15.0
    wyckoff_min_reclaim_ratio: float = 0.5
    wyckoff_min_bars: int = 5
    bos_min_break_bps: float = 60.0     # was 20.0
    bos_min_retest_ratio: float = 0.65  # was 0.50
    bos_min_bars: int = 5
    min_price_bars: int = 10
```

### src/hypotheses/evaluator.py — evaluate_hypotheses()
Replace lines 54-65 (the Wyckoff spring + upthrust calls):
```python
    # Wyckoff spring
    r_spring = wyckoff.evaluate_wyckoff_spring(price_series, config, min_bars)
    assert r_spring.setup_id in SETUP_REGISTRY
    results.append(r_spring)
    # Wyckoff upthrust
    r_upthrust = wyckoff.evaluate_wyckoff_upthrust(price_series, config, min_bars)
    assert r_upthrust.setup_id in SETUP_REGISTRY
    results.append(r_upthrust)
```
With:
```python
    # Wyckoff spring + upthrust — disabled by default (not valid on binary prediction markets)
    if config.wyckoff_enabled:
        r_spring = wyckoff.evaluate_wyckoff_spring(price_series, config, min_bars)
        assert r_spring.setup_id in SETUP_REGISTRY
        results.append(r_spring)
        r_upthrust = wyckoff.evaluate_wyckoff_upthrust(price_series, config, min_bars)
        assert r_upthrust.setup_id in SETUP_REGISTRY
        results.append(r_upthrust)
    else:
        results.append(HypothesisResult(HYPOTHESIS_WYCKOFF_SPRING, False, {"sweep_depth_bps": 0.0, "reclaim_ratio": 0.0, "bar_count": 0.0}, "wyckoff_spring"))
        results.append(HypothesisResult(HYPOTHESIS_WYCKOFF_UPTHRUST, False, {"sweep_depth_bps": 0.0, "reclaim_ratio": 0.0, "bar_count": 0.0}, "upthrust"))
```

The inactive feature shapes match the existing AC-05 fallback at lines 38-40.

## Test plan

### tests/unit/test_hypothesis_cleanup.py (create)

```
test_wyckoff_disabled_by_default:
  - Create HypothesisConfig() (default wyckoff_enabled=False)
  - Build HypothesisEvaluatorInput with valid price_series and market_state
  - Call evaluate_hypotheses(input_data, config)
  - Assert results[1].setup_id == "wyckoff_spring" and results[1].active == False
  - Assert results[2].setup_id == "upthrust" and results[2].active == False

test_wyckoff_enabled_can_activate:
  - HypothesisConfig(wyckoff_enabled=True, wyckoff_min_sweep_bps=5.0, wyckoff_min_reclaim_ratio=0.1)
  - Provide price_series with a clear sweep pattern
  - Call evaluate_hypotheses() → at least one of spring/upthrust active=True

test_always_returns_length_4_wyckoff_disabled:
  - Default config (wyckoff_enabled=False)
  - Call evaluate_hypotheses() with valid input → assert len(results) == 4

test_always_returns_length_4_wyckoff_enabled:
  - HypothesisConfig(wyckoff_enabled=True)
  - Call evaluate_hypotheses() → assert len(results) == 4

test_odds_lag_below_new_threshold_inactive:
  - Build input with recent_move_bps=15.0 (below new threshold 30.0)
  - HypothesisConfig(wyckoff_enabled=False, odds_lag_min_move_bps=30.0)
  - Assert results[0].active == False (odds_lag inactive)

test_odds_lag_above_new_threshold_active:
  - recent_move_bps=35.0, imbalance=0.45 (within new [0.42, 0.58] window)
  - Assert results[0].active == True

test_bos_below_new_threshold_inactive:
  - break_bps=40.0 (below new 60.0), retest_ratio=0.70
  - Assert bos_retest result.active == False

test_bos_above_new_threshold_active:
  - break_bps=65.0, retest_ratio=0.70 (≥ 0.65)
  - Assert bos_retest result.active == True

test_bos_low_retest_ratio_inactive:
  - break_bps=65.0, retest_ratio=0.60 (below 0.65)
  - Assert bos_retest result.active == False
```
Run: `make test-unit`

## Do not touch
- `src/hypotheses/wyckoff.py` — not modified; flag lives in evaluator only
- `src/contracts/hypothesis.py` — SETUP_REGISTRY unchanged; wyckoff_spring and upthrust remain
- `src/playbook/playbook.py` — already modified by PR-S; PLAYBOOK_SETUP_IDS still includes wyckoff_spring and upthrust (they just never activate)
- `src/hypotheses/odds_lag.py`, `src/hypotheses/bos_retest.py` — no code changes, only config thresholds change (thresholds are read from HypothesisConfig which is passed in)
- `src/executor/` — no changes

## Pre-conditions / notes
- PR-S merged before PR-U (ta_agent.py abstain path in place — irrelevant but required merge order).
- `evaluate_hypotheses()` callers (ta_agent.py via `evaluate_hypotheses_from_config`) expect a list; length-4 contract must hold. Confirmed: PLAYBOOK_SETUP_IDS in playbook.py filters by setup_id, not by index — safe.
- The inactive feature dict shapes `{"sweep_depth_bps": 0.0, "reclaim_ratio": 0.0, "bar_count": 0.0}` match the existing AC-05 path (market_state=None fallback at evaluator.py lines 38-40).
- Tightened thresholds are config-only changes; the hypothesis evaluator functions themselves read from `config` — no code changes to odds_lag.py or bos_retest.py required.
- After PR-U: only `bos_retest` and `odds_lag` hypotheses can fire. Playbook will produce signals only when bos_retest is active (odds_lag goes through playbook only if its setup_id is in PLAYBOOK_SETUP_IDS — it's not; PLAYBOOK_SETUP_IDS = {"wyckoff_spring", "upthrust", "bos_retest"}). So effectively only bos_retest generates playbook signals. This is the intended outcome.
