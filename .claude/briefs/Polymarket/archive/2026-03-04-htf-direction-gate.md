# Brief: PR-T HTF direction gate — make the 1H trend filter actually work
**Spec:** N/A  **Date:** 2026-03-03

## Acceptance criteria
1. htf_bias_max_delta raised from 0.03 to 0.15 so strong HTF trends can shift probability by up to ±15%.
2. New sideways filter: when abs(htf_bias) < htf_sideways_threshold (0.30), HTF adds zero delta → probability stays near 0.50 → falls below min_confidence → abstain.
3. New direction gate: when htf_clamped > htf_direction_gate_threshold (0.60), probability is clamped to ≥ 0.50 (YES only); when htf_clamped < -threshold, probability clamped to ≤ 0.50 (NO only). If the base signal contradicts the gate, p is set to 0.50 (neutralised → confidence drops → abstain).
4. htf_enabled: false produces identical behaviour to pre-PR (htf_bias=0.0, no gate applied).
5. All probability outputs remain in [0.0, 1.0].
6. Logs emitted when sideways filter fires and when direction gate overrides.
7. PR-S must be merged before PR-T.

## Files to modify
- `config/defaults.yaml` — update `htf_bias_max_delta` to 0.15; add `htf_sideways_threshold: 0.30` and `htf_direction_gate_threshold: 0.60` under `ta_agent:`
- `src/config/schema.py` — add `htf_sideways_threshold: float = 0.30` and `htf_direction_gate_threshold: float = 0.60` to `TAAgentConfig`
- `src/agents/ta_agent.py` — modify `_indicators_to_probability()` HTF block (lines 344-349) to implement sideways filter and direction gate

## Files to create
- `tests/unit/test_htf_gate.py` — new test file for HTF direction gate logic

## New interfaces
TAAgentConfig.htf_sideways_threshold: float = 0.30  (new)
TAAgentConfig.htf_direction_gate_threshold: float = 0.60  (new)
No new API endpoints.

## Implementation details

### config/defaults.yaml — ta_agent section
Replace (line ~117):
```yaml
  htf_bias_max_delta: 0.03          # max probability shift from HTF bias
```
With:
```yaml
  htf_bias_max_delta: 0.15          # max probability shift from HTF bias (was 0.03)
  htf_sideways_threshold: 0.30      # abs(htf_bias) below this → treat as sideways, no shift
  htf_direction_gate_threshold: 0.60 # abs(htf_bias) above this → lock direction, block contrary signals
```

### src/config/schema.py — TAAgentConfig
Add after `htf_bias_max_delta: float = 0.03`:
```python
    htf_sideways_threshold: float = 0.30
    htf_direction_gate_threshold: float = 0.60
```

### src/agents/ta_agent.py — _indicators_to_probability()
Current HTF block (lines 344-349):
```python
        # --- PR G: HTF trend bias (additive conditioner, bounded) ---
        if htf_bias != 0.0:
            htf_max_delta = getattr(self._ta_config, "htf_bias_max_delta", 0.03)
            htf_clamped = max(-1.0, min(1.0, htf_bias))
            delta += htf_max_delta * htf_clamped
            used_signals += 1
```

Replace with:
```python
        # --- PR-T: HTF direction gate (sideways filter + direction lock) ---
        htf_clamped = 0.0
        htf_gate_applied = False
        if htf_bias != 0.0:
            htf_max_delta = getattr(self._ta_config, "htf_bias_max_delta", 0.15)
            htf_sideways_thresh = getattr(self._ta_config, "htf_sideways_threshold", 0.30)
            htf_gate_thresh = getattr(self._ta_config, "htf_direction_gate_threshold", 0.60)
            htf_clamped = max(-1.0, min(1.0, htf_bias))

            if abs(htf_clamped) < htf_sideways_thresh:
                # Sideways market: HTF adds zero delta; probability stays near 0.50
                logger.info(
                    "event=htf_sideways_filter market htf_bias=%.3f threshold=%.2f — no HTF shift applied",
                    htf_bias, htf_sideways_thresh,
                )
                # htf_clamped already set; just don't add to delta
            else:
                delta += htf_max_delta * htf_clamped
                used_signals += 1
                htf_gate_applied = True
```

Then, after the existing `p = BASE + delta` line and before the clamp block, add:
```python
        # PR-T: Direction gate — neutralise signals that contradict strong HTF trend
        if htf_gate_applied:
            htf_gate_thresh = getattr(self._ta_config, "htf_direction_gate_threshold", 0.60)
            if htf_clamped > htf_gate_thresh and p <= 0.50:
                logger.info(
                    "event=htf_direction_gate_override htf_bias=%.3f p_before=%.4f → set p=0.50 (strong uptrend blocked NO signal)",
                    htf_bias, p,
                )
                p = 0.50
            elif htf_clamped < -htf_gate_thresh and p >= 0.50:
                logger.info(
                    "event=htf_direction_gate_override htf_bias=%.3f p_before=%.4f → set p=0.50 (strong downtrend blocked YES signal)",
                    htf_bias, p,
                )
                p = 0.50
```

The existing `p = BASE + delta` line is already in the code (line ~352) and the clamp block after it:
```python
        p = BASE + delta
        if used_signals <= 1:
            p = max(RSI_ONLY_MIN, min(RSI_ONLY_MAX, p))
        else:
            p = max(MULTI_MIN, min(MULTI_MAX, p))
        return max(0.0, min(1.0, p))
```
The direction gate block inserts between `p = BASE + delta` and the clamp.

Note on sideways path: when abs(htf_clamped) < threshold, delta gets no HTF contribution. `used_signals` is NOT incremented. This means the probability is determined by RSI/EMA only. Since those cap to [0.42, 0.58] or [0.35, 0.65], a neutral-ish market will produce p near 0.50, which fused through the executor will fall below min_confidence_threshold=0.58 → no trade. No explicit sentinel needed.

## Test plan

### tests/unit/test_htf_gate.py (create)
Use `_indicators_to_probability()` directly, mocking `self._ta_config` via a simple object with
the required attributes.

```
test_htf_disabled_no_change:
  - htf_bias=0.0 → probability equals same call with no htf arg (existing behaviour unchanged)

test_htf_sideways_no_shift:
  - htf_bias=+0.20 (below sideways_threshold=0.30) → delta not increased by HTF
  - probability == probability with htf_bias=0.0 for same indicators

test_htf_sideways_negative:
  - htf_bias=-0.25 → same as above (symmetric)

test_htf_strong_uptrend_shifts_yes:
  - htf_bias=+0.80, indicators RSI~50 (neutral) → probability meaningfully > 0.50
  - probability > 0.50 + (0.15 * 0.5) = 0.575 at minimum

test_htf_direction_gate_blocks_no:
  - htf_bias=-0.80 (strong downtrend), indicators giving p > 0.50 normally
  - assert result <= 0.50 (gate neutralised the YES signal)

test_htf_direction_gate_blocks_yes:
  - htf_bias=+0.80, indicators giving p < 0.50 normally
  - assert result >= 0.50 (gate neutralised the NO signal; direction gate fires only when htf_gate_applied)

test_probability_always_in_range:
  - Sweep htf_bias in [-1.0, -0.5, 0.0, 0.5, 1.0] × various RSI values
  - assert all results in [0.0, 1.0]
```
Run: `make test-unit`

## Do not touch
- `_compute_htf_trend_bias()` in ta_agent.py — do NOT modify; only `_indicators_to_probability()` changes
- HTF price feed ingestion in data_pipeline — no changes
- `src/playbook/playbook.py` — already modified by PR-S
- `src/executor/` — no changes
- Anything not listed in Files to modify

## Pre-conditions / notes
- PR-S merged before PR-T (ta_agent.py already has abstain path; no conflict since this PR only touches `_indicators_to_probability()`)
- `_indicators_to_probability()` currently at `ta_agent.py:286`; HTF block at lines 344-349
- `p = BASE + delta` is at line ~352; clamp block follows immediately
- The direction gate neutralises a contrary signal by setting p=0.50, which means:
  - After MULTI_MIN/MULTI_MAX clamp: p stays 0.50 (since 0.35 ≤ 0.50 ≤ 0.65)
  - Executor fuses this as 50% confidence → below min_confidence_threshold=0.58 → no trade
- `htf_gate_applied` tracks whether we actually added HTF delta (i.e., abs(htf_clamped) ≥ sideways_threshold). Gate only fires when gate was applied.
- `getattr(self._ta_config, ...)` pattern preserved for backward compatibility with any tests that mock `_ta_config` as a plain dict/object.
