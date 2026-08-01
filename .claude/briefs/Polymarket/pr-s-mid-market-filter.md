# Brief: PR-S mid-market entry filter + disable ta_baseline fallback
**Spec:** N/A  **Date:** 2026-03-03

## Acceptance criteria
1. No signal written to Redis when abs(market_odds - 0.50) < 0.04 (dead mid-market rejection).
2. No signal written to Redis when no playbook hypothesis fires (abstain, not ta_baseline).
3. Abstain path logs: event=signal_abstain reason=no_hypothesis_active market_id=<id>.
4. ta_baseline setup_id remains registered in SETUP_REGISTRY (not deleted from contracts).
5. All existing playbook and TA unit tests continue to pass.

## Files to modify
- `config/defaults.yaml` — add `min_entry_odds_distance: 0.04` under `playbook:` section (line ~155)
- `src/config/schema.py` — add `min_entry_odds_distance: float = 0.04` to `PlaybookConfig` dataclass (line ~167)
- `src/playbook/playbook.py` — in `try_playbook_signal()`, add odds-distance guard after `chosen = _tie_break(...)` (line ~178), before building `StrategySignal`; return None when guard fails
- `src/agents/ta_agent.py` — in `_run_cycle_for_market()`, replace else branch at lines 482-493 (the `build_ta_signal()` call) with `logger.info("event=signal_abstain ..."); return` — do NOT write a signal when no playbook hypothesis fired

## Files to create
- `tests/unit/test_mid_market_filter.py` — new test file for the mid-market guard and abstain path

## New interfaces
PlaybookConfig.min_entry_odds_distance: float = 0.04  (new config field)
No new API endpoints.

## Implementation details

### config/defaults.yaml
Add under `playbook:` (after `default_time_horizon_sec: 300`):
```yaml
  min_entry_odds_distance: 0.04   # reject trades at abs(odds-0.50) < this
```

### src/config/schema.py — PlaybookConfig
Add field (after `default_time_horizon_sec: int = 300`):
```python
    min_entry_odds_distance: float = 0.04
```

### src/playbook/playbook.py — try_playbook_signal()
Insert AFTER `chosen = _tie_break(filtered, pb.setup_priority_order)` / `if chosen is None: return None` block (approx line 180), BEFORE `setup_id = chosen.setup_id`:
```python
    # Mid-market filter: reject signals too close to 0.50 (no edge)
    if abs(market_odds - 0.5) < pb.min_entry_odds_distance:
        logger.info(
            "event=playbook_mid_market_reject market_id=%s market_odds=%.4f min_distance=%.4f",
            market_id, market_odds, pb.min_entry_odds_distance,
        )
        return None
```

### src/agents/ta_agent.py — _run_cycle_for_market()
Lines 480-493 currently:
```python
        if playbook_signal is not None:
            signal = playbook_signal
        else:
            signal = build_ta_signal(...)   # ← REPLACE THIS BRANCH
```
Replace else branch with:
```python
        if playbook_signal is not None:
            signal = playbook_signal
        else:
            logger.info(
                "event=signal_abstain reason=no_hypothesis_active market_id=%s",
                market_id,
            )
            return  # no signal written to Redis
```
Then delete the unused `build_ta_signal` call. The `from .ta_signal_builder import build_ta_signal` import at the top of the file can also be removed (it's only used in this else branch).

Lines 495-504 (Redis write) remain unchanged — only reached if a playbook_signal was produced.

## Test plan

### tests/unit/test_mid_market_filter.py (create)
```
test_playbook_rejects_mid_market_odds:
  - Build HypothesisResult with active=True, setup_id="bos_retest"
  - Call try_playbook_signal(market_odds=0.505, ...)  → assert result is None
  - Call try_playbook_signal(market_odds=0.505, min_entry_odds_distance=0.04) → None

test_playbook_allows_distant_odds:
  - Call try_playbook_signal(market_odds=0.46, ...)  → assert result is not None

test_ta_agent_abstains_when_no_hypothesis (fakeredis):
  - Use fakeredis + sample GlobalConfig; stub evaluate_hypotheses_from_config → all inactive
  - stub try_playbook_signal → returns None
  - call _run_cycle_for_market(...)
  - assert fakeredis.exists(signal_ta(market_id)) == 0 (no key written)

test_existing_playbook_cases_unchanged:
  - Regression: odds=0.40 with active bos_retest → signal returned, setup_id="bos_retest"
```
Run: `make test-unit`

## Do not touch
- `src/agents/ta_signal_builder.py` — `build_ta_signal()` stays unchanged (used by other tests / may be reintroduced)
- `src/contracts/hypothesis.py` — SETUP_REGISTRY must not change; ta_baseline stays registered
- `src/executor/` — no executor changes
- `src/executor/paper_position_tracker.py` — no changes
- Settlement logic — no changes

## Pre-conditions / notes
- `build_ta_signal` import in ta_agent.py can be removed since it's no longer called in production path; but if other tests import it indirectly, only remove if clean. Verify with `make test-unit`.
- `try_playbook_signal()` currently has two early returns before reaching `chosen`: market_state=None and daily_trade_cap. The new guard is a third, placed after a valid hypothesis has been chosen.
- `PlaybookConfig` lives in `src/config/schema.py:167`; YAML section is `playbook:` in `config/defaults.yaml:155`.
- Confirmed: `ta_signal_builder.build_ta_signal()` always inserts `"ta_baseline"` into tags (line 78) and uses `setup_id="ta_baseline"` (line 92). Removing the call from the production path is sufficient; the function itself is kept.
